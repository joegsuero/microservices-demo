"""Where the events orders writes with its records go: Redis, for notifications.

The framework's relay takes them there, as a process of its own:

    remote relay marketplace.orders.domain:outbox --app marketplace.orders.events:start

Several can run at once. While Redis is down, the events wait in the table.
"""

from __future__ import annotations

import functools
import os
from typing import TYPE_CHECKING

from marketplace.common import logs

if TYPE_CHECKING:
    import redis
    from remote_framework.outbox import Event

QUEUE = 'marketplace:events'


@functools.cache
def _redis() -> redis.Redis:
    # Here because only the relay sends, and the service imports this module too.
    import redis
    with open(os.environ['MARKETPLACE_REDIS_URL_FILE'], encoding='utf-8') as f:
        return redis.Redis.from_url(f.read().strip(), socket_timeout=2)


def publish(event: Event) -> None:
    """Returns once Redis has the event: the relay deletes it then."""
    _redis().lpush(QUEUE, event.to_json())


def start() -> None:
    """What the relay runs first. It calls no service, so logs are all it configures."""
    logs.configure('orders-relay')
