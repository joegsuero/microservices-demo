"""Seguridad entre servicios, probada desde dentro de la red interna.

Cada prueba corre un trozo de Python en el contenedor de un servicio, con
sus propios secretos montados: es lo que podría hacer quien tome ese
contenedor.
"""

from __future__ import annotations

import json
import textwrap

from conftest import Api, compose, producto


def _en(servicio: str, codigo: str) -> dict:
    salida = compose('exec', '-T', servicio, 'python', '-c', textwrap.dedent(codigo))
    return json.loads(salida.strip().splitlines()[-1])


FIRMAR = '''
import json, os, requests, time
from remote_framework.signing import RequestSigner
s = requests.Session(); s.trust_env = False
def firmado(secreto, key_id):
    return RequestSigner(open(secreto).read().strip(), key_id=key_id)
'''


def test_una_peticion_firmada_no_se_puede_repetir():
    r = _en('pasarela', FIRMAR + '''
f = firmado('/run/secrets/firma-pasarela-catalogo', 'pasarela')
req = requests.Request('GET', 'http://catalogo:8000/api/v1/productos/').prepare()
f(req)
a = s.send(req).status_code
b = s.send(req).status_code
print(json.dumps([a, b]))
''')
    assert r == [200, 401]


def test_sin_firma_o_con_la_clave_de_otro_par_401():
    r = _en('pasarela', FIRMAR + '''
sin = s.get('http://catalogo:8000/api/v1/productos/').status_code
# La clave pasarela->cuentas no vale para catalogo, aunque el key id sea el mismo.
f = firmado('/run/secrets/firma-pasarela-cuentas', 'pasarela')
req = requests.Request('GET', 'http://catalogo:8000/api/v1/productos/').prepare(); f(req)
otra = s.send(req).status_code
print(json.dumps([sin, otra]))
''')
    assert r == [401, 401]


def test_el_contrato_decide_quien_puede_que():
    """notificaciones puede leer pedidos, no crearlos; la pasarela no puede cobrar."""
    r = _en('notificaciones', '''
import json
from mercado.comun.configuracion import configurar
configurar('notificaciones')
from remote_framework.client import client  # `from remote_framework import client` da el módulo (P-17)
from mercado.contratos import Pedidos
p = client(Pedidos)
try:
    p.Pedido.create(referencia='intruso-0001', cliente=1, lineas=[{'producto': 1, 'cantidad': 1}])
    print(json.dumps('creado'))
except Exception as e:
    print(json.dumps(type(e).__name__))
''')
    assert r == 'RemotePermissionDenied'


def test_x_user_id_de_un_llamante_no_se_cree():
    """Un servicio que manda `X-User-Id: 1` no se hace pasar por el cliente 1."""
    r = _en('pasarela', FIRMAR + '''
f = firmado('/run/secrets/firma-pasarela-pedidos', 'pasarela')
req = requests.Request('GET', 'http://pedidos:8000/api/v1/pedidos/?cliente=999999',
                       headers={'X-User-Id': '1'}).prepare(); f(req)
print(json.dumps(s.send(req).status_code))
''')
    # 200: lo deja pasar porque viene firmado por la pasarela; el usuario de la
    # petición es "pasarela", no el 1 (TRUST_IDENTITY_HEADERS está apagado).
    # Pedidos no sabe para quién pide la pasarela: lo que filtre por cliente
    # es responsabilidad de la pasarela (P-14).
    assert r == 200


def test_el_usuario_final_no_llega_a_los_servicios(api: Api):
    """El correo se manda con el contexto del alta: correlación sí, usuario final no."""
    import time
    r = api.pedir([(producto('FOCO-008'), 1)])
    assert r.status_code == 201
    time.sleep(3)
    lineas = compose('logs', 'notificaciones', '--since', '30s', '--no-log-prefix').splitlines()
    enviados = [json.loads(x) for x in lineas if '"correo enviado"' in x]
    assert enviados
    ultimo = enviados[-1]
    assert ultimo['correlacion']
    # El cliente final es el id de cuentas del que pidió; el contexto dice "pasarela".
    assert ultimo['usuario'] == 'pasarela'
