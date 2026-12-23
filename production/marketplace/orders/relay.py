"""The outbox relay: publishes to Redis the events orders saved.

    python -m marketplace.orders.relay

Several replicas can run at once: `FOR UPDATE SKIP LOCKED` shares out the
rows. If Redis is down, the events wait in the table.

Every minute it also reconciles: it runs the undos left behind by a process
that died halfway through a create, or whose undo failed, and refunds the
charges that payments finished once nobody was waiting for them.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time

import redis
from remote_framework.saga import reconcile

from marketplace.common import db, logs

from .domain import publish_pending, reconcile_charges

logger = logging.getLogger('orders.relay')
QUEUE = 'marketplace:events'
EVERY_S = float(os.environ.get('MARKETPLACE_RECONCILE_EVERY_S', '60'))
AGE_S = float(os.environ.get('MARKETPLACE_RECONCILE_AGE_S', '120'))


def _reconcile() -> None:
    # The orders clients are those of its Flask app (RemoteFramework):
    # outside a request they need its context.
    from .app import app
    with app.app_context(), db.engine().connect() as connection:
        undos = reconcile(older_than=AGE_S)
        charges = reconcile_charges(connection, seconds=AGE_S)
    if undos.undone or undos.failed or charges:
        logger.warning('reconciled', extra={'data': dict(undos.as_dict(), charges=charges)})


def main() -> None:
    logs.configure('orders-relay')
    next_reconcile = 0.0
    with open(os.environ['MARKETPLACE_REDIS_URL_FILE'], encoding='utf-8') as f:
        client = redis.Redis.from_url(f.read().strip(), socket_timeout=2)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    logger.info('relay running')
    while not stop.is_set():
        if time.monotonic() >= next_reconcile:
            next_reconcile = time.monotonic() + EVERY_S
            try:
                _reconcile()
            except Exception:
                logger.exception('reconciliation failed; retrying in a minute')
        try:
            with db.engine().begin() as connection:
                n = publish_pending(connection, lambda e: client.lpush(QUEUE, e))
            if n:
                logger.info('events published', extra={'data': {'n': n}})
                continue
        except Exception:
            logger.exception('could not publish; retrying')
        stop.wait(1.0)


if __name__ == '__main__':
    main()
