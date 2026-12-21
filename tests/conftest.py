import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remote_framework import configure  # noqa: E402

from common import topology  # noqa: E402

# This process plays the "shop" when it calls a service directly.
configure(REMOTE_MODEL_SECURITY_PROFILE='dev',
          REMOTE_SERVICES=topology.remote_services(
              'shop', ['catalog', 'inventory', 'orders']))


@pytest.fixture(scope='session', params=['http', 'grpc'])
def mesh(request, tmp_path_factory):
    """The whole shop running; the services call each other over `param`."""
    from shop import Mesh
    data = tmp_path_factory.mktemp(f'mesh-{request.param}')
    with Mesh(request.param, data=str(data)) as m:
        m.transport = request.param
        yield m


@pytest.fixture
def shop():
    import requests

    class Shop:
        base = 'http://127.0.0.1:8000'

        def get(self, path, **kw):
            return requests.get(self.base + path, timeout=15, **kw)

        def post(self, path, json=None):
            return requests.post(self.base + path, json=json or {}, timeout=15)

    return Shop()
