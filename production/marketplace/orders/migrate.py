from __future__ import annotations

from marketplace.common import db

from .domain import metadata


def main() -> None:
    metadata.create_all(db.engine())
    print('orders: tables created')


if __name__ == '__main__':
    main()
