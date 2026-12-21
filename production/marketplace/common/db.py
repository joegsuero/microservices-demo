"""A service's database: Postgres, with the password in a mounted secret.

    MARKETPLACE_DB_HOST, MARKETPLACE_DB_NAME, MARKETPLACE_DB_USER
    MARKETPLACE_DB_PASSWORD_FILE   the secret's file (/run/secrets/...)
    MARKETPLACE_DB_URL             or the whole URL (tests: sqlite:///...)

`engine()` returns a real SQLAlchemy engine, which the framework's stores
require. Creating it opens no connection, so building it on import is fine.
What must not happen is a forked worker reusing a connection its parent
opened (gunicorn with `--preload`, `multiprocessing`): two processes would
then write to the same socket. So after a fork the child drops the inherited
pool without closing its connections, as SQLAlchemy recommends, and opens
its own.
"""

from __future__ import annotations

import os
import threading

import sqlalchemy as sa

_engine: sa.Engine | None = None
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
    """The process's engine, created on first use."""
    global _engine
    with _lock:
        if _engine is None:
            target = url()
            if str(target).startswith('sqlite'):
                _engine = sa.create_engine(target, connect_args={'check_same_thread': False})
            else:
                _engine = sa.create_engine(target, pool_size=5, max_overflow=5,
                                           pool_pre_ping=True, pool_recycle=1800)
        return _engine


def _after_fork_in_child() -> None:
    # The parent's connections stay open for the parent; the child starts an empty pool.
    global _lock
    _lock = threading.Lock()   # a lock held by another thread at the fork would never be released
    if _engine is not None:
        _engine.dispose(close=False)


os.register_at_fork(after_in_child=_after_fork_in_child)
