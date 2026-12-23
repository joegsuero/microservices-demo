"""Inventory: the table and the actions, shared by the gRPC and the ASGI adapters."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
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


# The actions return absolute values computed from what they read: the
# framework only writes them if the record is still as it was read, and if
# not, it reads again and decides again. No lock is needed here.

def reserve(record, quantity, order):
    free = record['quantity'] - record['reserved']
    if quantity > free:
        raise OutOfStock(f'only {free} of {record["sku"]} left',
                         sku=record['sku'], available=free)
    return {'reserved': record['reserved'] + quantity, 'updated': _now()}


def release(record, quantity, order):
    if quantity > record['reserved']:
        raise InvalidInput({'quantity': [
            f'{record["sku"]} has {record["reserved"]} reserved, not {quantity}']})
    return {'reserved': record['reserved'] - quantity, 'updated': _now()}


def confirm(record, quantity, order):
    """The reservation leaves the warehouse: both the reserved and the total go down."""
    if quantity > record['reserved']:
        raise InvalidInput({'quantity': [
            f'{record["sku"]} has {record["reserved"]} reserved, not {quantity}']})
    return {'reserved': record['reserved'] - quantity,
            'quantity': record['quantity'] - quantity, 'updated': _now()}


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
