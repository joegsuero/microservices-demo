"""The reconciler: finishes what a create of an order left half done.

    python -m marketplace.orders.reconcile

Every minute it runs the undos left behind by a process that died halfway
through a create, or whose undo failed, and refunds the charges that payments
finished once nobody was waiting for them.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
from typing import TYPE_CHECKING

from remote_framework.saga import reconcile

from marketplace.common import db, logs

from .domain import reconcile_charges

if TYPE_CHECKING:
    from flask import Flask

logger = logging.getLogger('orders.reconcile')
EVERY_S = float(os.environ.get('MARKETPLACE_RECONCILE_EVERY_S', '60'))
AGE_S = float(os.environ.get('MARKETPLACE_RECONCILE_AGE_S', '120'))


def _reconcile(app: Flask) -> None:
    # The orders clients are those of its Flask app (RemoteFramework):
    # outside a request they need its context.
    with app.app_context(), db.engine().connect() as connection:
        undos = reconcile(older_than=AGE_S)
        charges = reconcile_charges(connection, seconds=AGE_S)
    if undos.undone or undos.failed or charges:
        logger.warning('reconciled', extra={'data': dict(undos.as_dict(), charges=charges)})


def main() -> None:
    from .app import app  # importing it configures the framework, and the service's logs
    logs.configure('orders-reconciler')
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    logger.info('reconciler running')
    while not stop.is_set():
        try:
            _reconcile(app)
        except Exception:
            logger.exception('reconciliation failed; trying again in %d s', EVERY_S)
        stop.wait(EVERY_S)


if __name__ == '__main__':
    main()
