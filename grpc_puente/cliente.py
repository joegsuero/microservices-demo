"""El backend gRPC: el cliente generado del contrato, hablando gRPC.

Se enchufa donde va un `HttpBackend`::

    from remote_framework.client import client
    inventario = client(Inventario, backend=GrpcBackend(Inventario, 'localhost:9002',
                                                         config=service_settings('inventario')))
    inventario.Existencia.objects.filter(cantidad__gt=0)       # mismo código que en HTTP

Implementa la interfaz que `RemoteQuerySet` y `ServiceClient` usan de un
backend (`list`, `get`, `create`, `patch`, `update`, `delete`, sus versiones
`a*`, y `request`/`_build_url` para las acciones). Que haya que implementar
estas dos últimas -- con forma de URL -- es uno de los hallazgos: ver H-03.

Política (lo que en HTTP hace `pipeline.py`) reimplementada aquí en pequeño,
porque el pipeline del framework habla de métodos HTTP, URLs, redirecciones y
códigos de estado (H-12):

- firma HMAC del framework (`RequestSigner`) sobre la ruta gRPC y los bytes;
- deadline: `timeout` nativo = lo que quede del deadline actual, y además la
  cabecera del framework;
- contexto (correlation id, tenant, usuario) y `traceparent` como metadatos;
- reintentos con jitter solo en operaciones idempotentes y solo ante
  UNAVAILABLE; los reintentos propios de gRPC quedan desactivados;
- el cortacircuitos compartido del framework, por destino.
"""

import asyncio
import json
import random
import time

import grpc
from remote_framework.binding.rest import parse_value
from remote_framework.config import SETTINGS
from remote_framework.context import context_headers
from remote_framework.deadlines import (
    DEADLINE_HEADER,
    DeadlineExceeded,
    clamp_timeout,
    current_deadline,
)
from remote_framework.exceptions import (
    RemoteAPIError,
    RemoteAuthenticationError,
    RemoteConflict,
    RemoteConnectionError,
    RemoteNotFound,
    RemotePermissionDenied,
    RemoteRateLimited,
    RemoteServerError,
    RemoteTimeout,
    RemoteUnavailable,
    RemoteValidationError,
    SecurityError,
)
from remote_framework.handler import to_wire
from remote_framework.observability import get_instrumentation
from remote_framework.openapi import filter_parameters
from remote_framework.querystring import MatchesNothing, encode_filters
from remote_framework.resilience import get_shared_breaker
from remote_framework.security import URLValidator, get_profile
from remote_framework.signing import RequestSigner

from .conversion import de_cable
from .esquema import esquema, spec_de

_EXCEPCIONES = {
    grpc.StatusCode.INVALID_ARGUMENT: (RemoteValidationError, 400),
    grpc.StatusCode.UNAUTHENTICATED: (RemoteAuthenticationError, 401),
    grpc.StatusCode.PERMISSION_DENIED: (RemotePermissionDenied, 403),
    grpc.StatusCode.NOT_FOUND: (RemoteNotFound, 404),
    grpc.StatusCode.ABORTED: (RemoteConflict, 409),
    grpc.StatusCode.RESOURCE_EXHAUSTED: (RemoteRateLimited, 429),
    grpc.StatusCode.INTERNAL: (RemoteServerError, 500),
    grpc.StatusCode.UNIMPLEMENTED: (RemoteAPIError, 405),
}

#: Ningún reintento por parte de gRPC: los decide este backend, una vez.
_OPCIONES_CANAL = [('grpc.enable_retries', 0)]


class GrpcBackend:
    """Backend del cliente generado sobre gRPC. Sin TLS en este prototipo (H-14)."""

    def __init__(self, servicio, destino, config=None, lock=None, timeout=None,
                 max_retries=None, signer=None, canal=None):
        self.spec = spec_de(servicio)
        self.config = config if config is not None else SETTINGS
        self.destino = destino
        self.esquema = esquema(self.spec, lock)
        self.timeout = float(timeout or self.config.get_value('REMOTE_MODEL_TIMEOUT', 30))
        self.max_retries = int(max_retries if max_retries is not None
                               else self.config.get_value('REMOTE_MODEL_MAX_RETRIES', 3))
        self.backoff = float(self.config.get_value('REMOTE_MODEL_RETRY_BACKOFF', 0.5))
        self.signer = signer or self._firmante()
        self.canal = canal or self._canal()
        self.breaker = get_shared_breaker(
            failure_threshold=self.config.get_value('REMOTE_MODEL_CIRCUIT_FAILURE_THRESHOLD', 5),
            reset_timeout=self.config.get_value('REMOTE_MODEL_CIRCUIT_RESET_TIMEOUT', 30.0))
        self._stubs = {}
        self.llamadas = 0          # para las mediciones

    def _canal(self):
        """El canal, con las mismas reglas de destino que el backend HTTP.

        - El perfil decide: sin TLS en este prototipo, un perfil que exige
          cifrado (`public`) no arranca, en vez de mandar en claro.
        - Bajo `internal` hace falta identidad: aquí, la firma.
        - El destino pasa por el validador SSRF del framework y el canal se
          abre contra la IP aprobada (sin una segunda resolución DNS), con el
          nombre como autoridad.
        - El proxy del entorno se ignora donde el perfil lo dice: `grpcio` lee
          `HTTPS_PROXY` por su cuenta, y por un proxy la IP no va fijada.
        """
        perfil = get_profile(self.config.get_value('REMOTE_MODEL_SECURITY_PROFILE', 'public'))
        exige_https = self.config.get_value('REMOTE_MODEL_REQUIRE_HTTPS', None)
        if perfil.require_https if exige_https is None else exige_https:
            raise SecurityError(
                f"el perfil '{perfil.name}' exige cifrado y el prototipo gRPC todavía no "
                f"tiene TLS: no se abre un canal en claro (HALLAZGOS.md, H-14)")
        if perfil.require_identity and self.signer is None:
            raise SecurityError(
                f"el perfil '{perfil.name}' exige identidad: configura signing_key")
        host, _, puerto = self.destino.rpartition(':')
        aprobadas = URLValidator(
            require_https=False, profile=perfil,
            allowed_hosts=self.config.get_value('REMOTE_MODEL_ALLOWED_HOSTS'),
        ).approve(f'http://{host}:{puerto}/')
        opciones = list(_OPCIONES_CANAL)
        explicito = self.config.get_value('REMOTE_MODEL_TRUST_ENV_PROXIES', None)
        if not (perfil.trust_env_proxies if explicito is None else explicito):
            opciones.append(('grpc.enable_http_proxy', 0))
        objetivo = self.destino
        if aprobadas:
            ip = str(aprobadas[0])
            objetivo = f'[{ip}]:{puerto}' if ':' in ip else f'{ip}:{puerto}'
            opciones.append(('grpc.default_authority', self.destino))
        return grpc.insecure_channel(objetivo, options=opciones)

    def _firmante(self):
        clave = self.config.get_raw('REMOTE_MODEL_SIGNING_KEY')
        if not clave:
            return None
        return RequestSigner(clave, key_id=self.config.get_value('REMOTE_MODEL_SIGNING_KEY_ID'))

    def close(self):
        self.canal.close()

    async def aclose(self):
        self.close()

    # --- la llamada, con su política ---

    def _stub(self, rpc, respuesta):
        if rpc not in self._stubs:
            self._stubs[rpc] = self.canal.unary_unary(
                self.esquema.ruta(rpc), request_serializer=None,
                response_deserializer=self.esquema.clase(respuesta).FromString)
        return self._stubs[rpc]

    def _metadatos(self, ruta, cuerpo):
        cabeceras = dict(context_headers(self.config))
        get_instrumentation().inject(cabeceras)
        activo = current_deadline()
        if activo is not None and self.config.get_value('REMOTE_MODEL_PROPAGATE_DEADLINE', True):
            cabeceras[DEADLINE_HEADER] = str(max(0, int(activo.remaining() * 1000)))
        if self.signer is not None:
            cabeceras.update(self.signer.headers_for('POST', ruta, cuerpo))
        return tuple((k.lower(), str(v)) for k, v in cabeceras.items())

    def _llamar(self, rpc, mensaje, respuesta, idempotente):
        cuerpo = mensaje.SerializeToString()
        ruta = self.esquema.ruta(rpc)
        stub = self._stub(rpc, respuesta)
        servicio = f'grpc://{self.destino}'
        intento = 0
        while True:
            self.breaker.before_request(servicio)
            try:
                timeout = clamp_timeout(self.timeout, ruta)
                # Firma nueva en cada intento: el nonce no se puede repetir.
                self.llamadas += 1
                resultado = stub(cuerpo, timeout=timeout, metadata=self._metadatos(ruta, cuerpo))
            except grpc.RpcError as error:
                codigo = error.code()
                fallo_servidor = codigo in (grpc.StatusCode.UNAVAILABLE,
                                            grpc.StatusCode.INTERNAL,
                                            grpc.StatusCode.DEADLINE_EXCEEDED)
                if fallo_servidor:
                    self.breaker.record_failure(servicio, error)
                else:
                    self.breaker.record_success(servicio)
                if (codigo == grpc.StatusCode.UNAVAILABLE and idempotente
                        and intento < self.max_retries):
                    retraso = random.uniform(0, self.backoff * 2 ** intento)
                    activo = current_deadline()
                    if activo is None or activo.remaining() > retraso:
                        intento += 1
                        time.sleep(retraso)
                        continue
                raise _traducir(error, ruta) from None
            except DeadlineExceeded:
                self.breaker.release(servicio)
                raise
            self.breaker.record_success(servicio)
            return resultado

    # --- la interfaz de backend ---

    def list(self, model, filters=None, limit=None, offset=None, ordering=None):
        recurso = model.resource
        try:
            base = self._peticion_lista(recurso, filters, ordering)
        except MatchesNothing:
            return {'results': [], 'count': 0}
        clase = self.esquema.clase(f'List{recurso.name}Request')
        resultados, total, posicion = [], None, offset or 0
        while True:
            peticion = clase()
            peticion.CopyFrom(base)
            pedido = None if limit is None else limit - len(resultados)
            if pedido is not None:
                peticion.limit = pedido
            peticion.offset = posicion
            pagina = self._llamar(f'List{recurso.name}', peticion,
                                  f'List{recurso.name}Response', idempotente=True)
            total = pagina.count
            resultados += [_registro_a_cable(recurso, r) for r in pagina.results]
            posicion += len(pagina.results)
            # Igual que HttpBackend.list: se piden páginas hasta tener `limit`
            # o el total; nunca una página vacía más.
            if limit == 0 or not pagina.results or posicion >= total:
                break
            if limit is not None and len(resultados) >= limit:
                break
        return {'results': resultados, 'count': total}

    def _peticion_lista(self, recurso, filters, ordering):
        declarados = filter_parameters(recurso)
        clase = self.esquema.clase(f'List{recurso.name}Request')
        peticion = clase()
        for nombre, texto in encode_filters(dict(filters or {})).items():
            if nombre not in declarados:
                # Lo mismo que respondería el servidor; el cliente generado ya
                # lo rechaza antes, esto cubre a quien use el backend directo.
                raise RemoteValidationError(f'{nombre}: no es un filtro de {recurso.name}',
                                            400, {nombre: ['no es un filtro']})
            spec, lookup, _ = declarados[nombre]
            if lookup == 'in':
                partes = str(texto).split(',')
                getattr(peticion, nombre).extend(
                    _a_proto(spec, parse_value(spec, p)) for p in partes)
            elif lookup == 'isnull':
                setattr(peticion, nombre, str(texto).lower() == 'true')
            else:
                setattr(peticion, nombre, _a_proto(spec, parse_value(spec, _texto(texto))))
        if ordering:
            peticion.ordering.extend(ordering)
        return peticion

    def get(self, model, remote_id):
        recurso = model.resource
        peticion = self.esquema.clase(f'Get{recurso.name}Request')(pk=remote_id)
        respuesta = self._llamar(f'Get{recurso.name}', peticion, recurso.name, idempotente=True)
        return model(**_registro_a_cable(recurso, respuesta))

    def create(self, model, data):
        recurso = model.resource
        peticion = self.esquema.clase(f'Create{recurso.name}Request')()
        peticion.valores.CopyFrom(self._escritura(recurso, data))
        peticion.campos.extend(data)
        respuesta = self._llamar(f'Create{recurso.name}', peticion, recurso.name,
                                 idempotente=False)
        return model(**_registro_a_cable(recurso, respuesta))

    def _actualizar(self, model, remote_id, data, parcial):
        recurso = model.resource
        peticion = self.esquema.clase(f'Update{recurso.name}Request')(
            pk=remote_id, parcial=parcial)
        peticion.valores.CopyFrom(self._escritura(recurso, data))
        peticion.campos.extend(data)
        respuesta = self._llamar(f'Update{recurso.name}', peticion, recurso.name,
                                 idempotente=not parcial)
        return model(**_registro_a_cable(recurso, respuesta))

    def update(self, model, remote_id, data):
        return self._actualizar(model, remote_id, data, parcial=False)

    def patch(self, model, remote_id, data):
        return self._actualizar(model, remote_id, data, parcial=True)

    def delete(self, model, remote_id, get_instance=False):
        recurso = model.resource
        peticion = self.esquema.clase(f'Delete{recurso.name}Request')(pk=remote_id)
        self._llamar(f'Delete{recurso.name}', peticion, 'Vacio', idempotente=True)

    def _escritura(self, recurso, data):
        clase = self.esquema.clase(f'{recurso.name}Escritura')
        cable = {}
        for nombre, valor in data.items():
            spec = recurso.field(nombre)
            cable[nombre] = to_wire(spec, valor)
        return de_cable(clase, cable)

    def count(self, model, filters=None):
        return self.list(model, filters=filters, limit=0)['count']

    # --- acciones: lo que ResourceClient.act() pide, con forma de URL (H-03) ---

    def _build_url(self, model, remote_id=None):
        return f'{model.resource.name}|{remote_id}|'

    def request(self, method, url, json=None, headers=None, **_):
        nombre_recurso, pk, accion = url.split('|')
        recurso = self.spec.resource(nombre_recurso)
        spec = recurso.action(accion.strip('/'))
        rpc = ''.join(p.capitalize() for p in spec.name.split('_')) + recurso.name
        clase = self.esquema.clase(f'{rpc}Request')
        valores = {'pk': recurso.pk.type(pk)}
        for p in spec.params:
            if p.name in (json or {}):
                valores[p.name] = (json or {})[p.name]
        respuesta = self._llamar(rpc, de_cable(clase, valores),
                                 recurso.name if spec.returns == 'record' else 'Vacio',
                                 idempotente=spec.idempotent)
        if spec.returns == 'nothing':
            return None
        return _registro_a_cable(recurso, respuesta)

    # --- async: hilos, en este prototipo (H-15) ---

    async def alist(self, model, **kwargs):
        return await asyncio.to_thread(self.list, model, **kwargs)

    async def aget(self, model, remote_id):
        return await asyncio.to_thread(self.get, model, remote_id)

    async def acreate(self, model, data):
        return await asyncio.to_thread(self.create, model, data)


def _texto(valor):
    return valor if isinstance(valor, str) else str(valor)


def _a_proto(spec, valor):
    """Un valor Python del tipo del contrato, como va en el mensaje."""
    if spec.type in (bool, int, float, str):
        return valor
    return to_wire(spec, valor)


def _registro_a_cable(recurso, mensaje):
    salida = {}
    for spec in recurso.fields:
        if spec.many:
            salida[spec.name] = list(getattr(mensaje, spec.name))
        elif spec.nullable and not mensaje.HasField(spec.name):
            salida[spec.name] = None
        else:
            salida[spec.name] = getattr(mensaje, spec.name)
    return salida


def _traducir(error, ruta):
    codigo = error.code()
    detalle = error.details() or codigo.name
    if codigo == grpc.StatusCode.DEADLINE_EXCEEDED:
        return RemoteTimeout(f'{ruta}: sin respuesta a tiempo ({detalle})')
    if codigo == grpc.StatusCode.UNAVAILABLE:
        return RemoteUnavailable(f'{ruta}: {detalle}', 503)
    clase, estado = _EXCEPCIONES.get(codigo, (RemoteAPIError, None))
    datos = {'detail': detalle}
    for clave, valor in (error.trailing_metadata() or ()):
        if clave == 'x-errores':
            datos = json.loads(valor)
    return clase(f'{ruta}: {detalle}', estado, datos)


__all__ = ['GrpcBackend', 'RemoteConnectionError']
