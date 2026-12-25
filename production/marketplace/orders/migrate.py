from __future__ import annotations

import sqlalchemy as sa
from remote_framework.outbox import Event

from marketplace.common import db

from .domain import metadata, outbox


def _out_of_the_old_outbox(connection: sa.Connection) -> list[Event]:
    """What was still to be sent in the outbox this demo had before the framework's.

    That table has the same name and other columns, so it goes, and the events it had
    already sent go with it. In Postgres all of it is one transaction: if anything fails,
    the old table is still there.
    """
    found = sa.inspect(connection)
    if (not found.has_table(outbox.table.name)
            or 'published' not in {c['name'] for c in found.get_columns(outbox.table.name)}):
        return []
    # An order being written now is waited for. One that code from before writes later is
    # refused, and undone, and not saved with an event that nobody would send.
    connection.execute(sa.text(f'lock table {outbox.table.name} in access exclusive mode'))
    old = sa.Table(outbox.table.name, sa.MetaData(), autoload_with=connection)
    rows = connection.execute(
        sa.select(old).where(old.c.published.is_(None)).order_by(old.c.id)).all()
    old.drop(connection)
    # The same id: notifications drops the event if the old relay did send it.
    return [Event(id=str(row.id), type=row.type, created=row.created,
                  data={k: v for k, v in row.data.items() if k != 'context'},
                  context=row.data.get('context') or {}) for row in rows]


def main() -> None:
    with db.engine().begin() as connection:
        waiting = _out_of_the_old_outbox(connection)
        metadata.create_all(connection)
        for event in waiting:
            outbox.write(event, connection)
    print(f'orders: tables created, {len(waiting)} events moved from the old outbox')


if __name__ == '__main__':
    main()
