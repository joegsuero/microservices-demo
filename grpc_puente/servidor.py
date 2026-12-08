"""La puerta gRPC: un contrato servido por gRPC sobre los mismos `Store`.

Lo que hace `asgi_app`/`wsgi_app` para HTTP, pero sobre `grpcio`:

- Cada recurso se sirve con el `ResourceHandler` del framework, el mismo que
  usan DRF, ASGI, WSGI, FastAPI y los fakes. Las reglas del recurso (qué se
  filtra, qué exige un alta, qué se valida a la salida) no se copian.
- La lista se lee con `parse_list` del binding REST: los filtros del mensaje
  se pasan a texto y se validan exactamente igual que un query string.
- Autenticación obligatoria, como en las puertas HTTP: `authenticate=` o
  `anonymous=True`. `authenticate` recibe un `serving.Request` cuyo método es
  `POST`, cuya ruta es `/paquete.Servicio/Metodo` y cuyo cuerpo son los bytes
  del mensaje: `serving.signed()` funciona sin cambios, y la firma cubre el
  método gRPC y el mensaje.
- Contexto: correlation id, traza y deadline (el menor entre el `timeout`
  nativo de gRPC, la cabecera del framework y `REMOTE_MODEL_DEADLINE`).

Errores: `NotFound` -> NOT_FOUND, `InvalidInput`/`QueryRefused` ->
INVALID_ARGUMENT con los errores por campo en el metadato `x-errores` (JSON),
`ContractViolation` -> INTERNAL, y cualquier otro `HandlerError` por su
estado HTTP.
"""

import json
import logging
import uuid
from concurrent import futures

import grpc
from remote_framework.binding.rest import QueryRefused, parse_list
from remote_framework.config import SETTINGS
from remote_framework.context import CORRELATION_HEADER, current_context, reset_context, set_context
from remote_framework.deadlines import DEADLINE_HEADER, Deadline, deadline, parse_deadline_header
from remote_framework.exceptions import ConfigurationError, SecurityError
from remote_framework.handler import (
    ContractViolation,
    HandlerError,
    InvalidInput,
    NotFound,
    ResourceHandler,
)
from remote_framework.observability import get_instrumentation
from remote_framework.openapi import filter_parameters
from remote_framework.serving import Headers, Request

from .conversion import a_cable, de_cable, tiene
from .esquema import esquema, metodos, spec_de

logger = logging.getLogger('grpc_puente.servidor')

_POR_ESTADO = {400: grpc.StatusCode.INVALID_ARGUMENT, 401: grpc.StatusCode.UNAUTHENTICATED,
               403: grpc.StatusCode.PERMISSION_DENIED, 404: grpc.StatusCode.NOT_FOUND,
               405: grpc.StatusCode.UNIMPLEMENTED, 409: grpc.StatusCode.ABORTED,
               429: grpc.StatusCode.RESOURCE_EXHAUSTED, 503: grpc.StatusCode.UNAVAILABLE}


class _Abortado(Exception):
    def __init__(self, codigo, detalle, errores=None):
        super().__init__(detalle)
        self.codigo, self.detalle, self.errores = codigo, detalle, errores


class PuertaGrpc:
    """Un contrato servido por gRPC. `handler()` es el `GenericRpcHandler`."""

    def __init__(self, servicio, stores, authenticate=None, anonymous=False, actions=None,
                 lock=None):
        self.spec = spec_de(servicio)
        if authenticate is None and not anonymous:
            raise ConfigurationError(
                f'{self.spec.name}: la puerta gRPC sirve a quien llegue a su puerto. '
                f'Pasa authenticate= (p. ej. serving.signed()) o anonymous=True')
        self.authenticate = authenticate
        self.esquema = esquema(self.spec, lock)
        self.handlers = {r.name: ResourceHandler(r, stores[r.name],
                                                 actions=(actions or {}).get(r.name))
                         for r in self.spec.resources}

    def handler(self):
        manejadores = {}
        for rpc, recurso, operacion, peticion, _respuesta in metodos(self.spec):
            manejadores[rpc] = grpc.unary_unary_rpc_method_handler(
                self._metodo(rpc, recurso, operacion, peticion),
                request_deserializer=None,          # bytes: la firma va sobre ellos
                response_serializer=lambda m: m.SerializeToString())
        return grpc.method_handlers_generic_handler(self.esquema.servicio, manejadores)

    # --- una llamada ---

    def _metodo(self, rpc, recurso, operacion, peticion):
        clase = self.esquema.clase(peticion)
        ruta = self.esquema.ruta(rpc)
        handler = self.handlers[recurso.name]

        def metodo(crudo, contexto):
            cabeceras = Headers((k, v) for k, v in contexto.invocation_metadata()
                                if not k.endswith('-bin'))
            try:
                respuesta = self._atender(ruta, crudo, cabeceras, contexto, clase,
                                          handler, operacion)
            except _Abortado as error:
                if error.errores is not None:
                    contexto.set_trailing_metadata(
                        (('x-errores', json.dumps(error.errores)),))
                contexto.abort(error.codigo, error.detalle)
            return respuesta
        return metodo

    def _atender(self, ruta, crudo, cabeceras, contexto, clase, handler, operacion):
        identidad = None
        if self.authenticate is not None:
            try:
                identidad = self.authenticate(Request(method='POST', path=ruta,
                                                      headers=cabeceras, body=crudo))
            except SecurityError as error:
                logger.warning('Rechazado %s: %s', ruta, error)
                raise _Abortado(grpc.StatusCode.UNAUTHENTICATED, str(error))
        try:
            mensaje = clase.FromString(crudo)
        except Exception as error:      # DecodeError
            raise _Abortado(grpc.StatusCode.INVALID_ARGUMENT, f'mensaje ilegible: {error}')

        cabecera = SETTINGS.get_value('REMOTE_MODEL_CORRELATION_HEADER', CORRELATION_HEADER)
        correlacion = cabeceras.get(cabecera) or uuid.uuid4().hex
        contexto.send_initial_metadata(((cabecera.lower(), correlacion),))
        token = set_context(current_context().merge(
            correlation_id=correlacion,
            user_id=identidad if isinstance(identidad, str) else None))
        try:
            with get_instrumentation().extract(cabeceras):
                plazo = _plazo(cabeceras, contexto)
                if plazo is None:
                    return self._ejecutar(handler, operacion, mensaje)
                with deadline(plazo):
                    return self._ejecutar(handler, operacion, mensaje)
        except (InvalidInput, QueryRefused) as error:
            raise _Abortado(grpc.StatusCode.INVALID_ARGUMENT, str(error), error.errors)
        except NotFound as error:
            raise _Abortado(grpc.StatusCode.NOT_FOUND, str(error))
        except ContractViolation as error:
            raise _Abortado(grpc.StatusCode.INTERNAL, str(error))
        except HandlerError as error:
            raise _Abortado(_POR_ESTADO.get(error.status, grpc.StatusCode.INTERNAL), str(error))
        except _Abortado:
            raise
        except Exception:
            logger.exception('Error sin manejar en %s', ruta)
            raise _Abortado(grpc.StatusCode.INTERNAL, 'Internal server error.')
        finally:
            reset_context(token)

    def _ejecutar(self, handler, operacion, mensaje):
        r = handler.resource
        esquema_ = self.esquema
        if operacion == 'list':
            pagina = handler.list(parse_list(r, _parametros(r, mensaje)))
            respuesta = esquema_.clase(f'List{r.name}Response')(count=pagina.count)
            registro = esquema_.clase(r.name)
            respuesta.results.extend(de_cable(registro, w) for w in pagina.records)
            return respuesta
        registro = esquema_.clase(r.name)
        if operacion == 'get':
            return de_cable(registro, handler.get(mensaje.pk))
        if operacion == 'delete':
            handler.delete(mensaje.pk)
            return esquema_.clase('Vacio')()
        if operacion in ('create', 'update'):
            cuerpo = a_cable(mensaje.valores, r.fields, mascara=set(mensaje.campos))
            if operacion == 'create':
                return de_cable(registro, handler.create(cuerpo))
            return de_cable(registro, handler.update(mensaje.pk, cuerpo,
                                                     partial=mensaje.parcial))
        _, nombre = operacion
        accion = r.action(nombre)
        cuerpo = {p.name: (list(getattr(mensaje, p.name)) if p.many
                           else getattr(mensaje, p.name))
                  for p in accion.params if p.many or tiene(mensaje, p.name)}
        resultado = handler.act(mensaje.pk, nombre, cuerpo)
        if resultado is None:
            return esquema_.clase('Vacio')()
        return de_cable(registro, resultado)


def _texto(valor):
    if isinstance(valor, bool):
        return 'true' if valor else 'false'
    return str(valor)


def _parametros(recurso, mensaje):
    """Los filtros del mensaje como los parámetros de un query string."""
    parametros = []
    for nombre, (_spec, lookup, _negado) in filter_parameters(recurso).items():
        if lookup == 'in':
            valores = list(getattr(mensaje, nombre))
            if valores:
                parametros.append((nombre, [','.join(_texto(v) for v in valores)]))
        elif mensaje.HasField(nombre):
            parametros.append((nombre, [_texto(getattr(mensaje, nombre))]))
    if mensaje.HasField('limit'):
        parametros.append(('limit', [str(mensaje.limit)]))
    if mensaje.offset:
        parametros.append(('offset', [str(mensaje.offset)]))
    if mensaje.ordering:
        parametros.append(('ordering', [','.join(mensaje.ordering)]))
    if 'search' in mensaje.DESCRIPTOR.fields_by_name and mensaje.HasField('search'):
        parametros.append(('search', [mensaje.search]))
    return parametros


def _plazo(cabeceras, contexto):
    candidatos = []
    nativo = contexto.time_remaining()
    if nativo is not None:
        candidatos.append(Deadline.after(nativo))
    entrante = parse_deadline_header(cabeceras.get(
        SETTINGS.get_value('REMOTE_MODEL_DEADLINE_HEADER', DEADLINE_HEADER)))
    if entrante is not None:
        candidatos.append(entrante)
    local = SETTINGS.get_value('REMOTE_MODEL_DEADLINE', None)
    if local is not None:
        candidatos.append(Deadline.after(float(local)))
    return min(candidatos, key=lambda d: d.remaining()) if candidatos else None


def servidor_grpc(servicio, stores, direccion, max_workers=16, **opciones):
    """Un `grpc.Server` arrancado en `direccion` (`'0.0.0.0:9002'`), sin TLS.

    Sin TLS a propósito en este prototipo: ver HALLAZGOS.md (H-14). Devuelve
    el servidor; `server.stop(grace)` lo para.
    """
    puerta = PuertaGrpc(servicio, stores, **opciones)
    servidor = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers))
    servidor.add_generic_rpc_handlers((puerta.handler(),))
    puerto = servidor.add_insecure_port(direccion)
    if puerto == 0:
        raise RuntimeError(f'no se pudo escuchar en {direccion}')
    servidor.start()
    servidor.puerto = puerto
    return servidor
