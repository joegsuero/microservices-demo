"""A service's database: Postgres, with the password in a mounted secret.

    MARKETPLACE_DB_HOST, MARKETPLACE_DB_NAME, MARKETPLACE_DB_USER
    MARKETPLACE_DB_PASSWORD_FILE   the secret's file (/run/secrets/...)
    MARKETPLACE_DB_URL             or the whole URL (tests: sqlite:///...)

The engine is created the first time it is asked for, not on import:
gunicorn imports the app in the master and then forks, and a connection pool
opened before the fork is shared between workers, which is how two processes
end up writing to the same socket.
"""

from __future__ import annotations

import os
import threading

import sqlalchemy as sa

_engines: dict[str, sa.Engine] = {}
_lock = threading.Lock()


def url() -> sa.URL | str:
    if os.environ.get('MARKETPLACE_DB_URL'):
        return os.environ['MARKETPLACE_DB_URL']
    with open(os.environ['MARKETPLACE_DB_PASSWORD_FILE'], encoding='utf-8') as file:
        password = file.read().strip()
    return sa.URL.create('postgresql+psycopg', username=os.environ['MARKETPLACE_DB_USER'],
                         password=password, host=os.environ.get('MARKETPLACE_DB_HOST', 'postgres'),
                         database=os.environ['MARKETPLACE_DB_NAME'])


def engine() -> sa.Engine:
    pid = str(os.getpid())
    with _lock:
        if pid not in _engines:
            target = url()
            if str(target).startswith('sqlite'):
                _engines[pid] = sa.create_engine(target,
                                                 connect_args={'check_same_thread': False})
            else:
                _engines[pid] = sa.create_engine(target, pool_size=5, max_overflow=5,
                                                 pool_pre_ping=True, pool_recycle=1800)
        return _engines[pid]


class LazyEngine:
    """Behaves like the engine, but creates it on first use (in the worker, not the master).

    `SQLAlchemyStore` takes an engine when it is built, and the adapter is
    built when the app is imported, in the gunicorn master.
    """

    def __getattr__(self, name):
        return getattr(engine(), name)
