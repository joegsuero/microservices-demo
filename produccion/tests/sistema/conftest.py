"""Pruebas de sistema: contra la pila de docker compose en marcha.

    cd produccion
    python scripts/secretos.py && docker compose up -d --build
    MERCADO_CAOS=1 docker compose up -d       # para las pruebas de fallos inyectados
    pytest tests/sistema -v

Todo entra por la pasarela (http://127.0.0.1:8080), como entraría un
cliente. Para mirar por dentro (filas, Redis, contenedores) se usa
`docker compose exec`, nunca los servicios por detrás de la pasarela.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import uuid

import pytest
import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASE = os.environ.get('MERCADO_PASARELA', 'http://127.0.0.1:8080')


def compose(*args: str, check: bool = True, timeout: float = 120) -> str:
    resultado = subprocess.run(['docker', 'compose', *args], cwd=RAIZ, capture_output=True,
                               text=True, timeout=timeout)
    if check and resultado.returncode != 0:
        raise RuntimeError(f'docker compose {" ".join(args)}: {resultado.stderr[-2000:]}')
    return resultado.stdout


def sql(base: str, consulta: str) -> list[list[str]]:
    salida = compose('exec', '-T', 'postgres', 'psql', '-U', 'admin', '-d', base, '-AtF', '\t',
                     '-c', consulta)
    return [linea.split('\t') for linea in salida.splitlines() if linea]


def redis(*args: str) -> str:
    return compose('exec', '-T', 'redis', 'sh', '-c',
                   'redis-cli -a "$(cat /run/secrets/redis-clave)" --no-auth-warning '
                   + ' '.join(f"'{a}'" for a in args)).strip()


def caos(servicio: str, **ajustes) -> None:
    if ajustes:
        redis('SET', f'mercado:caos:{servicio}', json.dumps(ajustes))
    else:
        redis('DEL', f'mercado:caos:{servicio}')


def esperar(condicion, segundos: float = 30, cada: float = 0.5):
    fin = time.monotonic() + segundos
    while True:
        valor = condicion()
        if valor:
            return valor
        if time.monotonic() > fin:
            raise AssertionError(f'no se cumplió en {segundos} s')
        time.sleep(cada)


def sano(servicio: str) -> bool:
    salida = compose('ps', '--format', '{{.Health}}', servicio, check=False).strip()
    return salida == 'healthy'


class Api:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.trust_env = False
        self.token: str | None = None

    def __call__(self, metodo: str, ruta: str, clave: str | None = None, **kw):
        cabeceras = kw.pop('headers', {})
        if self.token:
            cabeceras['Authorization'] = f'Bearer {self.token}'
        if clave:
            cabeceras['Idempotency-Key'] = clave
        return self.s.request(metodo, BASE + ruta, headers=cabeceras, timeout=30, **kw)

    def cliente_nuevo(self) -> int:
        email = f'p-{uuid.uuid4().hex[:10]}@ejemplo.com'
        r = self('POST', '/v1/registro', json={'email': email, 'nombre': 'Prueba Sistema',
                                                 'clave': 'clave-de-prueba-1'})
        assert r.status_code == 201, r.text
        r = self('POST', '/v1/sesiones', json={'email': email, 'clave': 'clave-de-prueba-1'})
        assert r.status_code == 200, r.text
        self.token = r.json()['token']
        return int(self('GET', '/v1/yo').json()['id'])

    def pedir(self, lineas, clave: str | None = None):
        return self('POST', '/v1/pedidos', clave=clave or uuid.uuid4().hex,
                    json={'lineas': [{'producto': p, 'cantidad': c} for p, c in lineas]})


def producto(sku: str) -> int:
    return int(sql('catalogo', f"select id from productos where sku = '{sku}'")[0][0])


def existencia(sku: str) -> tuple[int, int]:
    cantidad, reservada = sql('inventario',
                              f"select cantidad, reservada from existencias where sku = '{sku}'")[0]
    return int(cantidad), int(reservada)


def fijar_existencia(sku: str, cantidad: int) -> None:
    sql('inventario', f"update existencias set cantidad = {cantidad}, reservada = 0 "
                      f"where sku = '{sku}'")


@pytest.fixture(scope='session', autouse=True)
def pila():
    try:
        requests.get(BASE + '/salud/listo', timeout=5, proxies={'http': None})
    except requests.RequestException:
        pytest.skip('la pila no está en marcha: docker compose up -d')
    yield


@pytest.fixture
def api() -> Api:
    a = Api()
    a.cliente_nuevo()
    return a


@pytest.fixture
def caos_activo():
    entorno = compose('exec', '-T', 'pagos', 'printenv', 'MERCADO_CAOS', check=False).strip()
    if entorno != '1':
        pytest.skip('MERCADO_CAOS=1 docker compose up -d, para inyectar fallos')
    yield caos
    for servicio in ('pagos', 'inventario', 'catalogo', 'cuentas', 'pedidos'):
        caos(servicio)
