"""Orders: the table, the event outbox and the create saga."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from remote_framework import attempt_key, with_the_write
from remote_framework.concurrency import capture
from remote_framework.exceptions import RemoteNotFound
from remote_framework.flask import remote_client
from remote_framework.handler import InvalidInput
from remote_framework.saga import undo_later, undo_step
from remote_framework.sqlalchemy_store import table_for

from marketplace.common import db
from marketplace.contracts import Accounts, Catalog, Inventory, Orders, Payments
from marketplace.contracts.inventory import OutOfStock
from marketplace.contracts.orders import OrderClosed

logger = logging.getLogger('orders')

metadata = sa.MetaData()
# Declared from the contract. The reference is unique: a purchase's
# idempotency keys come from it.
orders = table_for(Orders.Order, metadata, unique=['reference'],
                   types={'total': sa.Numeric(12, 2)})

#: Outbox (the outbox pattern): the event is written in the same transaction
#: as the order, and `relay.py` publishes it afterwards. Without it, a saved
#: order whose publication fails is never notified, and a publication made
#: before saving notifies an order that doesn't exist.
outbox = sa.Table(
    'outbox_events', metadata,
    sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
    sa.Column('type', sa.String(40), nullable=False),
    sa.Column('data', sa.JSON, nullable=False),
    sa.Column('created', sa.DateTime(timezone=True), nullable=False),
    sa.Column('published', sa.DateTime(timezone=True), nullable=True, index=True),
)


def _now():
    return datetime.now(timezone.utc)


def _publish(type_: str, **data) -> None:
    """Leaves the event in the outbox, in the transaction that writes the order."""
    # The request's deadline stays behind: the email is sent long after it.
    context = capture(deadline=False)

    def step(order, connection):
        connection.execute(sa.insert(outbox).values(
            type=type_, created=_now(),
            data=dict(data, order=order['id'], context=context)))
    with_the_write(step)


# --- the clients: the Flask app's (RemoteFramework), one per service -----------------

def accounts():
    return remote_client(Accounts)


def catalog():
    return remote_client(Catalog)


def inventory():
    return remote_client(Inventory)


def payments():
    return remote_client(Payments)


# --- creating an order: a saga ------------------------------------------------------------
#
# Each step on another service records its undo before it is taken. If the
# create fails, the framework runs what was recorded, last first; if this
# process dies halfway, the record waits in Redis and the relay runs it.

def _charge_of(ref) -> int | None:
    """The charge of the order written with this reference, or None without an order."""
    with db.engine().connect() as connection:
        return connection.execute(
            sa.select(orders.c.charge).where(orders.c.reference == ref)).scalar()


def _no_order(ref, **_) -> bool:
    return _charge_of(ref) is None


@undo_step('release-order-stock', still_needed=_no_order)
def release_stock(ref, skus, key):
    # Safe if the reservation never happened: inventory knows what the order holds.
    # With an order written, this was a second create of the same purchase, and
    # what is reserved is that order's.
    if _no_order(ref):
        inventory().Stock.bulk_release(_of(ref, skus), idempotency_key=key)


def _of(ref, skus):
    """What `bulk_release` and `bulk_confirm` take for the stock of one order."""
    return [{'sku': sku, 'order': ref} for sku in skus]


@undo_step('refund-charge', still_needed=_no_order)
def refund_charge(ref, key):
    # By the reference and not by the charge's id: if payments didn't answer (a
    # timeout), the charge may have gone through and nobody here knows its id.
    kept = _charge_of(ref)
    for c in payments().Charge.objects.filter(order=ref, status='authorized'):
        if c.id != kept:
            payments().Charge.refund(c.id, idempotency_key=f'{key}-{c.id}')


def on_create(values):
    """Customer, prices, reservations and charge; if something fails, what was done is undone.

    Each step's key belongs to this attempt (`attempt_key`), not to the order: if
    the create fails and is undone, and the caller repeats it, a per-order key
    would return the reservation already released as if it still held (P-12).
    """
    ref = values['reference']
    lines = values['lines']
    ids = [line['product'] for line in lines]
    if len(set(ids)) != len(ids):
        raise InvalidInput({'lines': ['a product appears in more than one line']})

    try:
        accounts().Customer.get(values['customer'])
    except RemoteNotFound:
        raise InvalidInput({'customer': [f'customer {values["customer"]} does not exist']}
                           ) from None

    # `fresh()`: the contract lets a page show a price 30 s old, and this one is charged.
    products = {p.id: p for p in catalog().Product.objects.fresh().filter(id__in=ids)}
    problems = [f'line {n}: product {i} does not exist' if i not in products else
                f'line {n}: {products[i].name} is not for sale'
                for n, i in enumerate(ids, 1)
                if i not in products or not products[i].active]
    if problems:
        raise InvalidInput({'lines': problems})
    currencies = {products[i].currency for i in ids}
    if len(currencies) > 1:
        raise InvalidInput({'lines': ['all lines must be in the same currency']})

    items = [{'product': p.id, 'sku': p.sku, 'name': p.name,
              'quantity': line['quantity'], 'unit_price': p.price,
              'subtotal': p.price * line['quantity']}
             for line in lines for p in [products[line['product']]]]
    total = sum(i['subtotal'] for i in items)

    # One request, and every line of it or none. The undo is still recorded: an
    # answer that never arrived may have been a yes.
    undo_later('release-order-stock', ref=ref, skus=[i['sku'] for i in items],
               key=attempt_key('release'))
    try:
        inventory().Stock.bulk_reserve(
            [{'sku': i['sku'], 'quantity': i['quantity'], 'order': ref} for i in items],
            idempotency_key=attempt_key('reserve'))
    except OutOfStock as refused:
        # The batch says which of its records refused ("record 1: ..."); whoever
        # buys knows the product and not that number.
        raise OutOfStock(f'only {refused.available} of {refused.sku} left',
                         sku=refused.sku, available=refused.available) from None
    undo_later('refund-charge', ref=ref, key=attempt_key('refund'))
    charge = payments().Charge.create(order=ref, customer=values['customer'], amount=total,
                                      currency=currencies.pop(),
                                      idempotency_key=attempt_key('charge'))
    _publish('order_confirmed', reference=ref)
    yield dict(values, items=items, total=total, currency=charge.currency, charge=charge.id,
               created=_now())
    logger.info('order confirmed', extra={'data': {'reference': ref, 'total': str(total)}})


def reconcile_charges(connection, seconds: float = 120) -> int:
    """Refunds the authorized charges that are not of an order, or of a cancelled one.

    What no undo can see: a charge that payments finishes after its undo
    looked for it and found none. The relay runs it every minute.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    kept = set(connection.scalars(
        sa.select(orders.c.charge).where(orders.c.status != 'cancelled')))
    done = 0
    for c in payments().Charge.objects.filter(status='authorized'):
        if c.id in kept or c.created > cutoff:
            continue
        payments().Charge.refund(c.id, idempotency_key=f'reconcile-{c.id}')
        logger.warning('orphan charge refunded', extra={'data': {'charge': c.id,
                                                                 'reference': c.order}})
        done += 1
    return done


# --- actions ---------------------------------------------------------------------------

def cancel(record, reason=''):
    if record['status'] == 'cancelled':
        return None
    if record['status'] != 'confirmed':
        raise OrderClosed(f'an order that is {record["status"]} cannot be cancelled',
                          state=record['status'])
    ref = record['reference']
    # It may run more than once (if the record changed between reading and
    # writing, the framework repeats it): that's why each step carries its key.
    payments().Charge.refund(record['charge'], idempotency_key=f'{ref}-refund')
    inventory().Stock.bulk_release(_of(ref, [i['sku'] for i in record['items']]),
                                   idempotency_key=f'{ref}-release')
    _publish('order_cancelled', reference=ref)
    return {'status': 'cancelled', 'cancel_reason': reason}


def ship(record):
    if record['status'] == 'shipped':
        return None
    if record['status'] != 'confirmed':
        raise OrderClosed(f'an order that is {record["status"]} cannot be shipped',
                          state=record['status'])
    ref = record['reference']
    inventory().Stock.bulk_confirm(_of(ref, [i['sku'] for i in record['items']]),
                                   idempotency_key=f'{ref}-confirm')
    return {'status': 'shipped'}


HOOKS = {'Order': {'create': on_create}}
ACTIONS = {'Order': {'cancel': cancel, 'ship': ship}}


def publish_pending(connection, send, batch: int = 100) -> int:
    """Publishes events from the outbox; marks them published in the same transaction."""
    rows = connection.execute(
        sa.select(outbox).where(outbox.c.published.is_(None)).order_by(outbox.c.id)
        .limit(batch).with_for_update(skip_locked=True)).all()
    for row in rows:
        send(json.dumps({'id': row.id, 'type': row.type, 'data': row.data},
                        default=str))
        connection.execute(sa.update(outbox).where(outbox.c.id == row.id)
                           .values(published=_now()))
    return len(rows)
