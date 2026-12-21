"""Generates secrets/: one file per secret, for docker compose `secrets:`.

    python scripts/make_secrets.py            # creates the missing ones
    python scripts/make_secrets.py --rotate signing-orders-payments

In production there are no loose files: the orchestrator provides them
(Kubernetes secrets, Vault). The shape is the same: a file mounted in /run/secrets.
"""

from __future__ import annotations

import argparse
import os
import secrets

CALLS = {
    'gateway': ['accounts', 'catalog', 'inventory', 'orders'],
    'orders': ['accounts', 'catalog', 'inventory', 'payments'],
    'notifications': ['accounts', 'orders'],
}
DATABASES = ['accounts', 'catalog', 'inventory', 'payments', 'orders']
DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'secrets')


def names() -> dict[str, callable]:
    redis_password = _read('redis-password') or secrets.token_urlsafe(24)
    everything = {f'signing-{c}-{t}': lambda: secrets.token_hex(32)
                  for c, ts in CALLS.items() for t in ts}
    everything |= {f'db-{d}': lambda: secrets.token_urlsafe(24) for d in DATABASES}
    everything |= {
        'db-admin': lambda: secrets.token_urlsafe(24),
        'redis-password': lambda: redis_password,
        'redis-url': lambda: f'redis://:{redis_password}@redis:6379/0',
        'jwt-gateway': lambda: secrets.token_hex(32),
        'django-accounts': lambda: secrets.token_urlsafe(50),
    }
    return everything


def _read(name: str) -> str | None:
    path = os.path.join(DIR, name)
    return open(path).read().strip() if os.path.exists(path) else None


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument('--rotate', action='append', default=[])
    args = p.parse_args()
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    for name, generate in names().items():
        path = os.path.join(DIR, name)
        if os.path.exists(path) and name not in args.rotate:
            continue
        with open(path, 'w') as f:
            f.write(generate() + '\n')
        # Readable by the containers' user (uid 10001) through compose.
        os.chmod(path, 0o644)
        print('wrote', name)


if __name__ == '__main__':
    main()
