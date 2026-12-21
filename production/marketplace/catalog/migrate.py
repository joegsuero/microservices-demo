"""Creates the products table and seeds it."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa

from marketplace.common import db, seed

from .domain import metadata, products


def main() -> None:
    engine = db.engine()
    metadata.create_all(engine)
    with engine.begin() as connection:
        if connection.execute(sa.select(sa.func.count()).select_from(products)).scalar_one():
            return
        connection.execute(sa.insert(products), [
            # No defaults in the database: the framework sets the contract's
            # defaults on create, and here rows are inserted by hand.
            {'currency': 'DOP', 'active': True}
            | {k: v for k, v in p.items() if k != 'stock'}
            | {'updated': datetime.now(timezone.utc)} for p in seed.PRODUCTS])
    print('catalog: table created and seeded')


if __name__ == '__main__':
    main()
