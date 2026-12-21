"""Creates the table and seeds the stock. A deployment step, not part of each worker's start."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa

from marketplace.common import db, seed

from .domain import metadata, stock


def main() -> None:
    engine = db.engine()
    metadata.create_all(engine)
    with engine.begin() as connection:
        if connection.execute(sa.select(sa.func.count()).select_from(stock)).scalar_one():
            return
        now = datetime.now(timezone.utc)
        connection.execute(sa.insert(stock), [
            {'sku': p['sku'], 'quantity': p['stock'], 'reserved': 0,
             'updated': now} for p in seed.PRODUCTS])
    print('inventory: table created and seeded')


if __name__ == '__main__':
    main()
