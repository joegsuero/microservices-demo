"""The hand-written version and the framework one say the same against the same servers."""

from decimal import Decimal

import pytest

from common import topology
from common.connection import connect
from contracts import Catalog, Inventory
from contracts.inventory import OutOfStock
from manual import manual_client as by_hand
from manual import with_framework as fw


@pytest.fixture
def services(mesh):
    if mesh.transport != 'http':
        pytest.skip('the hand-written version only speaks HTTP; one mesh is enough')
    manual = {n: by_hand.Service(topology.http_url(n), topology.key('shop', n), 'shop')
              for n in ('catalog', 'inventory')}
    framework = {'catalog': connect(Catalog), 'inventory': connect(Inventory)}
    return manual, framework


def test_both_versions_read_the_same(services):
    manual, framework = services
    assert by_hand.product(manual['catalog'], 3) == fw.product(
        framework['catalog'], 3).as_dict()
    for filters in ({}, {'name_contains': 'series'}, {'max_price': Decimal('3')}):
        assert by_hand.active_products(manual['catalog'], **filters) == [
            p.as_dict() for p in fw.active_products(framework['catalog'], **filters)]
    skus = [f'SCRW-{n}' for n in range(10, 66)]
    assert by_hand.stock(manual['inventory'], skus) == [
        s.as_dict() for s in fw.stock(framework['inventory'], skus)]


def test_both_versions_reserve_and_fail_the_same(services):
    manual, framework = services
    before = fw.stock(framework['inventory'], ['SCRW-30'])[0].reserved
    by_hand.reserve(manual['inventory'], 'SCRW-30', 2)
    fw.reserve(framework['inventory'], 'SCRW-30', 3)
    assert fw.stock(framework['inventory'], ['SCRW-30'])[0].reserved == before + 5
    by_hand.release(manual['inventory'], 'SCRW-30', 5)
    # By hand it is a status and a dict to look into; with the contract, a class.
    with pytest.raises(by_hand.RemoteError) as error:
        by_hand.reserve(manual['inventory'], 'SCRW-30', 10_000)
    with pytest.raises(OutOfStock) as refused:
        fw.reserve(framework['inventory'], 'SCRW-30', 10_000)
    assert error.value.data['code'] == 'out_of_stock'
    assert error.value.data['data']['available'] == refused.value.available
