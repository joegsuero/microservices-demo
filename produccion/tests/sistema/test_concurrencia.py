"""Carreras y repeticiones: varios workers, varias réplicas, la misma clave."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

from conftest import Api, existencia, fijar_existencia, producto, sql


def test_no_se_vende_mas_de_lo_que_hay(api: Api):
    """20 pedidos a la vez por una escalera de la que quedan 5: exactamente 5 salen."""
    fijar_existencia('ESCA-009', 5)
    esca = producto('ESCA-009')
    with ThreadPoolExecutor(20) as hilos:
        respuestas = list(hilos.map(lambda _: api.pedir([(esca, 1)]), range(20)))
    codigos = sorted(r.status_code for r in respuestas)
    assert codigos.count(201) == 5, codigos
    # Los que no caben: un 400 con el motivo por campo. Con mucha contención
    # sobre la misma fila, alguno agota los reintentos optimistas de la
    # acción y es un 409 (P-15); nunca un 500 ni una venta de más.
    assert set(codigos) <= {201, 400, 409}, [r.text for r in respuestas if r.status_code >= 500]
    assert existencia('ESCA-009') == (5, 5)


def test_la_misma_clave_a_la_vez_es_un_solo_pedido(api: Api):
    """La app reintenta mientras el primero aún corre: un pedido, un cobro, una reserva."""
    fijar_existencia('TIJE-005', 18)
    clave = uuid.uuid4().hex
    tije = producto('TIJE-005')
    with ThreadPoolExecutor(8) as hilos:
        respuestas = list(hilos.map(lambda _: api.pedir([(tije, 1)], clave=clave), range(8)))
    codigos = [r.status_code for r in respuestas]
    ids = {r.json()['id'] for r in respuestas if r.status_code == 201}
    assert len(ids) == 1, codigos
    # Los que llegan mientras el primero corre: 409, "reintenta luego".
    assert set(codigos) <= {201, 409}, [r.text for r in respuestas]
    ref = sql('pedidos', f'select referencia from pedidos where id = {ids.pop()}')[0][0]
    assert len(sql('pagos', f"select id from cobros where pedido = '{ref}'")) == 1
    assert existencia('TIJE-005') == (18, 1)


def test_la_misma_clave_luego_devuelve_el_mismo_pedido(api: Api):
    clave = uuid.uuid4().hex
    foco = producto('FOCO-008')
    primero = api.pedir([(foco, 1)], clave=clave)
    segundo = api.pedir([(foco, 1)], clave=clave)
    assert primero.status_code == segundo.status_code == 201
    assert primero.json()['id'] == segundo.json()['id']


def test_la_misma_clave_con_otro_cuerpo_se_rechaza(api: Api):
    clave = uuid.uuid4().hex
    foco = producto('FOCO-008')
    assert api.pedir([(foco, 1)], clave=clave).status_code == 201
    r = api.pedir([(foco, 2)], clave=clave)
    # pedidos contesta 422; install_error_handlers lo pasa como 400 y anida
    # {"detail": {"detail": [...]}} (P-16).
    assert r.status_code in (400, 422), r.text
    assert 'different request' in r.text


def test_dos_clientes_con_la_misma_clave_no_se_pisan(api: Api):
    """La clave de idempotencia del cliente final es suya: otro cliente puede usar la misma."""
    otro = Api()
    otro.cliente_nuevo()
    clave = 'clave-que-repiten-dos-apps'
    foco = producto('FOCO-008')
    a, b = api.pedir([(foco, 1)], clave=clave), otro.pedir([(foco, 1)], clave=clave)
    assert a.status_code == b.status_code == 201, (a.text, b.text)
    assert a.json()['id'] != b.json()['id']


def test_cancelar_dos_veces_a_la_vez_reembolsa_una(api: Api):
    fijar_existencia('SART-006', 9)
    r = api.pedir([(producto('SART-006'), 2)])
    pid = r.json()['id']
    with ThreadPoolExecutor(6) as hilos:
        respuestas = list(hilos.map(
            lambda _: api('POST', f'/v1/pedidos/{pid}/cancelar', json={'motivo': 'x'}), range(6)))
    assert {x.status_code for x in respuestas} <= {200, 409}, [x.text for x in respuestas]
    assert existencia('SART-006') == (9, 0)
    ref = sql('pedidos', f'select referencia from pedidos where id = {pid}')[0][0]
    assert sql('pagos', f"select estado from cobros where pedido = '{ref}'") == [['reembolsado']]
