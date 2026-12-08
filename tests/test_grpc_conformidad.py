"""El puente gRPC contesta lo mismo que HTTP, consulta a consulta.

La referencia es el fake del framework: el servidor real en memoria, al que
el cliente llega por su backend HTTP real. Enfrente, el mismo contrato y los
mismos datos servidos por la puerta gRPC sobre un `MemoryStore`. Si el puente
perdiera un filtro, una página o un null, una de estas comparaciones falla.
Es la idea de la suite de conformidad del framework (`tests/conformance/`),
con una fila más: gRPC.
"""

from decimal import Decimal

import pytest
from remote_framework import contract_of
from remote_framework.client import client
from remote_framework.config import RemoteSettings
from remote_framework.exceptions import InvalidFilter, RemoteNotFound, RemoteValidationError
from remote_framework.handler import MemoryStore
from remote_framework.testing import fake

from comun import semilla
from contratos import Catalogo
from grpc_puente.cliente import GrpcBackend
from grpc_puente.esquema import a_proto, lock_de
from grpc_puente.servidor import servidor_grpc

SPEC = contract_of(Catalogo)
SEMILLA = {'Categoria': semilla.CATEGORIAS, 'Producto': semilla.PRODUCTOS}


@pytest.fixture(scope='module')
def clientes():
    with fake(Catalogo, seed=SEMILLA) as referencia:
        stores = {nombre: MemoryStore(SPEC.resource(nombre), registros)
                  for nombre, registros in SEMILLA.items()}
        servidor = servidor_grpc(Catalogo, stores, '127.0.0.1:0', anonymous=True)
        config = RemoteSettings(REMOTE_MODEL_SECURITY_PROFILE='dev')
        grpc_ = client(Catalogo, backend=GrpcBackend(
            Catalogo, f'127.0.0.1:{servidor.puerto}', config=config))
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
        nuevo = c.Producto.create(sku=f'N-{id(c) % 997}', nombre='nuevo', precio=Decimal('1'),
                                  categoria=1)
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
            c.Producto.create(sku='X', nombre='sin precio', categoria=1)
        assert 'precio' in error.value.error_dict
        with pytest.raises(InvalidFilter):        # antes de salir, en los dos
            list(c.Producto.objects.filter(precio=Decimal('1')))


def test_el_proto_exportado_es_estable_y_el_lock_lo_reproduce():
    assert a_proto(Catalogo) == a_proto(Catalogo)
    assert a_proto(Catalogo, lock=lock_de(Catalogo)) == a_proto(Catalogo)
    assert 'rpc ListProducto(ListProductoRequest) returns (ListProductoResponse);' in \
        a_proto(Catalogo)


@pytest.mark.parametrize('perfil, destino, motivo', [
    ('public', '127.0.0.1:9', 'exige cifrado'),          # sin TLS no hay canal en claro
    ('internal', '127.0.0.1:9', 'exige identidad'),      # sin firma, no
])
def test_el_backend_grpc_aplica_el_perfil_de_seguridad_antes_de_abrir_el_canal(
        perfil, destino, motivo):
    from remote_framework.exceptions import SecurityError
    with pytest.raises(SecurityError, match=motivo):
        GrpcBackend(Catalogo, destino,
                    config=RemoteSettings(REMOTE_MODEL_SECURITY_PROFILE=perfil))


def test_bajo_internal_el_backend_grpc_niega_loopback_y_metadatos_de_nube():
    from remote_framework.exceptions import SecurityError
    config = RemoteSettings(REMOTE_MODEL_SECURITY_PROFILE='internal',
                            REMOTE_MODEL_SIGNING_KEY='k', REMOTE_MODEL_SIGNING_KEY_ID='t')
    for destino in ('127.0.0.1:9001', '169.254.169.254:80'):
        with pytest.raises(SecurityError):
            GrpcBackend(Catalogo, destino, config=config)
    # Una IP privada sí, y el canal va a la IP aprobada sin proxy.
    GrpcBackend(Catalogo, '10.0.0.7:9001', config=config).close()
