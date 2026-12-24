"""The share each caller has of a service, and what the gateway does not ask twice."""

from __future__ import annotations

import json
import subprocess
import textwrap

from conftest import ROOT, Api, compose, emails_to, product, set_stock, sql, wait_for

#: notifications in a loop, with its own key: four seconds asking orders, from eight
#: threads. It may ask 20 times a second.
LOOP = '''
import json, time, requests
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from remote_framework.signing import RequestSigner

sign = RequestSigner(open('/run/secrets/signing-notifications-orders').read().strip(),
                     key_id='notifications')
URL = 'http://orders:8000/api/v1/orders/?customer=999999'
until = time.monotonic() + 4

def ask(_):
    s = requests.Session(); s.trust_env = False
    seen, waits = Counter(), []
    while time.monotonic() < until:
        request = requests.Request('GET', URL).prepare(); sign(request)
        answer = s.send(request, timeout=5)
        seen[str(answer.status_code)] += 1
        if answer.status_code == 429:
            waits.append(int(answer.headers['Retry-After']))
    return seen, waits

print('started', flush=True)
with ThreadPoolExecutor(8) as threads:
    results = list(threads.map(ask, range(8)))
print(json.dumps({'codes': dict(sum((seen for seen, _ in results), Counter())),
                  'least_wait': min((w for _, waits in results for w in waits), default=None)}))
'''


def test_a_caller_in_a_loop_does_not_take_the_service_from_the_others(api: Api):
    """The loop is refused over its share, orders keep going in, and the email of an
    order made meanwhile is late but not lost: the worker shares the loop's limit."""
    set_stock('BULB-008', 200)
    bulb, email = product('BULB-008'), api('GET', '/v1/me').json()['email']
    loop = subprocess.Popen(['docker', 'compose', 'exec', '-T', 'notifications', 'python', '-c',
                             LOOP], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        assert loop.stdout.readline().strip() == 'started'
        made = [api.order([(bulb, 1)]) for _ in range(5)]
        assert [r.status_code for r in made] == [201] * 5, [r.text for r in made]
        output, _ = loop.communicate(timeout=60)
    finally:
        loop.kill()
    seen = json.loads(output)
    # 20 at once and 20 a second for some 4 s, all of orders' workers together.
    assert set(seen['codes']) == {'200', '429'}, seen
    assert 20 <= seen['codes']['200'] <= 140, seen
    assert seen['least_wait'] >= 1, seen
    expected = {f'Order {r.json()["id"]} confirmed' for r in made}
    wait_for(lambda: expected <= set(emails_to(email)), 40)


def test_the_gateway_does_not_ask_the_catalog_twice():
    """Counted inside the gateway: the second read of a product goes nowhere, and
    another user's asks again."""
    output = compose('exec', '-T', 'gateway', 'python', '-c', textwrap.dedent('''
        import json
        import requests
        from marketplace.common.config import configure_service
        configure_service('gateway')
        from remote_framework import client, request_context
        from marketplace.contracts import Catalog

        sent, send = [], requests.Session.send
        def counted(self, request, **kw):
            sent.append(request.url)
            return send(self, request, **kw)
        requests.Session.send = counted

        catalog, counts = client(Catalog), []
        def read(user):
            with request_context(user_id=user):
                list(catalog.Product.objects.filter(active=True)[:5])
            counts.append(len(sent))
        read('1'); read('1'); read('2')
        print(json.dumps(counts))
    '''))
    assert json.loads(output.strip().splitlines()[-1]) == [1, 1, 2]


def test_an_order_is_charged_at_the_price_of_now(api: Api):
    """A page may show a price 30 s old, and the one charged is never that."""
    set_stock('BULB-008', 200)
    bulb = product('BULB-008')
    before = sql('catalog', f'select price from products where id = {bulb}')[0][0]
    # Every worker of orders has read the old price.
    assert {api.order([(bulb, 1)]).json()['total'] for _ in range(8)} == {before}
    sql('catalog', f'update products set price = price + 1 where id = {bulb}')
    try:
        now = sql('catalog', f'select price from products where id = {bulb}')[0][0]
        assert now != before
        assert {api.order([(bulb, 1)]).json()['total'] for _ in range(8)} == {now}
        # And the page gets there when the answer it kept is no longer good.
        wait_for(lambda: api('GET', f'/v1/products/{bulb}').json()['price'] == now, 45, 1)
    finally:
        sql('catalog', f'update products set price = {before} where id = {bulb}')
