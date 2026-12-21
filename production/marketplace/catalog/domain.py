"""Catalog: the products table."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from remote_framework.sqlalchemy_store import table_for

from marketplace.contracts import Catalog

metadata = sa.MetaData()
# Declared from the contract: the types, the nulls and the key come from it.
# What the contract doesn't say goes here: the price's digits and what is unique.
products = table_for(Catalog.Product, metadata, unique=['sku'],
                     types={'price': sa.Numeric(12, 2)})


def _stamp(values):
    return dict(values, updated=datetime.now(timezone.utc))


HOOKS = {'Product': {'create': _stamp, 'update': lambda record, changes: _stamp(changes)}}
