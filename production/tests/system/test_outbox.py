"""The events of an order on their way to the queue: a relay that fails partway through
a batch, one that dies there, and an outbox with events from before the framework's."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone

import pytest
from conftest import Api, compose, emails_to, product, redis, run_in, set_stock, sql, wait_for

#: One pass of the relay, over the real table and to the real queue, that goes wrong
#: after the second event. `os._exit` is a process killed: nothing is committed.
PASS = '''
import json, os
from marketplace.orders.domain import outbox
publish, sent = outbox.send, []

def send(event):
    if len(sent) == 2:
        {goes_wrong}
    publish(event)
    sent.append(event.id)
    print(json.dumps(sent), flush=True)

outbox.send = send
passed = outbox.relay()
print(json.dumps([sent, passed.sent, passed.failed]))
'''


def _waiting() -> list[str]:
    return [row[0] for row in sql('orders', 'select event_id from outbox_events order by id')]


def _queued() -> list[str]:
    """The ids in the queue, the oldest first."""
    raw = redis('LRANGE', 'marketplace:events', '0', '-1')
    return [json.loads(line)['id'] for line in reversed(raw.splitlines()) if line]


@pytest.fixture
def nobody_sends():
    """The relay and the worker stopped, and nothing left of the tests before."""
    wait_for(lambda: not _waiting(), 60)
    compose('stop', 'relay')
    wait_for(lambda: not _queued()
             and redis('LLEN', 'marketplace:events:in-progress') == '0', 60)
    compose('stop', 'notifications')
    yield
    compose('start', 'relay', 'notifications')


def _five_orders(api: Api) -> list[int]:
    set_stock('BULB-008', 200)
    bulb = product('BULB-008')
    # After the tests that stop services, the circuits to them may still be open.
    first = wait_for(lambda: (r := api.order([(bulb, 1)])).status_code == 201 and r, 40, 2)
    return [first.json()['id'], *(api.order([(bulb, 1)]).json()['id'] for _ in range(4))]


def _one_email_each(api: Api, orders: list[int]) -> None:
    email = api('GET', '/v1/me').json()['email']
    expected = Counter(f'Order {n} confirmed' for n in orders)
    compose('start', 'notifications')
    wait_for(lambda: Counter(emails_to(email)) >= expected, 60)
    wait_for(lambda: not _queued(), 30)
    assert Counter(emails_to(email)) == expected


def test_a_failure_partway_through_a_batch_repeats_nothing(api: Api, nobody_sends):
    """What was sent before the failure stays sent, and the rest waits its turn."""
    orders = _five_orders(api)
    events = _waiting()
    sent, passed, failed = run_in('orders', PASS.format(
        goes_wrong="raise ConnectionError('the queue is gone')"))
    assert (sent, passed, failed) == (events[:2], 2, 1)
    assert _waiting() == events[2:]

    compose('start', 'relay')
    wait_for(lambda: not _waiting(), 60)
    # The one that failed is put off, so it may be the last: each once, in any order.
    assert Counter(_queued()) == Counter(events)
    _one_email_each(api, orders)


def test_a_relay_killed_partway_through_a_batch_repeats_with_the_same_id(api: Api, nobody_sends):
    """It sends again what it had not committed, and the worker drops what it has seen."""
    orders = _five_orders(api)
    events = _waiting()
    sent = run_in('orders', PASS.format(goes_wrong='os._exit(9)'), check=False)
    assert sent == events[:2]
    assert _waiting() == events

    compose('start', 'relay')
    wait_for(lambda: not _waiting(), 60)
    assert _queued() == events[:2] + events
    _one_email_each(api, orders)


def test_an_order_cancelled_before_its_email_is_only_told_so(api: Api, nobody_sends):
    """Events can be late: the worker goes by the order as it is, not as it was."""
    [order, *_] = _five_orders(api)
    r = api('POST', f'/v1/orders/{order}/cancel', json={'reason': 'changed my mind'})
    assert r.status_code == 200, r.text
    compose('start', 'relay', 'notifications')
    email = api('GET', '/v1/me').json()['email']
    wait_for(lambda: f'Order {order} cancelled' in emails_to(email), 60)
    assert f'Order {order} confirmed' not in emails_to(email)


#: The table this demo had, in a schema of its own, with an event sent and two to send.
UPGRADE = '''
import json
import sqlalchemy as sa
from marketplace.common import db

with db.engine().begin() as connection:
    connection.execute(sa.text('drop schema if exists upgrade cascade'))
    connection.execute(sa.text('create schema upgrade'))
db._engine = sa.create_engine(db.url(), connect_args={'options': '-csearch_path=upgrade'})
with db.engine().begin() as connection:
    connection.execute(sa.text("""
        create table outbox_events (id serial primary key, type varchar(40) not null,
            data json not null, created timestamptz not null, published timestamptz)"""))
    connection.execute(sa.text(
        'create index ix_outbox_events_published on outbox_events (published)'))
    for order, published in ((1, 'now()'), (2, 'null'), (3, 'null')):
        connection.execute(sa.text(f"""
            insert into outbox_events (type, data, created, published)
            values ('order_confirmed', :data, '2026-12-24T10:00:00Z', {published})"""),
            {'data': json.dumps({'reference': f'ref-{order}', 'order': order,
                                 'context': {'user_id': 'gateway'}})})

from marketplace.orders import migrate
from marketplace.orders.domain import outbox
migrate.main()
migrate.main()   # a second one finds nothing to move
sent = []
outbox.send = lambda event: sent.append(event.as_dict())
outbox.relay()
left = outbox.waiting()
with db.engine().begin() as connection:
    connection.execute(sa.text('drop schema upgrade cascade'))
print(json.dumps([sent, left]))
'''


def test_the_events_waiting_in_the_old_outbox_are_moved_to_the_new_one():
    sent, left = run_in('orders', UPGRADE)
    assert left == 0
    assert [datetime.fromisoformat(event.pop('created')) for event in sent] == [
        datetime(2026, 12, 24, 10, tzinfo=timezone.utc)] * 2
    assert sent == [{'id': str(n), 'type': 'order_confirmed',
                     'data': {'reference': f'ref-{n}', 'order': n},
                     'context': {'user_id': 'gateway'}} for n in (2, 3)]
