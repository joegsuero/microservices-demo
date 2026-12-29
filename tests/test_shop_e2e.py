"""The whole shop, end to end: four processes, three frameworks, two transports.

Each test runs twice: with the services calling each other over HTTP and over
gRPC (`mesh` fixture). What is bought through the shop (FastAPI) goes through
orders (Flask), which queries the catalog (Django) and reserves in the
inventory (FastAPI + SQLAlchemy).
"""

import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import grpc
import pytest
import requests
from remote_framework.client import backend_for, client
from remote_framework.config import ServiceSettings, service_settings
from remote_framework.exceptions import (
    InvalidFilter,
    RemoteAuthenticationError,
    RemoteValidationError,
)

from common import topology
from common.connection import connect
from contracts import Catalog, Inventory, Orders


def _direct(contract, transport, config=None):
    """A client from this process to a service, over the requested transport."""
    os.environ['SHOP_TRANSPORT'] = transport
    try:
        if config is None:
            return connect(contract)
        return client(contract, backend=backend_for(contract, config=config))
    finally:
        os.environ.pop('SHOP_TRANSPORT', None)


def _sku(shop, product):
    return shop.get(f'/products/{product}').json()['sku']


def _available(shop, product):
    return shop.get(f'/products/{product}').json()['available']


def _price(shop, product):
    return shop.get(f'/products/{product}').json()['price']


def test_the_shop_sees_the_three_services_over_the_chosen_transport(mesh, shop):
    health = shop.get('/health').json()
    assert health['dependencies'] == {'catalog': 'ok', 'inventory': 'ok', 'orders': 'ok'}
    assert set(health['transport'].values()) == {mesh.transport}


def test_the_storefront_joins_catalog_and_inventory_following_the_pages(mesh, shop):
    storefront = shop.get('/storefront').json()
    # 64 active: more than one catalog page (20) and one inventory page (50).
    assert len(storefront) == 64
    by_sku = {p['sku']: p for p in storefront}
    assert 'SHRS-07' not in by_sku                         # discontinued
    assert by_sku['HOSE-06']['category'] == 'garden'
    assert all(p['available'] > 0 for p in storefront)
    filtered = shop.get('/storefront', params={'search': 'series 1', 'max_price': '0.15'})
    assert [p['sku'] for p in filtered.json()] == [f'SCRW-{n}' for n in
                                                   ('10', '11', '12', '13', '14', '15')]


def test_buying_reserves_and_cancelling_releases_only_once(mesh, shop):
    before = _available(shop, 2), _available(shop, 3)
    purchase = shop.post('/buy', {'customer': f'alice-{mesh.transport}', 'lines': [
        {'product': 2, 'quantity': 3}, {'product': 3, 'quantity': 1}]})
    assert purchase.status_code == 201, purchase.text
    order = purchase.json()
    assert order['status'] == 'confirmed'
    assert [(i['sku'], i['quantity'], i['subtotal']) for i in order['lines']] == [
        ('SCRD-02', 3, '14.97'), ('DRIL-03', 1, _price(shop, 3))]
    assert order['total'] == str(sum(Decimal(i['subtotal']) for i in order['lines']))
    assert (_available(shop, 2), _available(shop, 3)) == (before[0] - 3, before[1] - 1)
    assert [o['id'] for o in shop.get('/orders', params={
        'customer': f'alice-{mesh.transport}'}).json()] == [order['id']]

    for _ in range(2):          # the second cancellation doesn't release again
        cancelled = shop.post(f'/orders/{order["id"]}/cancel', {'reason': 'test'})
        assert cancelled.status_code == 200 and cancelled.json()['status'] == 'cancelled'
        assert (_available(shop, 2), _available(shop, 3)) == before


def test_if_one_line_cannot_be_reserved_none_is(mesh, shop):
    # The second line asks for more than there is, and both go in one request.
    before = _available(shop, 2)
    response = shop.post('/buy', {'customer': 'carol', 'lines': [
        {'product': 2, 'quantity': 1}, {'product': 5, 'quantity': 1000}]})
    # What the inventory refused with, as its contract declares it, through orders.
    assert response.status_code == 409
    assert response.json() == {
        'detail': f'only {_available(shop, 5)} available of {_sku(shop, 5)}',
        'code': 'out_of_stock',
        'data': {'sku': _sku(shop, 5), 'available': _available(shop, 5)}}
    assert _available(shop, 2) == before


@pytest.mark.parametrize('lines, field, text', [
    ([{'product': 999}], 'lines', 'line 1: product 999 does not exist'),
    ([{'product': 1}, {'product': 7}], 'lines', 'line 2: '),
    ([{'product': 5}, {'product': 5}], 'lines', 'product 5 is in more than one line'),
    # The contract rules it out, in the shop's client: it never leaves, and
    # it says which line (H-08, H-05).
    ([{'product': 1}, {'product': 5, 'quantity': 0}], 'lines',
     'element 1: quantity: less than its minimum of 1'),
    ([], 'lines', 'fewer than'),
])
def test_what_is_wrong_in_a_purchase_arrives_field_by_field_from_the_service_that_detects_them(
        mesh, shop, lines, field, text):
    response = shop.post('/buy', {'customer': 'bob', 'lines': lines})
    assert response.status_code == 400, response.text
    assert text in ' '.join(response.json()['detail'][field])


def test_simultaneous_purchases_do_not_sell_more_than_there_is(mesh, shop):
    product = 4                                     # SCRW-04: 10 units
    before = _available(shop, product)
    with ThreadPoolExecutor(25) as threads:
        statuses = list(threads.map(lambda i: shop.post('/buy', {
            'customer': f'crowd-{i}', 'lines': [{'product': product}]}).status_code,
            range(25)))
    confirmed = statuses.count(201)
    # 409: sold out, or lost the race more times than the inventory retries. Either
    # way the order was not created.
    assert set(statuses) <= {201, 409}
    assert 1 <= confirmed <= before
    assert _available(shop, product) == before - confirmed


def test_the_django_report_calls_the_inventory_over_the_chosen_transport(mesh):
    report = requests.get('http://127.0.0.1:8001/reports/low-stock/',
                          params={'threshold': 3}, timeout=10).json()
    assert report['transport'] == mesh.transport
    assert 'DRIL-03' in [p['sku'] for p in report['products']]
    # The RemoteModel declared from the contract answers the same, and over
    # the same transport (H-04).
    orm = requests.get('http://127.0.0.1:8001/reports/low-stock-orm/',
                       params={'threshold': 3}, timeout=10).json()
    assert orm['products'] == report['products']
    assert orm['backend'] == {'http': 'HttpBackend', 'grpc': 'GrpcBackend'}[mesh.transport]


@pytest.mark.parametrize('transport', ['http', 'grpc'])
def test_each_service_rejects_whoever_does_not_sign_or_is_not_an_allowed_caller(
        mesh, transport):
    # Without a signature.
    assert requests.get('http://127.0.0.1:8002/api/v1/stocks/',
                        timeout=5).status_code == 401
    channel = grpc.insecure_channel(f'127.0.0.1:{topology.port("inventory", "grpc")}')
    with pytest.raises(grpc.RpcError) as error:
        channel.unary_unary('/inventory.v1.Inventory/GetStock')(b'', timeout=5)
    assert error.value.code() == grpc.StatusCode.UNAUTHENTICATED
    # Signing with a valid key, but for a pair that doesn't exist: the catalog
    # is not among the callers of orders.
    os.environ['SHOP_TRANSPORT'] = transport
    url = topology.url('orders')
    os.environ.pop('SHOP_TRANSPORT')
    intruder = ServiceSettings('orders', {
        'url': url, 'profile': 'dev',
        'signing_key': topology.key('catalog', 'orders'), 'signing_key_id': 'catalog'})
    with pytest.raises(RemoteAuthenticationError):
        _direct(Orders, transport, config=intruder).Order.objects.count()


def test_http_and_grpc_return_the_same_records_from_each_service(mesh):
    queries = [
        (Catalog, lambda c: c.Product.objects.filter(category__in=[1, 3])
         .order_by('-price')),
        (Catalog, lambda c: c.Category.objects.all()),
        (Inventory, lambda c: c.Stock.objects.filter(quantity__lt=50)
         .exclude(warehouse='north')),
        (Orders, lambda c: c.Order.objects.filter(status='confirmed').order_by('-total')[:7]),
    ]
    for contract, query in queries:
        over_http = [r.as_dict() for r in query(_direct(contract, 'http'))]
        over_grpc = [r.as_dict() for r in query(_direct(contract, 'grpc'))]
        assert over_http == over_grpc and over_http


def test_what_the_catalog_cannot_store_is_refused_and_its_list_still_opens(mesh):
    # The contract sets no ceiling to a price; the column holds 10 digits, 2 of them
    # decimals. SQLite stores a longer one, and then no page with it can be read.
    catalog = _direct(Catalog, mesh.transport)
    before = [p.id for p in catalog.Product.objects.all()]
    good = {'sku': 'LAMP-99', 'name': 'Desk lamp', 'price': Decimal('9.50'), 'category': 1}
    for wrong in ({'price': Decimal('1000000000000')}, {'price': Decimal('9.505')},
                  {'category': 999}):
        with pytest.raises(RemoteValidationError) as error:
            catalog.Product.create(**{**good, **wrong})
        assert set(error.value.error_dict) == set(wrong)
    assert [p.id for p in catalog.Product.objects.all()] == before


def test_a_filter_the_contract_does_not_declare_never_reaches_the_network(mesh):
    for transport in ('http', 'grpc'):
        inventory = _direct(Inventory, transport)
        with pytest.raises(InvalidFilter, match='reserved'):
            inventory.Stock.objects.filter(reserved__gt=0).count()


def test_if_the_inventory_goes_down_the_shop_answers_503_and_recovers_on_its_own(mesh, shop):
    mesh.stop('inventory')
    try:
        response = shop.post('/buy', {'customer': 'outage',
                                      'lines': [{'product': 1}]})
        assert response.status_code == 503, response.text
        assert shop.get('/products/1').status_code == 503
        # The catalog keeps going: what doesn't depend on the inventory works.
        assert requests.get('http://127.0.0.1:8001/health', timeout=5).status_code == 200
    finally:
        mesh.start('inventory')
    # The circuit is tried again after 3 s (see common/topology.py).
    import time
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        response = shop.post('/buy', {'customer': 'outage', 'lines': [{'product': 1}]})
        if response.status_code == 201:
            break
        time.sleep(0.5)
    assert response.status_code == 201, response.text


def test_each_target_has_its_own_configuration(mesh):
    # The key this process signs the catalog with is not the inventory's:
    # compromising one doesn't let you sign for the other.
    assert (service_settings('catalog').get_value('REMOTE_MODEL_SIGNING_KEY')
            != service_settings('inventory').get_value('REMOTE_MODEL_SIGNING_KEY'))
