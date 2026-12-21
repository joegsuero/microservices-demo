"""Inventory over gRPC: the process orders calls.

    python -m marketplace.inventory.grpc

A process separate from the HTTP adapter, on the same table: it scales and
restarts on its own.
"""

from __future__ import annotations

import logging
import os
import signal
import threading

from remote_framework.grpc_server import grpc_server
from remote_framework.serving import signed

from marketplace.common.config import configure_service
from marketplace.contracts import Inventory

from .domain import ACTIONS, HOOKS, store

logger = logging.getLogger('inventory.grpc')


def main() -> None:
    configure_service('inventory')
    address = f'0.0.0.0:{os.environ.get("MARKETPLACE_GRPC_PORT", "9000")}'
    server = grpc_server(Inventory, {'Stock': store()}, address,
                         authenticate=signed(), actions=ACTIONS, hooks=HOOKS)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    logger.info('gRPC listening', extra={'data': {'address': address}})
    stop.wait()
    # Calls in flight get 10 s to finish; new ones are refused.
    logger.info('stopping gRPC')
    server.stop(10).wait()


if __name__ == '__main__':
    main()
