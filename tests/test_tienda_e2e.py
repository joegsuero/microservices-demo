"""La tienda entera, de punta a punta: cuatro procesos, tres frameworks, dos transportes.

Cada prueba corre dos veces: con los servicios llamándose por HTTP y por gRPC
(fixture `malla`). Lo que se compra por la tienda (FastAPI) pasa por pedidos
(Flask), que consulta el catálogo (Django) y reserva en el inventario
(FastAPI + SQLAlchemy).
"""

import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import grpc
import pytest
import requests
from remote_framework.client import backend_for, client
from remote_framework.config import ServiceSettings, service_settings
from remote_framework.exceptions import InvalidFilter, RemoteAuthenticationError

from comun import topologia
from comun.conexion import conectar
from contratos import Catalogo, Inventario, Pedidos


def _directo(contrato, transporte, config=None):
    """Un cliente de este proceso a un servicio, por el transporte pedido."""
    os.environ['TIENDA_TRANSPORTE'] = transporte
    try:
        if config is None:
            return conectar(contrato)
        return client(contrato, backend=backend_for(contrato, config=config))
    finally:
        os.environ.pop('TIENDA_TRANSPORTE', None)


def _disponible(tienda, producto):
    return tienda.get(f'/productos/{producto}').json()['disponible']


def _precio(tienda, producto):
    return tienda.get(f'/productos/{producto}').json()['precio']


def test_la_tienda_ve_a_los_tres_servicios_por_el_transporte_elegido(malla, tienda):
    salud = tienda.get('/salud').json()
    assert salud['dependencias'] == {'catalogo': 'ok', 'inventario': 'ok', 'pedidos': 'ok'}
    assert set(salud['transporte'].values()) == {malla.transporte}


def test_el_escaparate_junta_catalogo_e_inventario_siguiendo_las_paginas(malla, tienda):
    escaparate = tienda.get('/escaparate').json()
    # 64 activos: más que una página del catálogo (20) y del inventario (50).
    assert len(escaparate) == 64
    por_sku = {p['sku']: p for p in escaparate}
    assert 'TIJE-07' not in por_sku                        # descatalogado
    assert por_sku['MANG-06']['categoria'] == 'jardin'
    assert all(p['disponible'] > 0 for p in escaparate)
    filtrado = tienda.get('/escaparate', params={'buscar': 'serie 1', 'precio_max': '0.15'})
    assert [p['sku'] for p in filtrado.json()] == [f'TORN-{n}' for n in
                                                   ('10', '11', '12', '13', '14', '15')]


def test_comprar_reserva_y_cancelar_libera_una_sola_vez(malla, tienda):
    antes = _disponible(tienda, 2), _disponible(tienda, 3)
    compra = tienda.post('/comprar', {'cliente': f'ana-{malla.transporte}', 'lineas': [
        {'producto': 2, 'cantidad': 3}, {'producto': 3, 'cantidad': 1}]})
    assert compra.status_code == 201, compra.text
    pedido = compra.json()
    assert pedido['estado'] == 'confirmado'
    assert [(r['sku'], r['cantidad'], r['subtotal']) for r in pedido['lineas']] == [
        ('DEST-02', 3, '14.97'), ('TALA-03', 1, _precio(tienda, 3))]
    assert pedido['total'] == str(sum(Decimal(r['subtotal']) for r in pedido['lineas']))
    assert (_disponible(tienda, 2), _disponible(tienda, 3)) == (antes[0] - 3, antes[1] - 1)
    assert [p['id'] for p in tienda.get('/pedidos', params={
        'cliente': f'ana-{malla.transporte}'}).json()] == [pedido['id']]

    for _ in range(2):          # la segunda cancelación no libera otra vez
        cancelado = tienda.post(f'/pedidos/{pedido["id"]}/cancelar', {'motivo': 'prueba'})
        assert cancelado.status_code == 200 and cancelado.json()['estado'] == 'cancelado'
        assert (_disponible(tienda, 2), _disponible(tienda, 3)) == antes


def test_si_una_linea_no_se_puede_reservar_las_demas_se_devuelven(malla, tienda):
    # La primera línea se reserva; la segunda pide más de lo que hay. Sin
    # pedido, la primera reserva no puede quedarse (compensación).
    antes = _disponible(tienda, 2)
    respuesta = tienda.post('/comprar', {'cliente': 'carla', 'lineas': [
        {'producto': 2, 'cantidad': 1}, {'producto': 5, 'cantidad': 1000}]})
    assert respuesta.status_code == 400
    assert 'solo hay' in ' '.join(respuesta.json()['detail']['cantidad'])
    assert _disponible(tienda, 2) == antes


@pytest.mark.parametrize('lineas, campo, texto', [
    ([{'producto': 999}], 'lineas', 'línea 1: el producto 999 no existe'),
    ([{'producto': 1}, {'producto': 7}], 'lineas', 'línea 2: '),
    ([{'producto': 5, 'cantidad': 1000}], 'cantidad', 'solo hay'),
    ([{'producto': 5}, {'producto': 5}], 'lineas', 'el producto 5 está en más de una línea'),
    ([], 'lineas', 'al menos una línea'),
    # Lo descarta el contrato, en el cliente de la tienda: ni sale, y dice
    # qué línea (H-08, H-05).
    ([{'producto': 1}, {'producto': 5, 'cantidad': 0}], 'lineas',
     'element 1: cantidad: less than its minimum of 1'),
])
def test_los_errores_de_negocio_llegan_campo_a_campo_desde_el_servicio_que_los_detecta(
        malla, tienda, lineas, campo, texto):
    respuesta = tienda.post('/comprar', {'cliente': 'beto', 'lineas': lineas})
    assert respuesta.status_code == 400, respuesta.text
    assert texto in ' '.join(respuesta.json()['detail'][campo])


def test_compras_simultaneas_no_venden_mas_de_lo_que_hay(malla, tienda):
    producto = 4                                     # TORN-04: 10 unidades
    antes = _disponible(tienda, producto)
    with ThreadPoolExecutor(25) as hilos:
        estados = list(hilos.map(lambda i: tienda.post('/comprar', {
            'cliente': f'masa-{i}', 'lineas': [{'producto': producto}]}).status_code,
            range(25)))
    confirmadas = estados.count(201)
    # 400: agotado. 409: perdió la carrera más veces de las que el inventario
    # reintenta (ADR-024); el pedido no se creó y puede repetirse.
    assert set(estados) <= {201, 400, 409}
    assert 1 <= confirmadas <= antes
    assert _disponible(tienda, producto) == antes - confirmadas


def test_el_informe_de_django_llama_al_inventario_por_el_transporte_elegido(malla):
    informe = requests.get('http://127.0.0.1:8001/reportes/stock-bajo/',
                           params={'umbral': 3}, timeout=10).json()
    assert informe['transporte'] == malla.transporte
    assert 'TALA-03' in [p['sku'] for p in informe['productos']]
    # El RemoteModel declarado desde el contrato contesta lo mismo, y por el
    # mismo transporte (H-04).
    orm = requests.get('http://127.0.0.1:8001/reportes/stock-bajo-orm/',
                       params={'umbral': 3}, timeout=10).json()
    assert orm['productos'] == informe['productos']
    assert orm['backend'] == {'http': 'HttpBackend', 'grpc': 'GrpcBackend'}[malla.transporte]


@pytest.mark.parametrize('transporte', ['http', 'grpc'])
def test_cada_servicio_rechaza_a_quien_no_firma_o_no_es_un_llamante_permitido(
        malla, transporte):
    # Sin firma.
    assert requests.get('http://127.0.0.1:8002/api/v1/existencias/',
                        timeout=5).status_code == 401
    canal = grpc.insecure_channel(f'127.0.0.1:{topologia.puerto("inventario", "grpc")}')
    with pytest.raises(grpc.RpcError) as error:
        canal.unary_unary('/inventario.v1.Inventario/GetExistencia')(b'', timeout=5)
    assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
    # Firmando con una clave válida, pero de un par que no existe: el catálogo
    # no está entre los llamantes de pedidos.
    os.environ['TIENDA_TRANSPORTE'] = transporte
    url = topologia.url('pedidos')
    os.environ.pop('TIENDA_TRANSPORTE')
    intruso = ServiceSettings('pedidos', {
        'url': url, 'profile': 'dev',
        'signing_key': topologia.clave('catalogo', 'pedidos'), 'signing_key_id': 'catalogo'})
    with pytest.raises(RemoteAuthenticationError):
        _directo(Pedidos, transporte, config=intruso).Pedido.objects.count()


def test_http_y_grpc_devuelven_los_mismos_registros_de_cada_servicio(malla):
    consultas = [
        (Catalogo, lambda c: c.Producto.objects.filter(categoria__in=[1, 3])
         .order_by('-precio')),
        (Catalogo, lambda c: c.Categoria.objects.all()),
        (Inventario, lambda c: c.Existencia.objects.filter(cantidad__lt=50)
         .exclude(almacen='norte')),
        (Pedidos, lambda c: c.Pedido.objects.filter(estado='confirmado').order_by('-total')[:7]),
    ]
    for contrato, consulta in consultas:
        por_http = [r.as_dict() for r in consulta(_directo(contrato, 'http'))]
        por_grpc = [r.as_dict() for r in consulta(_directo(contrato, 'grpc'))]
        assert por_http == por_grpc and por_http


def test_un_filtro_que_el_contrato_no_declara_no_sale_a_la_red(malla):
    for transporte in ('http', 'grpc'):
        inventario = _directo(Inventario, transporte)
        with pytest.raises(InvalidFilter, match='reservada'):
            inventario.Existencia.objects.filter(reservada__gt=0).count()


def test_si_cae_el_inventario_la_tienda_responde_503_y_se_recupera_sola(malla, tienda):
    malla.parar('inventario')
    try:
        respuesta = tienda.post('/comprar', {'cliente': 'caida',
                                             'lineas': [{'producto': 1}]})
        assert respuesta.status_code == 503, respuesta.text
        assert tienda.get('/productos/1').status_code == 503
        # El catálogo sigue: lo que no depende del inventario funciona.
        assert requests.get('http://127.0.0.1:8001/salud', timeout=5).status_code == 200
    finally:
        malla.arrancar('inventario')
    # El circuito se vuelve a probar a los 3 s (ver comun/topologia.py).
    import time
    limite = time.monotonic() + 15
    while time.monotonic() < limite:
        respuesta = tienda.post('/comprar', {'cliente': 'caida', 'lineas': [{'producto': 1}]})
        if respuesta.status_code == 201:
            break
        time.sleep(0.5)
    assert respuesta.status_code == 201, respuesta.text


def test_la_configuracion_de_cada_destino_es_suya(malla):
    # La clave con la que este proceso firma al catálogo no es la del
    # inventario: comprometer uno no permite firmar al otro.
    assert (service_settings('catalogo').get_value('REMOTE_MODEL_SIGNING_KEY')
            != service_settings('inventario').get_value('REMOTE_MODEL_SIGNING_KEY'))
