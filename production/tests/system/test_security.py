"""Security between services, tested from inside the internal network.

Each test runs a piece of Python in a service's container, with that
service's own secrets mounted: it is what someone who took over that
container could do.
"""

from __future__ import annotations

import json
import textwrap

from conftest import Api, compose, product


def _in(service: str, code: str) -> dict:
    output = compose('exec', '-T', service, 'python', '-c', textwrap.dedent(code))
    return json.loads(output.strip().splitlines()[-1])


SIGN = '''
import json, os, requests, time
from remote_framework.signing import RequestSigner
s = requests.Session(); s.trust_env = False
def signer(secret, key_id):
    return RequestSigner(open(secret).read().strip(), key_id=key_id)
'''


def test_a_signed_request_cannot_be_replayed():
    r = _in('gateway', SIGN + '''
f = signer('/run/secrets/signing-gateway-catalog', 'gateway')
req = requests.Request('GET', 'http://catalog:8000/api/v1/products/').prepare()
f(req)
a = s.send(req).status_code
b = s.send(req).status_code
print(json.dumps([a, b]))
''')
    assert r == [200, 401]


def test_no_signature_or_another_pairs_key_401():
    r = _in('gateway', SIGN + '''
unsigned = s.get('http://catalog:8000/api/v1/products/').status_code
# The gateway->accounts key isn't valid for catalog, even with the same key id.
f = signer('/run/secrets/signing-gateway-accounts', 'gateway')
req = requests.Request('GET', 'http://catalog:8000/api/v1/products/').prepare(); f(req)
other = s.send(req).status_code
print(json.dumps([unsigned, other]))
''')
    assert r == [401, 401]


def test_the_contract_decides_who_may_do_what():
    """notifications may read orders, not create them; the gateway can't charge."""
    r = _in('notifications', '''
import json
from marketplace.common.config import configure_service
configure_service('notifications')
# `from remote_framework import client` gives the module (P-17)
from remote_framework.client import client
from marketplace.contracts import Orders
o = client(Orders)
try:
    o.Order.create(reference='intruder-0001', customer=1, lines=[{'product': 1, 'quantity': 1}])
    print(json.dumps('created'))
except Exception as e:
    print(json.dumps(type(e).__name__))
''')
    assert r == 'RemotePermissionDenied'


def test_a_callers_x_user_id_is_not_trusted():
    """A service that sends `X-User-Id: 1` doesn't get to pose as customer 1."""
    r = _in('gateway', SIGN + '''
f = signer('/run/secrets/signing-gateway-orders', 'gateway')
req = requests.Request('GET', 'http://orders:8000/api/v1/orders/?customer=999999',
                       headers={'X-User-Id': '1'}).prepare(); f(req)
print(json.dumps(s.send(req).status_code))
''')
    # 200: it lets it through because it is signed by the gateway; the
    # request's user is "gateway", not 1 (TRUST_IDENTITY_HEADERS is off).
    # Orders doesn't know who the gateway is asking for: filtering by
    # customer is the gateway's job (P-14).
    assert r == 200


def test_the_end_user_does_not_reach_the_services(api: Api):
    """The email is sent with the order creation's context: correlation yes, end user no."""
    import time
    r = api.order([(product('BULB-008'), 1)])
    assert r.status_code == 201
    time.sleep(3)
    lines = compose('logs', 'notifications', '--since', '30s', '--no-log-prefix').splitlines()
    sent = [json.loads(x) for x in lines if '"email sent"' in x]
    assert sent
    last = sent[-1]
    assert last['correlation_id']
    # The end customer is the accounts id of whoever ordered; the context says "gateway".
    assert last['user_id'] == 'gateway'
