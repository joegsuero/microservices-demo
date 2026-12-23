"""Inventory: the tables and the actions, shared by the gRPC and the ASGI adapters."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from remote_framework import with_the_write
from remote_framework.handler import InvalidInput
from remote_framework.sqlalchemy_store import table_for

from marketplace.common import db
from marketplace.contracts import Inventory
from marketplace.contracts.inventory import OutOfStock

metadata = sa.MetaData()
# Declared from the contract. What the database also guarantees, even when
# two actions arrive at once, goes in its constraints.
stock = table_for(Inventory.Stock, metadata)
stock.append_constraint(sa.CheckConstraint('quantity >= 0', name='quantity_not_negative'))
stock.append_constraint(
    sa.CheckConstraint('reserved >= 0 AND reserved <= quantity', name='reserved_valid'))


def _now():
    return datetime.now(timezone.utc)


#: What each order has set aside. A row is written and removed in the same
#: transaction as the `reserved` it adds up to (`with_the_write`).
reservations = sa.Table(
    'reservations', metadata,
    sa.Column('order', sa.String(64), primary_key=True),
    sa.Column('sku', sa.String(32), primary_key=True),
    sa.Column('quantity', sa.Integer, nullable=False),
)


def _mine(order, sku):
    return sa.and_(reservations.c.order == order, reservations.c.sku == sku)


def _held(order, sku) -> int:
    with db.engine().connect() as connection:
        return connection.execute(
            sa.select(reservations.c.quantity).where(_mine(order, sku))).scalar() or 0


def _hold(order, sku, quantity) -> None:
    """With the coming write, `order` holds `quantity` of `sku`, whatever it held."""
    def step(record, connection):
        connection.execute(sa.delete(reservations).where(_mine(order, sku)))
        if quantity:
            connection.execute(sa.insert(reservations).values(
                order=order, sku=sku, quantity=quantity))
    with_the_write(step)


# The actions return absolute values computed from what they read: the
# framework only writes them if the record is still as it was read, and if
# not, it reads again and decides again. No lock is needed here.

def reserve(record, quantity, order):
    held = _held(order, record['sku'])
    free = record['quantity'] - record['reserved'] + held
    if quantity > free:
        raise OutOfStock(f'only {free} of {record["sku"]} left',
                         sku=record['sku'], available=free)
    _hold(order, record['sku'], quantity)
    return {'reserved': record['reserved'] - held + quantity, 'updated': _now()}


def release(record, order):
    held = _held(order, record['sku'])
    if not held:
        return None
    _hold(order, record['sku'], 0)
    return {'reserved': record['reserved'] - held, 'updated': _now()}


def confirm(record, order):
    """The reservation leaves the warehouse: both the reserved and the total go down."""
    held = _held(order, record['sku'])
    if not held:
        raise InvalidInput({'order': [f'{order} has no {record["sku"]} reserved']})
    _hold(order, record['sku'], 0)
    return {'reserved': record['reserved'] - held, 'quantity': record['quantity'] - held,
            'updated': _now()}


def on_create(values):
    return dict(values, updated=_now())


def on_update(record, changes):
    return dict(changes, updated=_now())


ACTIONS = {'Stock': {'reserve': reserve, 'release': release, 'confirm': confirm}}
HOOKS = {'Stock': {'create': on_create, 'update': on_update}}


def store():
    from remote_framework.sqlalchemy_store import SQLAlchemyStore

    from marketplace.contracts import Inventory
    return SQLAlchemyStore(Inventory.Stock, stock, db.engine())
