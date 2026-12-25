"""What an order of the marketplace asks of the inventory, without starting anything.

The system tests of `production/` see it from outside, with the seven services
running. Here, on fakes of the four services orders calls: the lines of an order
go in one request, and one that can't be reserved leaves nothing behind.
"""

import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from remote_framework import with_the_write
from remote_framework.exceptions import RemoteAPIError
from remote_framework.testing import fake

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'production'))

from marketplace.contracts import (  # noqa: E402
    Accounts,
    Catalog,
    Inventory,
    Orders,
    Payments,
)
from marketplace.contracts.inventory import OutOfStock  # noqa: E402
from marketplace.contracts.payments import CardDeclined  # noqa: E402
from marketplace.inventory import domain as inventory  # noqa: E402
from marketplace.orders import domain as orders  # noqa: E402

NOW = datetime(2026, 12, 25, tzinfo=timezone.utc)
SKUS = ['HOSE-004', 'BULB-008', 'LADD-009']


@pytest.fixture
def shop(monkeypatch):
    """Orders, and what it calls. What each order holds is a dict, and not a table."""
    held = {}

    def hold(order, sku, quantity):
        with_the_write(lambda record, connection: held.update({(order, sku): quantity}))
    monkeypatch.setattr(inventory, '_held', lambda order, sku: held.get((order, sku), 0))
    monkeypatch.setattr(inventory, '_hold', hold)

    limit = SimpleNamespace(charge=100_000)

    def charging(values):
        if values['amount'] > limit.charge:
            raise CardDeclined('declined', reason='limit_exceeded')
        return values

    now = {'created': lambda: NOW}
    services = {
        'accounts': fake(Accounts, caller='orders', seed={'Customer': [
            {'id': 1, 'email': 'ana@example.com', 'name': 'Ana', 'addresses': [],
             'accepts_emails': True, 'created': NOW, 'password': 'not-a-real-one'}]},
            generate={'Customer': now},
            actions={'Customer': {'authenticate': lambda record, password: None}}),
        'catalog': fake(Catalog, caller='orders', seed={'Product': [
            {'id': n, 'sku': sku, 'name': sku, 'description': '', 'category': 'garden',
             'price': '100', 'currency': 'DOP', 'active': True, 'updated': NOW}
            for n, sku in enumerate(SKUS, 1)]}, generate={'Product': {'updated': lambda: NOW}}),
        'inventory': fake(Inventory, caller='orders', actions=inventory.ACTIONS, seed={'Stock': [
            {'sku': sku, 'quantity': 10, 'reserved': 0, 'updated': NOW} for sku in SKUS]},
            generate={'Stock': {'updated': lambda: NOW}}),
        'payments': fake(Payments, caller='orders', generate={'Charge': now},
                         hooks={'Charge': {'create': charging}},
                         actions={'Charge': {'refund': lambda charge: {'status': 'refunded'}}}),
    }
    for name, service in services.items():
        monkeypatch.setattr(orders, name, service.client)

    with fake(Orders, caller='gateway', hooks=orders.HOOKS, actions=orders.ACTIONS) as served:
        orders.outbox.in_memory.clear()
        monkeypatch.setattr(orders, '_charge_of', lambda ref: next(
            (o['charge'] for o in served.Order.store.records() if o['reference'] == ref), None))
        stock = services['inventory']
        yield SimpleNamespace(
            order=served.client().Order, limit=limit,
            buy=lambda **quantities: served.client().Order.create(
                reference='ref-00000001', customer=1,
                lines=[{'product': SKUS.index(sku.replace('_', '-')) + 1, 'quantity': n}
                       for sku, n in quantities.items()]),
            events=lambda: [(e.type, e.data) for e in orders.outbox.in_memory],
            asked=lambda: [call.path.rsplit('/v1/stocks/', 1)[1] for call in stock.calls],
            reserved=lambda: [s['reserved'] for s in stock.Stock.store.records()],
            left=lambda: [s['quantity'] for s in stock.Stock.store.records()])


def test_the_lines_of_an_order_are_reserved_in_one_request(shop):
    order = shop.buy(HOSE_004=2, BULB_008=1, LADD_009=3)
    assert shop.asked() == ['_batch_reserve/']
    assert shop.reserved() == [2, 1, 3]

    shop.order.cancel(order.id)
    assert shop.asked() == ['_batch_reserve/', '_batch_release/']
    assert shop.reserved() == [0, 0, 0]


def test_each_event_is_written_with_its_order(shop):
    order = shop.buy(HOSE_004=1)
    shop.order.cancel(order.id)
    data = {'order': order.id, 'reference': 'ref-00000001'}
    assert shop.events() == [('order_confirmed', data), ('order_cancelled', data)]

    shop.limit.charge = 0
    with pytest.raises(CardDeclined):
        shop.buy(HOSE_004=1)
    assert len(shop.events()) == 2


def test_one_line_without_stock_reserves_none_and_says_which_product(shop):
    with pytest.raises(OutOfStock, match='^only 10 of BULB-008 left$') as refused:
        shop.buy(HOSE_004=2, BULB_008=11)
    assert (refused.value.sku, refused.value.available) == ('BULB-008', 10)
    assert shop.reserved() == [0, 0, 0]


def test_a_charge_that_is_refused_gives_every_line_back(shop):
    shop.limit.charge = 100
    with pytest.raises(CardDeclined):
        shop.buy(HOSE_004=2, BULB_008=1)
    assert shop.asked() == ['_batch_reserve/', '_batch_release/']
    assert shop.reserved() == [0, 0, 0]


def test_what_ships_leaves_the_warehouse_in_one_request(shop):
    order = shop.buy(HOSE_004=2, BULB_008=1)
    shop.order.ship(order.id)
    assert shop.asked() == ['_batch_reserve/', '_batch_confirm/']
    assert (shop.reserved(), shop.left()) == ([0, 0, 0], [8, 9, 10])
    with pytest.raises(RemoteAPIError):
        shop.order.cancel(order.id)
