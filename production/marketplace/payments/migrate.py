from __future__ import annotations

from marketplace.common import db

from .domain import metadata


def main() -> None:
    metadata.create_all(db.engine())
    print('payments: table created')


if __name__ == '__main__':
    main()
