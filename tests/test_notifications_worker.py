"""The worker of the marketplace when Redis goes away, without starting anything.

It used to die if that happened with an event in its hands, and to die again on each start
until Redis was back. On Kubernetes that is a restart that takes longer each time.
"""

import json
import os
import sys
import threading

import pytest
import redis

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'production'))

from marketplace.notifications import worker  # noqa: E402


class Redis:
    """The commands the worker uses, on lists, and `fails` times without a server."""

    def __init__(self, *events):
        self.lists = {worker.QUEUE: [json.dumps(e) for e in events], worker.IN_PROGRESS: [],
                      worker.DEAD: []}
        self.keys, self.failing, self.empty = set(), {}, threading.Event()

    def _command(self, name):
        if self.failing.get(name, 0) > 0:
            self.failing[name] -= 1
            raise redis.ConnectionError(name)

    def lmove(self, source, target, *_):
        self._command('lmove')
        if not self.lists[source]:
            return None
        self.lists[target].insert(0, self.lists[source].pop())
        return self.lists[target][0]

    def blmove(self, source, target, _seconds, *_):
        self._command('blmove')
        if (raw := self.lmove(source, target)) is None:
            self.empty.set()
        return raw

    def exists(self, key):
        self._command('exists')
        return key in self.keys

    def set(self, key, *_, **__):
        self._command('set')
        self.keys.add(key)

    def lpush(self, name, raw):
        self._command('lpush')
        self.lists[name].insert(0, raw)

    def lrem(self, name, _count, raw):
        self._command('lrem')
        self.lists[name].remove(raw)


@pytest.fixture
def handled(monkeypatch):
    seen = []
    monkeypatch.setattr(worker, 'handle', lambda event: seen.append(event['id']))
    return seen


def run_until_empty(r):
    """Runs the worker until its queue is empty, and gives back what it died of, if it did."""
    stop, died = threading.Event(), []
    stop.wait = lambda seconds=None: False      # no need to wait a real second

    def target():
        try:
            worker.run(r, stop)
        except Exception as error:
            died.append(error)
            r.empty.set()
    thread = threading.Thread(target=target)
    thread.start()
    assert r.empty.wait(5)
    stop.set()
    thread.join(5)
    return died


@pytest.mark.parametrize('command', ['lmove', 'blmove', 'exists', 'lrem'])
def test_redis_going_away_neither_kills_the_worker_nor_loses_the_event(handled, command):
    r = Redis({'id': 'a'}, {'id': 'b'})
    r.failing[command] = 3
    assert run_until_empty(r) == []
    assert sorted(handled) == ['a', 'b']        # once each
    assert r.lists == {worker.QUEUE: [], worker.IN_PROGRESS: [], worker.DEAD: []}


def test_redis_going_away_after_the_email_sends_it_again_and_buries_nothing(handled):
    """The mark that says "sent" could not be saved: at least once, never the dead queue."""
    r = Redis({'id': 'a'})
    r.failing['set'] = 1
    assert run_until_empty(r) == []
    assert handled == ['a', 'a']
    assert r.lists == {worker.QUEUE: [], worker.IN_PROGRESS: [], worker.DEAD: []}


def test_an_event_that_makes_no_sense_goes_to_the_dead_queue(monkeypatch):
    def refuses(event):
        raise KeyError('data')
    monkeypatch.setattr(worker, 'handle', refuses)
    r = Redis({'id': 'a'})
    assert run_until_empty(r) == []
    assert [json.loads(raw)['id'] for raw in r.lists[worker.DEAD]] == ['a']
    assert r.lists[worker.IN_PROGRESS] == []
