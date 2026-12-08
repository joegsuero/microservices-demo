"""Del contrato a protobuf, en memoria: sin `protoc` y sin código generado.

Prototipo de las tareas 6.1-6.3 del plan del framework
(`docs/PLAN_FRAMEWORK_MICROSERVICIOS.md`). Construye un `FileDescriptorProto`
a partir de un `ServiceSpec`, lo carga en un `DescriptorPool` propio y pide a
`message_factory` las clases de mensaje. `a_proto()` escribe el mismo esquema
como texto `.proto`, para consumidores en otros lenguajes.

Correspondencia de tipos (la del §6.2 del plan, salvo `datetime`):

    int -> int64     float -> double    bool -> bool    str -> string
    Decimal, date, datetime, UUID -> string, en su forma JSON del binding REST

`datetime` va como texto ISO y no como `google.protobuf.Timestamp` a
propósito: así el valor que viaja es exactamente el del binding REST, y el
servidor gRPC reutiliza la validación de entrada del `ResourceHandler` sin una
segunda conversión. Ver HALLAZGOS.md (H-13).

**Numeración.** Los números de campo salen de un *lock* (campo -> número) si
se pasa uno; si no, del orden de declaración. Lo segundo es justo lo que el
plan (decisión 6) prohíbe en producción: reordenar dos campos del contrato
cambiaría su número y corrompería los datos sin error. `lock_de()` genera el
lock inicial para commitearlo.
"""

import datetime
import decimal
import uuid

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from remote_framework.contract import ServiceSpec, contract_of
from remote_framework.openapi import filter_parameters

F = descriptor_pb2.FieldDescriptorProto

TIPOS = {
    bool: F.TYPE_BOOL,
    int: F.TYPE_INT64,
    float: F.TYPE_DOUBLE,
    str: F.TYPE_STRING,
    decimal.Decimal: F.TYPE_STRING,
    datetime.date: F.TYPE_STRING,
    datetime.datetime: F.TYPE_STRING,
    uuid.UUID: F.TYPE_STRING,
}

_NOMBRES_TIPO = {F.TYPE_BOOL: 'bool', F.TYPE_INT64: 'int64', F.TYPE_DOUBLE: 'double',
                 F.TYPE_STRING: 'string'}


def spec_de(servicio):
    return servicio if isinstance(servicio, ServiceSpec) else contract_of(servicio)


def paquete(spec):
    return f'{spec.name}.{spec.version}'


def nombre_servicio(spec):
    """`catalogo.v1.Catalogo`: el nombre completo del servicio gRPC."""
    return f'{paquete(spec)}.{spec.name.capitalize()}'


# --- los métodos que expone cada recurso ------------------------------------

def metodos(spec):
    """`[(rpc, recurso, operación, petición, respuesta)]` en orden estable."""
    salida = []
    for r in spec.resources:
        n = r.name
        ops = r.operations
        if 'list' in ops:
            salida.append((f'List{n}', r, 'list', f'List{n}Request', f'List{n}Response'))
        if 'get' in ops:
            salida.append((f'Get{n}', r, 'get', f'Get{n}Request', n))
        if 'create' in ops:
            salida.append((f'Create{n}', r, 'create', f'Create{n}Request', n))
        if 'update' in ops:
            salida.append((f'Update{n}', r, 'update', f'Update{n}Request', n))
        if 'delete' in ops:
            salida.append((f'Delete{n}', r, 'delete', f'Delete{n}Request', 'Vacio'))
        for accion in r.actions:
            rpc = f'{_camel(accion.name)}{n}'
            salida.append((rpc, r, ('act', accion.name), f'{rpc}Request',
                           n if accion.returns == 'record' else 'Vacio'))
    return salida


def _camel(nombre):
    return ''.join(parte.capitalize() for parte in nombre.split('_'))


# --- el descriptor ------------------------------------------------------------

def lock_de(servicio):
    """El lock inicial: `{mensaje: {campo: número}}`, para commitearlo."""
    archivo = _archivo(spec_de(servicio), lock=None)
    return {m.name: {f.name: f.number for f in m.field} for m in archivo.message_type}


def _archivo(spec, lock):
    archivo = descriptor_pb2.FileDescriptorProto(
        name=f'{spec.name}_{spec.version}.proto', package=paquete(spec), syntax='proto3')
    for r in spec.resources:
        _registro(archivo, r, lock)
        if 'list' in r.operations:
            _lista(archivo, r, lock)
        clave = r.pk
        if 'get' in r.operations:
            _mensaje(archivo, f'Get{r.name}Request', [('pk', clave.type, False, False)], lock)
        if 'delete' in r.operations:
            _mensaje(archivo, f'Delete{r.name}Request', [('pk', clave.type, False, False)], lock)
        if 'create' in r.operations or 'update' in r.operations:
            _escritura(archivo, r, lock)
        for accion in r.actions:
            rpc = f'{_camel(accion.name)}{r.name}'
            # Todos los parámetros con presencia: así se distingue "no
            # enviado" (vale el default) de "enviado a cero".
            campos = [('pk', clave.type, False, False)] + [
                (p.name, p.type, True, p.many) for p in accion.params]
            _mensaje(archivo, f'{rpc}Request', campos, lock)
    _mensaje(archivo, 'Vacio', [], lock)

    servicio = archivo.service.add(name=spec.name.capitalize())
    for rpc, _, _, peticion, respuesta in metodos(spec):
        servicio.method.add(name=rpc, input_type=f'.{paquete(spec)}.{peticion}',
                            output_type=f'.{paquete(spec)}.{respuesta}')
    return archivo


def _numero(lock, mensaje, campo, siguiente):
    if lock is None:
        return siguiente
    try:
        return lock[mensaje][campo]
    except KeyError:
        raise ValueError(f'{mensaje}.{campo} no está en el lock: un campo nuevo necesita '
                         f'un número nuevo, nunca uno reutilizado')


def _mensaje(archivo, nombre, campos, lock, oneofs_desde=0):
    """`campos` = `[(nombre, tipo_python | 'Mensaje', con_presencia, repetido)]`."""
    mensaje = archivo.message_type.add(name=nombre)
    for i, (campo, tipo, presencia, repetido) in enumerate(campos, start=1):
        f = mensaje.field.add(name=campo, number=_numero(lock, nombre, campo, i))
        if isinstance(tipo, str):
            f.type = F.TYPE_MESSAGE
            f.type_name = f'.{archivo.package}.{tipo}'
        else:
            f.type = TIPOS[tipo]
        if repetido:
            f.label = F.LABEL_REPEATED
        else:
            f.label = F.LABEL_OPTIONAL
            if presencia and not isinstance(tipo, str):
                # proto3 `optional`: un oneof sintético por campo.
                f.proto3_optional = True
                f.oneof_index = len(mensaje.oneof_decl)
                mensaje.oneof_decl.add(name=f'_{campo}')
    return mensaje


def _registro(archivo, r, lock):
    _mensaje(archivo, r.name, [(f.name, f.type, f.nullable, f.many) for f in r.fields], lock)


def _escritura(archivo, r, lock):
    escribibles = [(f.name, f.type, True, f.many) for f in r.fields
                   if not f.read_only or f.pk]
    _mensaje(archivo, f'{r.name}Escritura', escribibles, lock)
    # `campos` es la máscara: qué valores trae la petición. Sin ella no se
    # distingue una lista vacía de una lista no enviada, ni un null de un
    # campo ausente en un PATCH.
    nombre = r.name
    if 'create' in r.operations:
        _mensaje(archivo, f'Create{nombre}Request',
                 [('valores', f'{nombre}Escritura', False, False),
                  ('campos', str, False, True)], lock)
    if 'update' in r.operations:
        _mensaje(archivo, f'Update{nombre}Request',
                 [('pk', r.pk.type, False, False),
                  ('valores', f'{nombre}Escritura', False, False),
                  ('campos', str, False, True),
                  ('parcial', bool, False, False)], lock)


def _lista(archivo, r, lock):
    campos = []
    for nombre, (spec, lookup, _negado) in filter_parameters(r).items():
        if lookup == 'in':
            campos.append((nombre, spec.type, False, True))
        elif lookup == 'isnull':
            campos.append((nombre, bool, True, False))
        else:
            campos.append((nombre, spec.type, True, False))
    campos += [('limit', int, True, False), ('offset', int, False, False),
               ('ordering', str, False, True)]
    if any(f.searchable for f in r.fields):
        campos.append(('search', str, True, False))
    _mensaje(archivo, f'List{r.name}Request', campos, lock)
    _mensaje(archivo, f'List{r.name}Response',
             [('count', int, False, False), ('results', r.name, False, True)], lock)


# --- las clases ---------------------------------------------------------------

class Esquema:
    """Las clases de mensaje de un servicio, y su descriptor."""

    def __init__(self, servicio, lock=None):
        self.spec = spec_de(servicio)
        self.archivo = _archivo(self.spec, lock)
        self.pool = descriptor_pool.DescriptorPool()
        self.pool.Add(self.archivo)
        self.servicio = nombre_servicio(self.spec)
        self._clases = {}

    def clase(self, nombre):
        if nombre not in self._clases:
            descriptor = self.pool.FindMessageTypeByName(f'{paquete(self.spec)}.{nombre}')
            self._clases[nombre] = message_factory.GetMessageClass(descriptor)
        return self._clases[nombre]

    def ruta(self, rpc):
        return f'/{self.servicio}/{rpc}'


_CACHE = {}


def esquema(servicio, lock=None):
    spec = spec_de(servicio)
    clave = (spec, repr(lock))
    if clave not in _CACHE:
        _CACHE[clave] = Esquema(spec, lock)
    return _CACHE[clave]


# --- el .proto en texto ---------------------------------------------------------

def a_proto(servicio, lock=None):
    """El esquema como fichero `.proto`, estable byte a byte."""
    archivo = _archivo(spec_de(servicio), lock)
    lineas = ['// Generado del contrato. No editar a mano.', 'syntax = "proto3";', '',
              f'package {archivo.package};', '']
    for mensaje in archivo.message_type:
        lineas.append(f'message {mensaje.name} {{')
        for f in mensaje.field:
            if f.type == F.TYPE_MESSAGE:
                tipo = f.type_name.rsplit('.', 1)[-1]
            else:
                tipo = _NOMBRES_TIPO[f.type]
            if f.label == F.LABEL_REPEATED:
                prefijo = 'repeated '
            elif f.proto3_optional:
                prefijo = 'optional '
            else:
                prefijo = ''
            lineas.append(f'  {prefijo}{tipo} {f.name} = {f.number};')
        lineas += ['}', '']
    for servicio in archivo.service:
        lineas.append(f'service {servicio.name} {{')
        for m in servicio.method:
            entrada = m.input_type.rsplit('.', 1)[-1]
            salida = m.output_type.rsplit('.', 1)[-1]
            lineas.append(f'  rpc {m.name}({entrada}) returns ({salida});')
        lineas += ['}', '']
    return '\n'.join(lineas)
