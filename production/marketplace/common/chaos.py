"""Faults injected at runtime, for the resilience tests of the running system.

A service reads `marketplace:chaos:<service>` from Redis (JSON) before a step
it wants to be able to break: `{"latency_ms": 1500, "failure": 0.3}`. Without
Redis or without the key, it does nothing. Never active in production: only
when `MARKETPLACE_CHAOS=1` is in the container's environment.
"""

from __future__ import annotations

import json
import os
import random
import time

_client = {}


def _redis():
    if 'r' not in _client:
        import redis
        with open(os.environ['MARKETPLACE_REDIS_URL_FILE'], encoding='utf-8') as f:
            _client['r'] = redis.Redis.from_url(f.read().strip(), socket_timeout=0.5)
    return _client['r']


def settings(service: str) -> dict:
    if os.environ.get('MARKETPLACE_CHAOS') != '1':
        return {}
    try:
        raw = _redis().get(f'marketplace:chaos:{service}')
    except Exception:
        return {}
    return json.loads(raw) if raw else {}


def maybe_fail(service: str, error: type[Exception] = RuntimeError) -> None:
    s = settings(service)
    if s.get('latency_ms'):
        time.sleep(s['latency_ms'] / 1000)
    if s.get('failure') and random.random() < s['failure']:
        raise error(f'fault injected in {service}')
