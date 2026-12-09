"""La puerta gRPC del framework contesta lo mismo que HTTP, consulta a consulta.

La referencia es el fake del framework: el servidor real en memoria, al que
el cliente llega por su backend HTTP real. Enfrente, el mismo contrato y los
mismos datos servidos por `grpc_server` sobre un `MemoryStore`, con el lock de
protobuf que está junto al contrato. Antes era el prototipo de esta demo
(`grpc_puente/`, ~940 líneas); el framework lo trae ya (ADR-025) y se borró.
"""

from decimal import Decimal

import pytest
from remote_framework import contract_of
from remote_framework.backends.grpc_backend import GrpcBackend
from remote_framework.binding.protobuf import load_lock, to_proto
from remote_framework.client import client
from remote_framework.config import ServiceSettings
from remote_framework.exceptions import InvalidFilter, RemoteNotFound, RemoteValidationError
from remote_framework.grpc_server import grpc_server
from remote_framework.handler import MemoryStore
from remote_framework.testing import fake

from comun import semilla
from contratos import Catalogo

SPEC = contract_of(Catalogo)
SEMILLA = {'Categoria': semilla.CATEGORIAS, 'Producto': semilla.PRODUCTOS}


def _config(url, **otros):
    return ServiceSettings('catalogo', {'url': url, 'profile': 'dev', **otros})


@pytest.fixture(scope='module')
def clientes():
    with fake(Catalogo, seed=SEMILLA) as referencia:
        stores = {nombre: MemoryStore(SPEC.resource(nombre), registros)
                  for nombre, registros in SEMILLA.items()}
        servidor = grpc_server(Catalogo, stores, '127.0.0.1:0', anonymous=True)
        # Solo cambia la URL: el esquema grpc:// elige el backend.
        from remote_framework.client import backend_for
        grpc_ = client(Catalogo, backend=backend_for(
            Catalogo, config=_config(f'grpc://127.0.0.1:{servidor.port}')))
        assert isinstance(grpc_.backend, GrpcBackend)
        yield referencia.client(), grpc_
        servidor.stop(0)


CONSULTAS = {
    'todo (4 páginas)': lambda c: c.Producto.objects.all(),
    'exacto': lambda c: c.Producto.objects.filter(sku='MART-01'),
    'in': lambda c: c.Producto.objects.filter(sku__in=['MART-01', 'TACO-05', 'NO-EXISTE']),
    'in vacío': lambda c: c.Producto.objects.filter(sku__in=[]),
    'rango decimal': lambda c: c.Producto.objects.filter(precio__gte=Decimal('2.10'),
                                                         precio__lt=Decimal('24.90')),
    'icontains': lambda c: c.Producto.objects.filter(nombre__icontains='TORN'),
    'booleano': lambda c: c.Producto.objects.filter(activo=False),
    'exclude': lambda c: c.Producto.objects.exclude(categoria=2),
    'exclude in': lambda c: c.Producto.objects.exclude(categoria__in=[1, 2]),
    'orden inverso': lambda c: c.Producto.objects.order_by('-precio', 'nombre'),
    'rebanada': lambda c: c.Producto.objects.order_by('nombre')[5:27],
    'referencia': lambda c: c.Producto.objects.filter(categoria=3),
    'otro recurso': lambda c: c.Categoria.objects.order_by('-nombre'),
}


@pytest.mark.parametrize('nombre', list(CONSULTAS))
def test_cada_consulta_devuelve_lo_mismo_por_grpc_que_por_http(clientes, nombre):
    http, grpc_ = clientes
    esperado = [r.as_dict() for r in CONSULTAS[nombre](http)]
    obtenido = [r.as_dict() for r in CONSULTAS[nombre](grpc_)]
    assert obtenido == esperado
    assert CONSULTAS[nombre](grpc_).count() == CONSULTAS[nombre](http).count()


def test_los_valores_llegan_con_su_tipo(clientes):
    _, grpc_ = clientes
    martillo = grpc_.Producto.get(1)
    assert martillo.precio == Decimal('12.50') and isinstance(martillo.precio, Decimal)
    assert martillo.etiquetas == ['acero', 'basico']


def test_alta_y_modificacion_parcial_respetan_los_defaults_y_la_mascara(clientes):
    http, grpc_ = clientes
    for c in (http, grpc_):
        nuevo = c.Producto.create(sku=f'NUEV-{id(c) % 97:02d}', nombre='nuevo',
                                  precio=Decimal('1'), categoria=1)
        # activo y etiquetas no se enviaron: valen sus defaults del contrato.
        assert (nuevo.activo, nuevo.etiquetas) == (True, [])
        cambiado = c.Producto.update(nuevo.id, etiquetas=[])
        assert cambiado.nombre == 'nuevo' and cambiado.etiquetas == []


def test_los_errores_son_las_mismas_excepciones(clientes):
    http, grpc_ = clientes
    for c in (http, grpc_):
        with pytest.raises(RemoteNotFound):
            c.Producto.get(9999)
        with pytest.raises(RemoteValidationError) as error:
            c.Producto.create(sku='SINP-01', nombre='sin precio', categoria=1)
        assert 'precio' in error.value.error_dict
        # Lo que el contrato descarta no llega a salir, por ningún transporte.
        with pytest.raises(RemoteValidationError) as error:
            c.Producto.create(sku='x', nombre='mal', precio=Decimal('-1'), categoria=1)
        assert error.value.status_code is None
        assert set(error.value.error_dict) == {'sku', 'precio'}
        with pytest.raises(InvalidFilter):        # antes de salir, en los dos
            list(c.Producto.objects.filter(precio=Decimal('1')))


def test_el_proto_sale_del_contrato_y_del_lock_que_se_versiona():
    lock = load_lock(Catalogo)            # contratos/catalogo.v1.lock.json
    assert to_proto(Catalogo, lock) == to_proto(Catalogo, lock)
    assert 'rpc ListProducto(ListProductoRequest) returns (ProductoPage);' in \
        to_proto(Catalogo, lock)


@pytest.mark.parametrize('perfil, url, motivo', [
    ('public', 'grpc://10.0.0.7:9', 'plaintext gRPC'),   # sin TLS no hay canal en claro
    ('internal', 'grpc://10.0.0.7:9', 'identity'),       # sin identidad, no
])
def test_el_backend_grpc_aplica_el_perfil_de_seguridad_antes_de_abrir_el_canal(
        perfil, url, motivo):
    from remote_framework.exceptions import SecurityError
    with pytest.raises(SecurityError, match=motivo):
        GrpcBackend(Catalogo, config=_config(url, profile=perfil))


def test_bajo_internal_la_firma_es_identidad_y_se_niega_loopback():
    # H-21: firmar basta como identidad; y el validador de destinos de HTTP
    # vale igual para gRPC, en la primera llamada como en HTTP.
    from remote_framework.exceptions import SecurityError
    firmado = {'profile': 'internal', 'signing_key': 'k', 'signing_key_id': 't'}
    for destino in ('grpc://127.0.0.1:9001', 'grpc://169.254.169.254:80'):
        remoto = client(Catalogo, backend=GrpcBackend(Catalogo, config=_config(destino, **firmado)))
        with pytest.raises(SecurityError, match='blocked'):
            remoto.Producto.get(1)
    GrpcBackend(Catalogo, config=_config('grpc://10.0.0.7:9001', **firmado)).close()
