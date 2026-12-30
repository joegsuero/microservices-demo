"""The notifications worker: takes events from Redis and sends emails.

    python -m marketplace.notifications.worker

Each event carries the context of the request that created it (the framework's
outbox, in orders): with `restore()` the email and its calls to accounts and orders stay
in the same trace and with the same correlation id as the order creation.

At-least-once delivery: the event moves to an "in progress" list with
`BLMOVE` and is removed when done; one that fails goes back to the queue up
to three times and then to `marketplace:events:dead`. When a service answers that
this worker asks too much (429), it waits and tries again, and that does not
count. The event id keeps the same email from being sent twice (key
`marketplace:notified:<id>`), which is also what drops one that the relay sent twice.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import smtplib
import threading
from email.message import EmailMessage

import redis
from remote_framework.concurrency import restore
from remote_framework.exceptions import RemoteModelException, RemoteRateLimited

from marketplace.common.config import configure_service

from .models import Customer, Order

logger = logging.getLogger('notifications')
QUEUE, IN_PROGRESS, DEAD = ('marketplace:events', 'marketplace:events:in-progress',
                            'marketplace:events:dead')
ATTEMPTS = 3


def _redis() -> redis.Redis:
    with open(os.environ['MARKETPLACE_REDIS_URL_FILE'], encoding='utf-8') as f:
        return redis.Redis.from_url(f.read().strip(), socket_timeout=10)


def _email(to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message['From'] = os.environ.get('MARKETPLACE_EMAIL_FROM', 'marketplace@example.invalid')
    message['To'] = to
    message['Subject'] = subject
    message.set_content(body)
    host, _, port = os.environ.get('MARKETPLACE_SMTP', 'mailpit:1025').partition(':')
    with smtplib.SMTP(host, int(port or 25), timeout=10) as smtp:
        smtp.send_message(message)


def handle(event: dict) -> None:
    data = event['data']
    with restore(event.get('context')):
        order = Order.objects.get(pk=data['order'])
        customer = Customer.objects.get(pk=order.customer)
        if not customer.accepts_emails:
            logger.info('customer opted out of emails', extra={'data': {'event': event['id']}})
            return
        if event['type'] == 'order_confirmed':
            if order.status == 'cancelled':
                # Events may arrive late, or after the one that follows them.
                logger.info('order already cancelled', extra={'data': {'event': event['id']}})
                return
            subject = f'Order {order.id} confirmed'
            body = (f'Hi {customer.greeting()}, we received your order for {order.total} '
                    f'{order.currency}.\n')
        elif event['type'] == 'order_cancelled':
            subject = f'Order {order.id} cancelled'
            body = (f'Hi {customer.greeting()}, we cancelled your order. '
                    f'Reason: {order.cancel_reason}\n')
        else:
            logger.info('event ignored', extra={'data': {'type': event['type']}})
            return
        _email(customer.email, subject, body)
        logger.info('email sent', extra={'data': {'event': event['id'],
                                                  'order': order.id}})


def _process(r: redis.Redis, raw: bytes, stop: threading.Event) -> None:
    """One event: its email, and out of the "in progress" list. If Redis fails halfway the
    event stays in that list, and is taken from there when Redis is back."""
    event = json.loads(raw)
    done = f'marketplace:notified:{event["id"]}'
    try:
        if not r.exists(done):
            handle(event)
            r.set(done, 1, ex=7 * 24 * 3600)
    except redis.RedisError:
        raise       # nothing is wrong with the event
    except RemoteRateLimited as error:
        # Not a failure of the event: it is this worker going too fast. The event
        # goes back uncounted, and the worker waits what the service asked for.
        r.rpush(QUEUE, raw)
        stop.wait(min(error.retry_after or 1.0, 5.0))
    except (RemoteModelException, OSError) as error:
        event['attempts'] = event.get('attempts', 0) + 1
        target = DEAD if event['attempts'] >= ATTEMPTS else QUEUE
        logger.warning('event failed', extra={'data': {
            'event': event['id'], 'attempts': event['attempts'],
            'error': type(error).__name__}})
        r.lpush(target, json.dumps(event))
    except Exception:
        logger.exception('invalid event', extra={'data': {'event': event.get('id')}})
        r.lpush(DEAD, raw)
    r.lrem(IN_PROGRESS, 1, raw)


def run(r: redis.Redis, stop: threading.Event) -> None:
    """Event after event until `stop`. Without Redis it waits for it: dying would only hand
    the wait to whoever restarts it, and Kubernetes takes longer each time."""
    left_over = True
    while not stop.is_set():
        try:
            # What was left half done, by a previous life or by Redis going away, goes
            # back to the queue.
            while left_over and r.lmove(IN_PROGRESS, QUEUE, 'RIGHT', 'LEFT'):
                pass
            left_over = False
            raw = r.blmove(QUEUE, IN_PROGRESS, 2, 'RIGHT', 'LEFT')
            if raw is not None:
                _process(r, raw, stop)
        except redis.RedisError:
            logger.exception('redis not responding')
            left_over = True
            stop.wait(1.0)


def main() -> None:
    configure_service('notifications')
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    logger.info('notifications running')
    run(_redis(), stop)

if __name__ == '__main__':
    main()
