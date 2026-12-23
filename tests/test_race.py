"""Two reservations at once don't oversell, and a custom store is no longer needed.

`ResourceHandler.act()` reads the record, calls the implementation and writes
what it returns. Between the read and the write another request can read the
same value. The demo found it (docs/findings/FINDINGS.md, H-09) and solved it with
`ConditionalStore`, a `SQLAlchemyStore` that only wrote if `reserved` was
still the value read, plus a retry loop on its 409.

The framework does it now: it writes with
`update(pk, changes, expected=<what was read>)` and, if the record changed,
repeats the action. Here, a burst of 1-unit reservations against 10 in stock,
with a plain `SQLAlchemyStore`:

- **exactly 10** are confirmed, and the rest get "only 0 available";
- a store whose `update` doesn't accept `expected` can no longer serve
  actions: the handler refuses to start, instead of silently overselling.

The implementation sleeps a little between reading and deciding: that is the
latency any real action would have, and what makes the window visible.
"""

import threading
import time

import pytest
import sqlalchemy as sa
from remote_framework import contract_of
from remote_framework.exceptions import ConfigurationError
from remote_framework.handler import HandlerError, ResourceHandler
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from contracts import Inventory
from contracts.inventory import OutOfStock
from services.inventory_fastapi import domain

RESOURCE = contract_of(Inventory).resource('Stock')
THREADS = 30


def _slow_reserve(record, quantity):
    time.sleep(0.02)
    return domain.reserve(record, quantity)


def _burst(store):
    handler = ResourceHandler(RESOURCE, store, actions={
        'reserve': _slow_reserve, 'release': domain.release})
    # With 30 at once, some lose the race more than 3 times in a row.
    handler.conflict_retries = THREADS
    confirmed, sold_out, conflicts = [], [], []
    start = threading.Barrier(THREADS)

    def one():
        start.wait()
        try:
            handler.act('X-1', 'reserve', {'quantity': 1})
            confirmed.append(1)
        except OutOfStock:
            sold_out.append(1)
        except HandlerError as error:
            assert error.status == 409
            conflicts.append(1)

    threads = [threading.Thread(target=one) for _ in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return len(confirmed), store.get('X-1')['reserved'], len(sold_out), len(conflicts)


@pytest.fixture
def engine(tmp_path):
    engine = sa.create_engine(f'sqlite:///{tmp_path}/inv.sqlite3',
                              connect_args={'check_same_thread': False, 'timeout': 30})
    domain.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(sa.insert(domain.stock), [{'sku': 'X-1', 'quantity': 10}])
    return engine


def test_the_framework_store_never_oversells(engine):
    store = SQLAlchemyStore(RESOURCE, domain.stock, engine)
    confirmed, reserved, sold_out, conflicts = _burst(store)
    assert confirmed == reserved == 10
    assert sold_out + conflicts == THREADS - 10


def test_a_store_that_cannot_write_conditionally_does_not_start(engine):
    class Unconditional(SQLAlchemyStore):
        def update(self, pk, values):          # what a "normal" hand-written store had
            return super().update(pk, values)

    with pytest.raises(ConfigurationError, match='second write would erase the first'):
        ResourceHandler(RESOURCE, Unconditional(RESOURCE, domain.stock, engine),
                        actions={'reserve': domain.reserve, 'release': domain.release})
