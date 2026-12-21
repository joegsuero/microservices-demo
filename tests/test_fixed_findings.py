"""The framework findings, checked as fixed, without starting anything.

This test used to pin the faulty behaviour of the branch the demo used, so
that it would fail once it was fixed. It was fixed: each test now pins the
fix, with the number of its finding in docs/findings/FINDINGS.md.
"""

import asyncio
from decimal import Decimal

import pytest
from remote_framework.exceptions import ConfigurationError, RemoteValidationError
from remote_framework.testing import fake

from common import seed
from contracts import Catalog, Inventory
from services.inventory_fastapi.domain import release, reserve

CATALOG_SEED = {'Category': seed.CATEGORIES, 'Product': seed.PRODUCTS}
INVENTORY_SEED = {'Stock': [{'sku': 'A', 'quantity': 5, 'reserved': 0,
                             'warehouse': 'central', 'updated': None}]}
ACTIONS = {'Stock': {'reserve': reserve, 'release': release}}


def test_h10_an_action_is_awaited_with_the_async_client():
    with fake(Inventory, seed=INVENTORY_SEED, actions=ACTIONS) as f:
        asynchronous = f.async_client()
        assert asyncio.run(asynchronous.Stock.areserve('A', quantity=1)).reserved == 1
        # And the sync call on an async backend says so, instead of blocking the loop.
        from remote_framework.exceptions import AsyncOnly
        with pytest.raises(AsyncOnly):
            asynchronous.Stock.reserve('A', quantity=1)


def test_h16_a_searchable_field_is_searched_from_the_generated_client():
    with fake(Catalog, seed=CATALOG_SEED) as f:
        found = f.client().Product.objects.search('hammer')
        assert [p.sku for p in found] == ['HAMM-01']


def test_h17_a_value_with_a_comma_is_asked_for_with_in():
    with fake(Catalog, seed=CATALOG_SEED) as f:
        assert list(f.client().Product.objects.filter(sku__in=['A,B'])) == []
        assert 'sku__in=A%2CB&sku__in=A%2CB' in f.calls[-1].query


def test_h01_configure_rejects_a_misspelled_setting():
    from remote_framework.config import RemoteSettings
    with pytest.raises(ConfigurationError, match='REMOTE_MODEL_SIGNING_KEY'):
        RemoteSettings(REMOTE_MODEL_SIGNNG_KEY='secret')     # an I is missing


def test_h02_the_url_chooses_the_transport():
    from remote_framework.backends.grpc_backend import GrpcBackend
    from remote_framework.client import backend_for
    from remote_framework.config import ServiceSettings
    config = ServiceSettings('catalog', {'url': 'grpc://10.0.0.7:9001', 'profile': 'dev'})
    assert isinstance(backend_for(Catalog, config=config), GrpcBackend)


def test_h20_a_reference_to_another_service_is_declared():
    from remote_framework import contract_of

    from contracts import Orders
    product = contract_of(Orders).message('Line').field('product')
    assert (product.ref, product.ref_service) == ('catalog.Product', 'catalog')


def test_h05_an_order_has_lines_and_the_client_says_which_one_fails():
    from datetime import datetime, timezone

    from contracts import Orders
    from contracts.orders import Line
    generated = {'items': lambda values: [], 'total': lambda values: Decimal(0),
                 'created': lambda values: datetime.now(timezone.utc)}
    with fake(Orders, generate={'Order': generated},
              actions={'Order': {'cancel': lambda record, reason='': None}}) as f:
        orders = f.client().Order
        with pytest.raises(RemoteValidationError) as error:
            orders.create(customer='alice', lines=[Line(product=1, quantity=2),
                                                 Line(product=2, quantity=0)])
        assert error.value.status_code is None and f.calls == []
        assert error.value.error_dict['lines'] == [
            'element 1: quantity: less than its minimum of 1 (ge)']


def test_h08_what_the_contract_rules_out_never_leaves():
    with fake(Inventory, seed=INVENTORY_SEED, actions=ACTIONS) as f:
        with pytest.raises(RemoteValidationError) as error:
            f.client().Stock.reserve('A', quantity=0)
        assert error.value.status_code is None and f.calls == []
        assert 'minimum of 1' in error.value.error_dict['quantity'][0]


def test_h24_reserved_starts_at_zero_without_anyone_repeating_it():
    with fake(Inventory, actions=ACTIONS) as f:
        new = f.client().Stock.create(sku='B', quantity=3)
        assert new.reserved == 0


def test_h11_a_reservation_repeated_with_its_key_reserves_once():
    with fake(Inventory, seed=INVENTORY_SEED, actions=ACTIONS) as f:
        stock = f.client().Stock
        for _ in range(3):
            stock.reserve('A', quantity=2, idempotency_key='order-1')
        assert stock.get('A').reserved == 2


def test_types_arrive_right_through_the_fake():
    with fake(Catalog, seed=CATALOG_SEED) as f:
        assert f.client().Product.get(1).price == Decimal('12.50')
    assert asyncio.iscoroutinefunction(f.async_client().Product.aget)


def test_h21_under_internal_the_signature_counts_as_identity():
    from remote_framework.backends.http import HttpBackend
    from remote_framework.config import RemoteSettings
    config = RemoteSettings(REMOTE_MODEL_SECURITY_PROFILE='internal',
                            REMOTE_MODEL_BASE_URL='http://10.0.0.7/api',
                            REMOTE_MODEL_SIGNING_KEY='k', REMOTE_MODEL_SIGNING_KEY_ID='shop')
    assert HttpBackend(config=config).signer is not None
