"""El recorrido de un cliente, de principio a fin, por la pasarela."""

from __future__ import annotations

import uuid

import requests

from conftest import Api, esperar, existencia, fijar_existencia, producto, sql

MAILPIT = 'http://127.0.0.1:8025/api/v1'


def _correos_para(email: str) -> list[str]:
    s = requests.Session()
    s.trust_env = False
    datos = s.get(f'{MAILPIT}/search', params={'query': f'to:{email}'}, timeout=5).json()
    return [m['Subject'] for m in datos['messages']]


def test_registro_sesion_y_perfil():
    api = Api()
    email = f'ana-{uuid.uuid4().hex[:8]}@ejemplo.com'
    r = api('POST', '/v1/registro', json={'email': email, 'nombre': 'Ana Pérez',
                                           'clave': 'una-clave-larga'})
    assert r.status_code == 201
    assert api('POST', '/v1/sesiones', json={'email': email, 'clave': 'otra-clave-mala'}
               ).status_code == 401
    r = api('POST', '/v1/sesiones', json={'email': email, 'clave': 'una-clave-larga'})
    api.token = r.json()['token']
    assert api('GET', '/v1/yo').json()['email'] == email
    # El hash vive en una columna fuera del contrato: no sale por la red.
    assert 'clave_hash' not in api('GET', '/v1/yo').text


def test_registro_repetido_es_un_400_con_el_campo():
    api = Api()
    email = f'dup-{uuid.uuid4().hex[:8]}@ejemplo.com'
    datos = {'email': email, 'nombre': 'Dup', 'clave': 'una-clave-larga'}
    assert api('POST', '/v1/registro', json=datos).status_code == 201
    r = api('POST', '/v1/registro', json=datos)
    assert r.status_code == 400, r.text
    assert 'email' in r.text


def test_catalogo_con_existencias_y_busqueda():
    api = Api()
    r = api('GET', '/v1/productos', params={'categoria': 'jardin'})
    assert r.status_code == 200
    assert {p['categoria'] for p in r.json()} == {'jardin'}
    assert all('disponible' in p for p in r.json())
    r = api('GET', '/v1/productos', params={'q': 'martillo'})
    assert [p['sku'] for p in r.json()] == ['MART-001']


def test_pedido_completo_con_cobro_correo_y_cancelacion(api: Api):
    fijar_existencia('MANG-004', 12)
    mang, foco = producto('MANG-004'), producto('FOCO-008')
    r = api.pedir([(mang, 2), (foco, 1)])
    assert r.status_code == 201, r.text
    pedido = r.json()
    assert pedido['estado'] == 'confirmado'
    assert pedido['total'] == '3090.00'
    assert existencia('MANG-004') == (12, 2)
    # El cobro lleva la referencia del pedido, no su id: el hook de alta no
    # conoce el id que el store asignará (P-06).
    ref = sql('pedidos', f"select referencia from pedidos where id = {pedido['id']}")[0][0]
    assert sql('pagos', f"select estado from cobros where pedido = '{ref}'") == [['autorizado']]

    email = api('GET', '/v1/yo').json()['email']
    esperar(lambda: f'Pedido {pedido["id"]} confirmado' in _correos_para(email))

    r = api('POST', f'/v1/pedidos/{pedido["id"]}/cancelar', json={'motivo': 'cambio de idea'})
    assert r.status_code == 200, r.text
    assert r.json()['estado'] == 'cancelado'
    assert existencia('MANG-004') == (12, 0)
    assert sql('pagos', f"select estado from cobros where pedido = '{ref}'") == [['reembolsado']]
    esperar(lambda: f'Pedido {pedido["id"]} cancelado' in _correos_para(email))


def test_despachar_no_es_para_la_pasarela(api: Api):
    """`despachar` es de pedidos para el almacén; la pasarela no lo expone ni lo puede llamar."""
    r = api.pedir([(producto('FOCO-008'), 1)])
    assert api('POST', f'/v1/pedidos/{r.json()["id"]}/despachar').status_code in (404, 405)


def test_un_cliente_no_ve_los_pedidos_de_otro(api: Api):
    r = api.pedir([(producto('FOCO-008'), 1)])
    otro = Api()
    otro.cliente_nuevo()
    assert otro('GET', f'/v1/pedidos/{r.json()["id"]}').status_code == 404
    assert otro('GET', '/v1/pedidos').json() == []


def test_sin_token_401():
    api = Api()
    assert api.pedir([(1, 1)]).status_code == 401
    api.token = 'eyJ.no.vale'
    assert api('GET', '/v1/pedidos').status_code == 401
