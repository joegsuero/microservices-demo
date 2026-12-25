"""Orders: Flask + SQLAlchemy. Orchestrates catalog (Django) and inventory (FastAPI).

    python -m services.orders_flask.app

Creating an order is a create hook (`on_create`):

1. ask the catalog for the products of every line, in one query
   (price, SKU, whether it is active);
2. reserve every line in the inventory in one request (`bulk_reserve`, with an
   idempotency key): all of them, or none if one can't be;
3. save the order with its charged items; if that fails, release them all
   (compensation, after the hook's `yield`).

Cancelling (`cancel` action, idempotent) releases every line, in one request too.

The `Orders` contract is served with the framework's WSGI door under `/api`,
next to Flask's own routes; and over gRPC with the framework's `grpc_server`.
"""

import logging
import os
import threading
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from flask import Flask, jsonify
from remote_framework import configure
from remote_framework.client import client
from remote_framework.handler import InvalidInput
from remote_framework.serving import signed
from remote_framework.sqlalchemy_store import SQLAlchemyStore
from remote_framework.wsgi import wsgi_app
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from common import topology
from contracts import Catalog, Inventory, Orders
from contracts.inventory import OutOfStock

logger = logging.getLogger('orders')

KEYS = topology.incoming_keys('orders')
configure(REMOTE_MODEL_SECURITY_PROFILE=topology.profile(),
          REMOTE_MODEL_SIGNING_KEYS=KEYS,
          REMOTE_MODEL_DEADLINE=10,
          REMOTE_SERVICES=topology.remote_services('orders', ['catalog', 'inventory']))


# --- the clients of the other services ---------------------------------------------

_clients = {}
_lock = threading.Lock()


def remote(contract):
    """One per service and process: each backend has its own connection pool."""
    with _lock:
        if contract not in _clients:
            _clients[contract] = client(contract)
        return _clients[contract]


# --- storage -----------------------------------------------------------------------

metadata = sa.MetaData()
orders = sa.Table(
    'orders', metadata,
    sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
    sa.Column('customer', sa.String(80), nullable=False),
    # The lines, as asked for and as charged, in JSON with their wire shape.
    sa.Column('lines', sa.JSON, nullable=False),
    sa.Column('items', sa.JSON, nullable=False),
    sa.Column('total', sa.Numeric(12, 2), nullable=False),
    sa.Column('status', sa.String(12), nullable=False),
    sa.Column('cancel_reason', sa.String(200), nullable=False),
    sa.Column('created', sa.DateTime(timezone=True), nullable=False),
)


def on_create(values):
    """Creating an order, between the contract's validation and the table (hook).

    What used to be a `SQLAlchemyStore` with `create` overridden (H-06), a
    retry loop on the inventory's 409 (H-09) and a hand-written translation
    of every remote error (H-18). The contract has already rejected a line
    whose quantity is not positive, naming which one (H-08, H-05), and an
    order with no lines; catalog or inventory errors not caught here are
    answered on their own: the inventory's `OutOfStock` as it is, since the
    contract lists it, a 400 field by field, 503 if the service doesn't answer.
    """
    lines = values['lines']
    ids = [line['product'] for line in lines]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise InvalidInput({'lines': [f'product {i} is in more than one line'
                                      for i in repeated]})
    products = {p.id: p for p in remote(Catalog).Product.objects.filter(id__in=ids)}
    problems = [f'line {n}: product {i} does not exist' if i not in products else
                f'line {n}: {products[i].name} is discontinued'
                for n, i in enumerate(ids, 1)
                if i not in products or not products[i].active]
    if problems:
        raise InvalidInput({'lines': problems})

    # One key per create: if the answer to the reservation is lost, the client
    # retries it and the inventory answers the same reservation without
    # repeating it (H-11).
    key = f'order-{uuid.uuid4().hex}'
    items = [{'product': line['product'], 'sku': products[line['product']].sku,
              'quantity': line['quantity'],
              'unit_price': products[line['product']].price,
              'subtotal': products[line['product']].price * line['quantity']}
             for line in lines]
    try:
        remote(Inventory).Stock.bulk_reserve(_units(items), idempotency_key=key)
    except OutOfStock as refused:
        # Nothing was reserved, so there is nothing to give back. The batch says
        # which of its records refused ("record 1: ..."); whoever buys knows the
        # product and not that number.
        raise OutOfStock(f'only {refused.available} available of {refused.sku}',
                         sku=refused.sku, available=refused.available) from None
    try:
        yield dict(values, items=items, total=sum(i['subtotal'] for i in items),
                   created=datetime.now(timezone.utc))
    except Exception:
        # Without an order, no reservation stays: it is given back
        # (compensation), and the error goes on its way to the buyer.
        logger.info('Order not created; releasing its %d line(s)', len(items))
        remote(Inventory).Stock.bulk_release(_units(items), idempotency_key=f'{key}-release')
        raise


def _units(items):
    return [{'sku': item['sku'], 'quantity': item['quantity']} for item in items]


def cancel(record, reason=''):
    if record['status'] == 'cancelled':
        return None         # idempotent: cancelling twice doesn't release twice
    # One key per order: two cancellations at once release once.
    remote(Inventory).Stock.bulk_release(_units(record['items']),
                                         idempotency_key=f'cancel-{record["id"]}')
    return {'status': 'cancelled', 'cancel_reason': reason[:200]}


def _engine():
    data = os.environ.get('SHOP_DATA', '.data')
    os.makedirs(data, exist_ok=True)
    engine = sa.create_engine(f'sqlite:///{data}/orders.sqlite3',
                              connect_args={'check_same_thread': False, 'timeout': 15})
    metadata.create_all(engine)
    return engine


engine = _engine()
store = SQLAlchemyStore(Orders.Order, orders, engine)
ACTIONS = {'Order': {'cancel': cancel}}
HOOKS = {'Order': {'create': on_create}}


# --- the Flask app -----------------------------------------------------------------

app = Flask(__name__)


@app.get('/health')
def health():
    with engine.connect() as connection:
        total = connection.execute(sa.select(sa.func.count()).select_from(orders)).scalar_one()
    return jsonify(service='orders', framework='flask', orders=total)


app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {
    '/api': wsgi_app(Orders, {'Order': store}, authenticate=signed(keys=KEYS),
                     actions=ACTIONS, hooks=HOOKS),
})


def start_grpc():
    from remote_framework.grpc_server import grpc_server
    return grpc_server(Orders, {'Order': store},
                       f'0.0.0.0:{topology.port("orders", "grpc")}',
                       authenticate=signed(keys=KEYS), actions=ACTIONS, hooks=HOOKS)


if __name__ == '__main__':
    grpc_door = start_grpc() if os.environ.get('SHOP_NO_GRPC') != '1' else None
    try:
        app.run(host='0.0.0.0', port=topology.port('orders'), threaded=True)
    finally:
        if grpc_door is not None:
            grpc_door.stop(1)
