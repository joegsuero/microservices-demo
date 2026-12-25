"""A customer's journey, start to finish, through the gateway."""

from __future__ import annotations

import uuid

from conftest import Api, emails_to, product, set_stock, sql, stock, wait_for


def test_signup_session_and_profile():
    api = Api()
    email = f'ana-{uuid.uuid4().hex[:8]}@example.com'
    r = api('POST', '/v1/signup', json={'email': email, 'name': 'Ana Pérez',
                                         'password': 'a-long-password'})
    assert r.status_code == 201
    assert api('POST', '/v1/sessions', json={'email': email, 'password': 'another-bad-one'}
               ).status_code == 401
    r = api('POST', '/v1/sessions', json={'email': email, 'password': 'a-long-password'})
    api.token = r.json()['token']
    assert api('GET', '/v1/me').json()['email'] == email
    # Write-only in the contract: accounts doesn't send it even to the gateway.
    assert 'password' not in api('GET', '/v1/me').text


def test_repeated_signup_is_a_400_naming_the_field():
    api = Api()
    email = f'dup-{uuid.uuid4().hex[:8]}@example.com'
    data = {'email': email, 'name': 'Dup', 'password': 'a-long-password'}
    assert api('POST', '/v1/signup', json=data).status_code == 201
    r = api('POST', '/v1/signup', json=data)
    assert r.status_code == 400, r.text
    assert 'email' in r.text


def test_a_password_that_is_refused_leaves_no_customer_behind():
    """The password goes in the create itself: there is no half-made account."""
    api = Api()
    email = f'short-{uuid.uuid4().hex[:8]}@example.com'
    data = {'email': email, 'name': 'Short', 'password': 'short'}
    assert api('POST', '/v1/signup', json=data).status_code == 422
    assert sql('accounts', f"select count(*) from customers_customer where email = '{email}'"
               ) == [['0']]


def test_catalog_with_stock_and_search():
    api = Api()
    r = api('GET', '/v1/products', params={'category': 'garden'})
    assert r.status_code == 200
    assert {p['category'] for p in r.json()} == {'garden'}
    assert all('available' in p for p in r.json())
    r = api('GET', '/v1/products', params={'q': 'hammer'})
    assert [p['sku'] for p in r.json()] == ['HAMM-001']


def test_full_order_with_charge_email_and_cancellation(api: Api):
    set_stock('HOSE-004', 12)
    hose, bulb = product('HOSE-004'), product('BULB-008')
    r = api.order([(hose, 2), (bulb, 1)])
    assert r.status_code == 201, r.text
    order = r.json()
    assert order['status'] == 'confirmed'
    assert order['total'] == '3090.00'
    assert stock('HOSE-004') == (12, 2)
    # The charge carries the order's reference: it is made before the order has an id.
    ref = sql('orders', f"select reference from orders where id = {order['id']}")[0][0]
    assert sql('payments', f"select status from charges where \"order\" = '{ref}'"
               ) == [['authorized']]

    email = api('GET', '/v1/me').json()['email']
    wait_for(lambda: f'Order {order["id"]} confirmed' in emails_to(email))

    r = api('POST', f'/v1/orders/{order["id"]}/cancel', json={'reason': 'changed my mind'})
    assert r.status_code == 200, r.text
    assert r.json()['status'] == 'cancelled'
    assert stock('HOSE-004') == (12, 0)
    assert sql('payments', f"select status from charges where \"order\" = '{ref}'"
               ) == [['refunded']]
    wait_for(lambda: f'Order {order["id"]} cancelled' in emails_to(email))


def test_an_order_with_one_line_without_stock_reserves_none(api: Api):
    """Every line goes in one request, and the answer names the product, not its place."""
    set_stock('HOSE-004', 12)
    set_stock('LADD-009', 1)
    r = api.order([(product('HOSE-004'), 2), (product('LADD-009'), 2)])
    assert r.status_code == 409, r.text
    assert r.json() == {'detail': 'only 1 of LADD-009 left', 'code': 'out_of_stock',
                        'data': {'sku': 'LADD-009', 'available': 1}}
    assert (stock('HOSE-004'), stock('LADD-009')) == ((12, 0), (1, 0))


def test_an_order_already_shipped_is_not_cancelled(api: Api):
    oid = api.order([(product('BULB-008'), 1)]).json()['id']
    sql('orders', f"update orders set status = 'shipped' where id = {oid}")
    r = api('POST', f'/v1/orders/{oid}/cancel', json={'reason': 'too late'})
    assert r.status_code == 409, r.text
    assert (r.json()['code'], r.json()['data']) == ('order_closed', {'state': 'shipped'})


def test_ship_is_not_for_the_gateway(api: Api):
    """`ship` belongs to orders, for the warehouse; the gateway neither exposes nor may call it."""
    r = api.order([(product('BULB-008'), 1)])
    assert api('POST', f'/v1/orders/{r.json()["id"]}/ship').status_code in (404, 405)


def test_a_customer_does_not_see_another_customers_orders(api: Api):
    r = api.order([(product('BULB-008'), 1)])
    other = Api()
    other.new_customer()
    assert other('GET', f'/v1/orders/{r.json()["id"]}').status_code == 404
    assert other('GET', '/v1/orders').json() == []


def test_no_token_401():
    api = Api()
    assert api.order([(1, 1)]).status_code == 401
    api.token = 'eyJ.not.valid'
    assert api('GET', '/v1/orders').status_code == 401
