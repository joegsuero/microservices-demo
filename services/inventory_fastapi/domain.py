"""The inventory's domain: the table and the actions. No side effects on import.

What is no longer here, because the framework does it:

- **`ConditionalStore`**. An action reads, decides and writes; two
  reservations at once read the same `reserved` and oversold (H-09). The
  `ResourceHandler` now writes with `update(pk, changes, expected=<what was
  read>)` and repeats the action if the row changed in between: a plain
  `SQLAlchemyStore` is enough.
- **"must be greater than zero"**. The contract says it
  (`Annotated[int, Field(ge=1)]`) and both server and client check it before
  sending (H-08).
- **`server_default='0'` as the only source of the initial 0**. The contract
  says it, `Field(read_only=True, initial=0)` (H-24); the column keeps it for
  anyone who writes to the table on their own.
"""

from datetime import datetime, timezone

import sqlalchemy as sa
from remote_framework.handler import InvalidInput

metadata = sa.MetaData()
stock = sa.Table(
    'stock', metadata,
    sa.Column('sku', sa.String(32), primary_key=True),
    sa.Column('quantity', sa.Integer, nullable=False),
    sa.Column('reserved', sa.Integer, nullable=False, server_default='0'),
    sa.Column('warehouse', sa.String(10), nullable=False, server_default='central'),
    sa.Column('updated', sa.DateTime(timezone=True), nullable=True),
)


def _now():
    return datetime.now(timezone.utc)


def reserve(record, quantity):
    available = record['quantity'] - record['reserved']
    if quantity > available:
        raise InvalidInput({'quantity': [f'only {available} available of '
                                         f'{record["sku"]}']})
    return {'reserved': record['reserved'] + quantity, 'updated': _now()}


def release(record, quantity):
    return {'reserved': max(0, record['reserved'] - quantity), 'updated': _now()}


ACTIONS = {'Stock': {'reserve': reserve, 'release': release}}
