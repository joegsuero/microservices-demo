import os
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from comun import topologia  # noqa: E402
from comun.ajustes import configurar  # noqa: E402

# Este proceso hace de "tienda" cuando llama directo a un servicio.
configurar(REMOTE_MODEL_SECURITY_PROFILE='dev',
           REMOTE_SERVICES=topologia.servicios_remotos(
               'tienda', ['catalogo', 'inventario', 'pedidos']))


@pytest.fixture(scope='session', params=['http', 'grpc'])
def malla(request, tmp_path_factory):
    """La tienda entera arrancada; los servicios se llaman entre sí por `param`."""
    from tienda import Malla
    datos = tmp_path_factory.mktemp(f'malla-{request.param}')
    with Malla(request.param, datos=str(datos)) as m:
        m.transporte = request.param
        yield m


@pytest.fixture
def tienda():
    import requests

    class Tienda:
        base = 'http://127.0.0.1:8000'

        def get(self, ruta, **kw):
            return requests.get(self.base + ruta, timeout=15, **kw)

        def post(self, ruta, json=None):
            return requests.post(self.base + ruta, json=json or {}, timeout=15)

    return Tienda()
