"""System tests: against the running docker compose stack.

    cd production
    python scripts/make_secrets.py && docker compose up -d --build
    MARKETPLACE_CHAOS=1 docker compose up -d     # for the fault injection tests
    pytest tests/system -v

Everything goes in through the gateway (http://127.0.0.1:8080), the way a
client would. To look inside (rows, Redis, containers) the tests use
`docker compose exec`, never the services behind the gateway.
"""

from __future__ import annotations

import json
import os
import subprocess
import textwrap
import time
import uuid

import pytest
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASE = os.environ.get('MARKETPLACE_GATEWAY', 'http://127.0.0.1:8080')
MAILPIT = 'http://127.0.0.1:8025/api/v1'


def compose(*args: str, check: bool = True, timeout: float = 120) -> str:
    result = subprocess.run(['docker', 'compose', *args], cwd=ROOT, capture_output=True,
                            text=True, timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(f'docker compose {" ".join(args)}: {result.stderr[-2000:]}')
    return result.stdout


def sql(database: str, query: str) -> list[list[str]]:
    output = compose('exec', '-T', 'postgres', 'psql', '-U', 'admin', '-d', database, '-AtF',
                     '\t', '-c', query)
    return [line.split('\t') for line in output.splitlines() if line]


def run_in(service: str, code: str, check: bool = True) -> object:
    """What `code` prints last, as JSON: a piece of Python in a service's container, with
    that service's own secrets mounted."""
    output = compose('exec', '-T', service, 'python', '-c', textwrap.dedent(code), check=check)
    return json.loads(output.strip().splitlines()[-1])


def redis(*args: str) -> str:
    return compose('exec', '-T', 'redis', 'sh', '-c',
                   'redis-cli -a "$(cat /run/secrets/redis-password)" --no-auth-warning '
                   + ' '.join(f"'{a}'" for a in args)).strip()


def chaos(service: str, **settings) -> None:
    if settings:
        redis('SET', f'marketplace:chaos:{service}', json.dumps(settings))
    else:
        redis('DEL', f'marketplace:chaos:{service}')


def wait_for(condition, seconds: float = 30, every: float = 0.5):
    end = time.monotonic() + seconds
    while True:
        value = condition()
        if value:
            return value
        if time.monotonic() > end:
            raise AssertionError(f'not met within {seconds} s')
        time.sleep(every)


def healthy(service: str) -> bool:
    output = compose('ps', '--format', '{{.Health}}', service, check=False).strip()
    return output == 'healthy'


def emails_to(email: str) -> list[str]:
    s = requests.Session()
    s.trust_env = False
    data = s.get(f'{MAILPIT}/search', params={'query': f'to:{email}'}, timeout=5).json()
    return [m['Subject'] for m in data['messages']]


class Api:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.trust_env = False
        self.token: str | None = None

    def __call__(self, method: str, path: str, key: str | None = None, **kw):
        headers = kw.pop('headers', {})
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        if key:
            headers['Idempotency-Key'] = key
        return self.s.request(method, BASE + path, headers=headers, timeout=30, **kw)

    def new_customer(self) -> int:
        email = f'p-{uuid.uuid4().hex[:10]}@example.com'
        r = self('POST', '/v1/signup', json={'email': email, 'name': 'System Test',
                                               'password': 'test-password-1'})
        assert r.status_code == 201, r.text
        r = self('POST', '/v1/sessions', json={'email': email, 'password': 'test-password-1'})
        assert r.status_code == 200, r.text
        self.token = r.json()['token']
        return int(self('GET', '/v1/me').json()['id'])

    def order(self, lines, key: str | None = None):
        return self('POST', '/v1/orders', key=key or uuid.uuid4().hex,
                    json={'lines': [{'product': p, 'quantity': q} for p, q in lines]})


def product(sku: str) -> int:
    return int(sql('catalog', f"select id from products where sku = '{sku}'")[0][0])


def stock(sku: str) -> tuple[int, int]:
    quantity, reserved = sql('inventory',
                             f"select quantity, reserved from stocks where sku = '{sku}'")[0]
    return int(quantity), int(reserved)


def set_stock(sku: str, quantity: int) -> None:
    sql('inventory', f"delete from reservations where sku = '{sku}'")
    sql('inventory', f"update stocks set quantity = {quantity}, reserved = 0 "
                     f"where sku = '{sku}'")


@pytest.fixture(scope='session', autouse=True)
def stack():
    try:
        requests.get(BASE + '/health/ready', timeout=5, proxies={'http': None})
    except requests.RequestException:
        pytest.skip('the stack is not running: docker compose up -d')
    yield


@pytest.fixture
def api() -> Api:
    a = Api()
    a.new_customer()
    return a


@pytest.fixture
def chaos_enabled():
    env = compose('exec', '-T', 'payments', 'printenv', 'MARKETPLACE_CHAOS', check=False).strip()
    if env != '1':
        pytest.skip('MARKETPLACE_CHAOS=1 docker compose up -d, to inject faults')
    yield chaos
    for service in ('payments', 'inventory', 'catalog', 'accounts', 'orders'):
        chaos(service)
