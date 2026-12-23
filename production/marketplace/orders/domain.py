"""Orders: the table, the event outbox and the create saga."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import sqlalchemy as sa
from remote_framework.concurrency import capture
from remote_framework.deadlines import compensating
from remote_framework.exceptions import RemoteNotFound
from remote_framework.flask import remote_client
from remote_framework.handler import InvalidInput
from remote_framework.sqlalchemy_store import SQLAlchemyStore, table_for

from marketplace.contracts import Accounts, Catalog, Inventory, Orders, Payments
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


def _event(type_: str, **data) -> dict:
    context = capture()
    # The HTTP request's deadline is not the one of the email sent later:
    # `capture()` always carries it and there is no way to ask it not to (P-11).
    context.pop('deadline_ms', None)
    return {'type': type_, 'data': dict(data, context=context), 'created': _now()}


class OrderStore(SQLAlchemyStore):
    """The framework's store, plus the event in the same transaction.

    Subclassing is needed: a hook runs outside the store's transaction, and
    `SQLAlchemyStore` doesn't let you add rows to it (P-09). It copies the
    few lines of the framework's `create` and `update`.
    """

    def create(self, values: dict[str, Any]) -> dict[str, Any]:
        event = values.pop('_event', None)
        with self.engine.begin() as connection:
            result = connection.execute(sa.insert(self.table).values(**self._in(values)))
            pk = result.inserted_primary_key[0]
            if event:
                event['data']['order'] = pk
                connection.execute(sa.insert(outbox).values(**event))
        return self.get(pk)

    def update(self, pk, values, expected=None):
        event = values.pop('_event', None)
        if event is None:
            return super().update(pk, values, expected)
        condition = [self._pk == pk] + [
            self.table.c[n] == v for n, v in self._in(
                {n: v for n, v in (expected or {}).items()
                 if not self.resource.field(n).stored_as_json}).items()]
        with self.engine.begin() as connection:
            updated = connection.execute(sa.update(self.table).where(*condition)
                                         .values(**self._in(values))).rowcount
            if updated:
                event['data']['order'] = pk
                connection.execute(sa.insert(outbox).values(**event))
        if not updated:
            from remote_framework.handler import Conflict
            if expected and self.get(pk) is not None:
                raise Conflict(f'Order {pk} changed while it was being read')
            return None
        return self.get(pk)


# --- the clients: the Flask app's (RemoteFramework), one per service -----------------

def accounts():
    return remote_client(Accounts)


def catalog():
    return remote_client(Catalog)


def inventory():
    return remote_client(Inventory)


def payments():
    return remote_client(Payments)


# --- creating an order: a saga with compensation ----------------------------------------

def on_create(values):
    """Customer, prices, reservations and charge; if something fails, what was done is undone.

    Each remote step carries an idempotency key derived from the
    `reference`: if the caller repeats the create (a timeout, a retry from
    the gateway), the reservations and the charge are not repeated.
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

    products = {p.id: p for p in catalog().Product.objects.filter(id__in=ids)}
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

    # Each step's keys belong to this attempt, not to the order: if the create
    # fails and is compensated, and the caller repeats it with the same key, a
    # per-order key would return the already released reservation as if it
    # still held, and the order would be confirmed with no stock (P-12).
    attempt = f'{ref}-{uuid.uuid4().hex[:8]}'
    reserved, charge = [], None
    try:
        for i in items:
            inventory().Stock.reserve(i['sku'], quantity=i['quantity'], order=ref,
                                      idempotency_key=f'{attempt}-reserve-{i["sku"]}')
            reserved.append(i)
        charge = payments().Charge.create(order=ref, customer=values['customer'], amount=total,
                                          currency=currencies.pop(),
                                          idempotency_key=f'{attempt}-charge')
        yield dict(values, items=items, total=total, currency=charge.currency, charge=charge.id,
                   created=_now(),
                   _event=_event('order_confirmed', reference=ref))
    except BaseException:
        logger.warning('order creation failed; compensating',
                       extra={'data': {'reference': ref, 'reserved': len(reserved),
                                       'charged': charge is not None}})
        # The undo gets a budget of its own: the usual reason to be here is that
        # the request's deadline ran out, and under it the release would be
        # refused before it is sent, leaving the stock reserved.
        with compensating():
            _compensate(attempt, ref, reserved, charge)
        raise
    logger.info('order confirmed', extra={'data': {'reference': ref, 'total': str(total)}})


def _compensate(attempt, ref, reserved, charge):
    """Undoes what was done. Each step on its own: one failure doesn't stop the others.

    If the charge didn't answer (a timeout), it may have gone through anyway:
    it is looked up by the reference. One that payments finishes after this
    lookup is refunded by the reconciliation (`reconcile_charges`).
    """
    charges = [charge] if charge is not None else []
    if charge is None:
        try:
            charges = list(payments().Charge.objects.filter(order=ref, status='authorized'))
        except Exception:
            logger.exception('could not look up the charge; left for reconciliation',
                             extra={'data': {'reference': ref}})
    for c in charges:
        try:
            payments().Charge.refund(c.id, idempotency_key=f'{attempt}-refund-{c.id}')
        except Exception:
            logger.exception('could not refund; left for reconciliation',
                             extra={'data': {'reference': ref, 'charge': c.id}})
    for i in reserved:
        try:
            inventory().Stock.release(i['sku'], quantity=i['quantity'], order=ref,
                                      idempotency_key=f'{attempt}-release-{i["sku"]}')
        except Exception:
            # Inventory keeps no record of reservations per order, so this can't
            # be reconciled later: it is the leak the framework doesn't prevent (P-13).
            logger.exception('could not release; stock held',
                             extra={'data': {'reference': ref, 'sku': i['sku']}})


def reconcile_charges(connection, seconds: float = 120) -> int:
    """Refunds authorized charges whose order doesn't exist or is cancelled.

    The relay runs it every minute. It is what a durable saga would do on its
    own: here it has to be written by hand because the hook's compensation
    lives in memory (P-13).
    """
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    alive = {row.reference for row in connection.execute(
        sa.select(orders.c.reference).where(orders.c.status != 'cancelled'))}
    done = 0
    for c in payments().Charge.objects.filter(status='authorized'):
        if c.order in alive or c.created > cutoff:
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
    for i in record['items']:
        inventory().Stock.release(i['sku'], quantity=i['quantity'], order=ref,
                                  idempotency_key=f'{ref}-release-{i["sku"]}')
    return {'status': 'cancelled', 'cancel_reason': reason,
            '_event': _event('order_cancelled', reference=ref)}


def ship(record):
    if record['status'] == 'shipped':
        return None
    if record['status'] != 'confirmed':
        raise OrderClosed(f'an order that is {record["status"]} cannot be shipped',
                          state=record['status'])
    ref = record['reference']
    for i in record['items']:
        inventory().Stock.confirm(i['sku'], quantity=i['quantity'], order=ref,
                                  idempotency_key=f'{ref}-confirm-{i["sku"]}')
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
