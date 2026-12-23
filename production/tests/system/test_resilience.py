"""Failures: a payment provider down, a slow service, a stopped one, Redis stopped.

What every test checks: the client gets a clear 5xx (never a silent 500),
and no stock is left reserved and no money charged without an order.
"""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import Api, compose, healthy, product, set_stock, sql, stock, wait_for


def _charges_without_order() -> list[str]:
    refs = {r[0] for r in sql('orders', 'select reference from orders')}
    return [r[0] for r in sql('payments',
                              "select \"order\" from charges where status = 'authorized'")
            if r[0] not in refs]


@pytest.fixture
def clean_stock():
    set_stock('CABL-007', 7)
    yield product('CABL-007')


def test_payment_provider_down_is_a_503_and_releases_the_stock(api: Api, chaos_enabled,
                                                              clean_stock):
    chaos_enabled('payments', failure=1)
    r = api.order([(clean_stock, 2)])
    assert r.status_code == 503, r.text
    assert stock('CABL-007') == (7, 0)
    chaos_enabled('payments')
    assert api.order([(clean_stock, 2)]).status_code == 201


def test_a_declined_charge_says_so_and_gives_the_stock_back(api: Api, chaos_enabled):
    set_stock('DRIL-002', 3)
    set_stock('BULB-008', 200)
    r = api.order([(product('DRIL-002'), 3), (product('BULB-008'), 50)])  # 34 170 DOP
    assert r.status_code == 201, r.text
    set_stock('DRIL-002', 50)
    r = api.order([(product('DRIL-002'), 11)])   # 53 790 DOP > limit of 50 000
    # What payments refused with, two services away.
    assert r.status_code == 402, r.text
    assert (r.json()['code'], r.json()['data']) == (
        'card_declined', {'reason': 'limit_exceeded'})
    assert stock('DRIL-002') == (50, 0)


def test_slow_payments_runs_out_the_deadline_without_leaving_money_charged(api: Api,
                                                                           chaos_enabled,
                                                                           clean_stock):
    """Payments takes 4 s; orders waits 3 s per attempt and has 8 s in total."""
    before = set(_charges_without_order())
    chaos_enabled('payments', latency_ms=4000)
    t0 = time.monotonic()
    r = api.order([(clean_stock, 1)])
    duration = time.monotonic() - t0
    chaos_enabled('payments')
    # The retry arrives while the first request is still running. Since
    # P-10 (remote-framework #14) it waits for it to finish and returns its
    # response, instead of a 409 "key in use" that left the charge without an
    # order: the user gets their order and the charge has an owner.
    assert r.status_code == 201, r.text
    assert duration < 11, duration
    assert stock('CABL-007') == (7, 1)
    assert not (set(_charges_without_order()) - before)


def test_an_order_whose_process_dies_halfway_gives_the_stock_back(api: Api, chaos_enabled,
                                                                   clean_stock):
    """Killed between the reservation and the order: the relay runs the undo it left."""
    chaos_enabled('payments', latency_ms=4000)
    with ThreadPoolExecutor(1) as background:
        response = background.submit(api.order, [(clean_stock, 2)])
        wait_for(lambda: stock('CABL-007') == (7, 2), 5, 0.2)
        compose('kill', 'orders')
        compose('start', 'orders')
        chaos_enabled('payments')
        # The gateway asks again within its deadline, or gives up: either way
        # no unit stays set aside for an order that does not exist.
        written = 1 if response.result().status_code == 201 else 0
    wait_for(lambda: healthy('orders'), 60)
    wait_for(lambda: stock('CABL-007') == (7, 2 * written), 60, 2)
    wait_for(lambda: not _charges_without_order(), 60, 2)
    # The gateway's circuits to orders are tried again after 10 s.
    wait_for(lambda: api.order([(clean_stock, 1)]).status_code == 201, 40, 2)


def test_payments_stopped_opens_the_circuit_and_recovers(api: Api, clean_stock):
    compose('stop', 'payments')
    try:
        times = []
        for _ in range(6):
            t0 = time.monotonic()
            r = api.order([(clean_stock, 1)])
            times.append(round(time.monotonic() - t0, 2))
            assert r.status_code in (503, 504), r.text
        assert stock('CABL-007') == (7, 0)
    finally:
        compose('start', 'payments')
    wait_for(lambda: healthy('payments'), 60)
    # Each orders worker's circuit is tried again after 10 s.
    wait_for(lambda: api.order([(clean_stock, 1)]).status_code == 201, 40, 2)
    print('times with payments stopped:', times)


def test_redis_stopped_refuses_instead_of_accepting_replays(api: Api):
    """Without the shared nonce store, a signature can't be checked: 503, not 'let it through'."""
    compose('stop', 'redis')
    try:
        r = api('GET', '/v1/products')
        assert r.status_code == 503, r.text
    finally:
        compose('start', 'redis')
    wait_for(lambda: healthy('redis'), 60)
    wait_for(lambda: api('GET', '/v1/products').status_code == 200, 30)


def test_relay_stopped_does_not_lose_events(api: Api):
    bulb = product('BULB-008')
    # After another fault test, the orders circuits may still be open.
    wait_for(lambda: api.order([(bulb, 1)]).status_code == 201, 40, 2)
    compose('stop', 'relay')
    try:
        r = api.order([(bulb, 1)])
        assert r.status_code == 201, r.text
        pending = sql('orders', 'select count(*) from outbox_events where published is null')
        assert int(pending[0][0]) >= 1
    finally:
        compose('start', 'relay')
    wait_for(lambda: sql('orders', 'select count(*) from outbox_events '
                                   'where published is null') == [['0']], 30)


def test_repeating_a_compensated_create_reserves_again(api: Api, chaos_enabled):
    """The charge fails, the reservation is released, the app repeats with the same key.

    With step keys derived only from the order, the second reservation returned
    the saved response of the first one (already released) and the order was
    confirmed with no stock (P-12). With one key per attempt, it reserves again.
    """
    set_stock('SCRW-003', 25)
    screwdrivers = product('SCRW-003')
    key = uuid.uuid4().hex
    chaos_enabled('payments', failure=1)
    assert api.order([(screwdrivers, 3)], key=key).status_code == 503
    assert stock('SCRW-003') == (25, 0)
    chaos_enabled('payments')
    r = api.order([(screwdrivers, 3)], key=key)
    assert r.status_code == 201, r.text
    assert stock('SCRW-003') == (25, 3)
