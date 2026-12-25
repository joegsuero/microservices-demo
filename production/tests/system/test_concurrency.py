"""Races and repeats: several workers, several replicas, the same key."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

from conftest import Api, product, set_stock, sql, stock


def test_never_sells_more_than_there_is(api: Api):
    """20 orders at once for a ladder with 5 left: exactly 5 go through."""
    set_stock('LADD-009', 5)
    ladder = product('LADD-009')
    with ThreadPoolExecutor(20) as threads:
        responses = list(threads.map(lambda _: api.order([(ladder, 1)]), range(20)))
    codes = sorted(r.status_code for r in responses)
    assert codes.count(201) == 5, codes
    # The ones that don't fit: a 409 that says why. With heavy contention on
    # the same row, some may exhaust the action's optimistic retries and get a
    # 409 without a code (P-15); never a 500 or an oversell.
    assert set(codes) <= {201, 409}, [r.text for r in responses if r.status_code >= 500]
    sold_out = [r.json() for r in responses if r.json().get('code') == 'out_of_stock']
    assert sold_out
    assert all(error['data'] == {'sku': 'LADD-009', 'available': 0} for error in sold_out)
    assert stock('LADD-009') == (5, 5)


def test_orders_with_the_same_products_the_other_way_round_do_not_block_each_other(api: Api):
    """Each order holds its rows until its last line: taken in the order they were
    asked for, two like these would wait for each other and Postgres fail one."""
    set_stock('HOSE-004', 100)
    set_stock('LADD-009', 100)
    lines = [(product('HOSE-004'), 1), (product('LADD-009'), 1)]
    with ThreadPoolExecutor(16) as threads:
        responses = list(threads.map(
            lambda n: api.order(lines if n % 2 else lines[::-1]), range(32)))
    codes = [r.status_code for r in responses]
    # A 409: the rows kept changing until its attempts ran out (P-15).
    assert set(codes) <= {201, 409}, [r.text for r in responses if r.status_code >= 500]
    made = codes.count(201)
    assert made >= 8, codes
    assert (stock('HOSE-004'), stock('LADD-009')) == ((100, made), (100, made))


def test_the_same_key_at_once_is_a_single_order(api: Api):
    """The app retries while the first is still running: one order, one charge, one reservation."""
    set_stock('PRUN-005', 18)
    key = uuid.uuid4().hex
    shears = product('PRUN-005')
    with ThreadPoolExecutor(8) as threads:
        responses = list(threads.map(lambda _: api.order([(shears, 1)], key=key), range(8)))
    codes = [r.status_code for r in responses]
    ids = {r.json()['id'] for r in responses if r.status_code == 201}
    assert len(ids) == 1, codes
    # The ones that arrive while the first is running: 409, "retry later".
    assert set(codes) <= {201, 409}, [r.text for r in responses]
    ref = sql('orders', f'select reference from orders where id = {ids.pop()}')[0][0]
    assert len(sql('payments', f"select id from charges where \"order\" = '{ref}'")) == 1
    assert stock('PRUN-005') == (18, 1)


def test_the_same_key_later_returns_the_same_order(api: Api):
    key = uuid.uuid4().hex
    bulb = product('BULB-008')
    first = api.order([(bulb, 1)], key=key)
    second = api.order([(bulb, 1)], key=key)
    assert first.status_code == second.status_code == 201
    assert first.json()['id'] == second.json()['id']


def test_the_same_key_with_another_body_is_rejected(api: Api):
    key = uuid.uuid4().hex
    bulb = product('BULB-008')
    assert api.order([(bulb, 1)], key=key).status_code == 201
    r = api.order([(bulb, 2)], key=key)
    assert r.status_code == 422, r.text
    assert 'different request' in r.text


def test_two_customers_with_the_same_key_do_not_collide(api: Api):
    """The end client's idempotency key is theirs: another customer may use the same one."""
    other = Api()
    other.new_customer()
    key = 'key-two-apps-repeat'
    bulb = product('BULB-008')
    a, b = api.order([(bulb, 1)], key=key), other.order([(bulb, 1)], key=key)
    assert a.status_code == b.status_code == 201, (a.text, b.text)
    assert a.json()['id'] != b.json()['id']


def test_cancelling_twice_at_once_refunds_once(api: Api):
    set_stock('SKIL-006', 9)
    r = api.order([(product('SKIL-006'), 2)])
    oid = r.json()['id']
    with ThreadPoolExecutor(6) as threads:
        responses = list(threads.map(
            lambda _: api('POST', f'/v1/orders/{oid}/cancel', json={'reason': 'x'}), range(6)))
    assert {x.status_code for x in responses} <= {200, 409}, [x.text for x in responses]
    assert stock('SKIL-006') == (9, 0)
    ref = sql('orders', f'select reference from orders where id = {oid}')[0][0]
    assert sql('payments', f"select status from charges where \"order\" = '{ref}'"
               ) == [['refunded']]
