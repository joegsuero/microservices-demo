"""Fallos: un proveedor caído, un servicio lento, uno parado, Redis parado.

Lo que se comprueba en todos: el cliente recibe un 5xx claro (nunca un 500
mudo), y no queda stock reservado ni dinero cobrado sin pedido.
"""

from __future__ import annotations

import time
import uuid

import pytest

from conftest import Api, compose, esperar, existencia, fijar_existencia, producto, sano, sql


def _cobros_sin_pedido() -> list[str]:
    refs = {r[0] for r in sql('pedidos', 'select referencia from pedidos')}
    return [r[0] for r in sql('pagos', "select pedido from cobros where estado = 'autorizado'")
            if r[0] not in refs]


@pytest.fixture
def stock_limpio():
    fijar_existencia('CABL-007', 7)
    yield producto('CABL-007')


def test_proveedor_de_pago_caido_es_un_503_y_libera_el_stock(api: Api, caos_activo,
                                                             stock_limpio):
    caos_activo('pagos', fallo=1)
    r = api.pedir([(stock_limpio, 2)])
    assert r.status_code == 503, r.text
    assert existencia('CABL-007') == (7, 0)
    caos_activo('pagos')
    assert api.pedir([(stock_limpio, 2)]).status_code == 201


def test_cobro_rechazado_es_un_400_con_el_motivo(api: Api, caos_activo):
    fijar_existencia('TALA-002', 3)
    r = api.pedir([(producto('TALA-002'), 3), (producto('FOCO-008'), 50)])  # 34 170 DOP
    assert r.status_code == 201, r.text
    fijar_existencia('TALA-002', 50)
    r = api.pedir([(producto('TALA-002'), 11)])   # 53 790 DOP > límite de 50 000
    assert r.status_code == 400, r.text
    assert 'límite' in r.text
    assert existencia('TALA-002') == (50, 0)


def test_pagos_lento_agota_el_plazo_sin_dejar_dinero_cobrado(api: Api, caos_activo,
                                                             stock_limpio):
    """Pagos tarda 4 s; pedidos espera 3 s por intento y tiene 8 s en total."""
    antes = set(_cobros_sin_pedido())
    caos_activo('pagos', latencia_ms=4000)
    t0 = time.monotonic()
    r = api.pedir([(stock_limpio, 1)])
    duracion = time.monotonic() - t0
    caos_activo('pagos')
    # El reintento de pedidos llega mientras pagos sigue con el primero: 409
    # "clave en uso", que el cliente no espera ni reintenta (P-10).
    assert r.status_code in (409, 503, 504), r.text
    assert duracion < 11, duracion
    assert existencia('CABL-007') == (7, 0)
    # Pagos terminó el cobro después de que pedidos dejara de esperar: queda
    # autorizado sin pedido hasta que la conciliación del relevo lo devuelve.
    time.sleep(5)
    huerfanos = set(_cobros_sin_pedido()) - antes
    print('cobros huérfanos tras el plazo:', huerfanos)
    esperar(lambda: not (set(_cobros_sin_pedido()) - antes), 60, 2)


def test_pagos_parado_abre_el_circuito_y_se_recupera(api: Api, stock_limpio):
    compose('stop', 'pagos')
    try:
        tiempos = []
        for _ in range(6):
            t0 = time.monotonic()
            r = api.pedir([(stock_limpio, 1)])
            tiempos.append(round(time.monotonic() - t0, 2))
            assert r.status_code in (503, 504), r.text
        assert existencia('CABL-007') == (7, 0)
    finally:
        compose('start', 'pagos')
    esperar(lambda: sano('pagos'), 60)
    # El circuito de cada worker de pedidos se vuelve a probar a los 10 s.
    esperar(lambda: api.pedir([(stock_limpio, 1)]).status_code == 201, 40, 2)
    print('tiempos con pagos parado:', tiempos)


def test_redis_parado_rechaza_en_vez_de_aceptar_repeticiones(api: Api):
    """Sin el almacén compartido de nonces, una firma no se puede comprobar: 503, no 'pase'."""
    compose('stop', 'redis')
    try:
        r = api('GET', '/v1/productos')
        assert r.status_code == 503, r.text
    finally:
        compose('start', 'redis')
    esperar(lambda: sano('redis'), 60)
    esperar(lambda: api('GET', '/v1/productos').status_code == 200, 30)


def test_relevo_parado_no_pierde_eventos(api: Api):
    foco = producto('FOCO-008')
    # Tras otra prueba de fallos, los circuitos de pedidos pueden seguir abiertos.
    esperar(lambda: api.pedir([(foco, 1)]).status_code == 201, 40, 2)
    compose('stop', 'relevo')
    try:
        r = api.pedir([(foco, 1)])
        assert r.status_code == 201, r.text
        pendientes = sql('pedidos', 'select count(*) from eventos_salida where publicado is null')
        assert int(pendientes[0][0]) >= 1
    finally:
        compose('start', 'relevo')
    esperar(lambda: sql('pedidos', 'select count(*) from eventos_salida '
                                   'where publicado is null') == [['0']], 30)


def test_repetir_un_alta_compensada_vuelve_a_reservar(api: Api, caos_activo):
    """Falla el cobro, se libera la reserva, la app repite con la misma clave.

    Con claves de paso derivadas solo del pedido, la segunda reserva devolvía
    la respuesta guardada de la primera (ya liberada) y el pedido salía
    confirmado sin stock (P-12). Con una clave por intento, reserva de nuevo.
    """
    fijar_existencia('DEST-003', 25)
    dest = producto('DEST-003')
    clave = uuid.uuid4().hex
    caos_activo('pagos', fallo=1)
    assert api.pedir([(dest, 3)], clave=clave).status_code == 503
    assert existencia('DEST-003') == (25, 0)
    caos_activo('pagos')
    r = api.pedir([(dest, 3)], clave=clave)
    assert r.status_code == 201, r.text
    assert existencia('DEST-003') == (25, 3)
