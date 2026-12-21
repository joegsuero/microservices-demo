"""Who is who in the shop: ports, who calls whom, and with which key.

Everything comes from the environment, with defaults for running on a single
machine:

    SHOP_HOST_<SERVICE>            host of the service (127.0.0.1)
    SHOP_PORT_<PROTO>_<SERVICE>    port of the service, PROTO is HTTP or GRPC
    SHOP_TRANSPORT                 http | grpc, for every target (http)
    SHOP_TRANSPORT_<SERVICE>       the same for one target
    SHOP_PROFILE                   the framework's security profile (dev)
    SHOP_SECRET                    the demo's master secret

**Keys.** One per caller -> target pair, as the framework requires ("a
signing key belongs to exactly one pair of services"). In the demo they are
derived from a master secret with HMAC so we don't hand out nine files; in
production each would be a secret of its own (`EnvSecret`, `VaultSecret`).
"""

import hashlib
import hmac
import os

PORTS = {
    'shop': {'http': 8000},
    'catalog': {'http': 8001, 'grpc': 9001},
    'inventory': {'http': 8002, 'grpc': 9002},
    'orders': {'http': 8003, 'grpc': 9003},
}

#: Who may call whom. A server only knows the keys of these callers.
CALLERS = {
    'catalog': ('orders', 'shop'),
    'inventory': ('catalog', 'orders', 'shop'),
    'orders': ('shop',),
}


def _env(name, default=None):
    return os.environ.get(name, default)


def host(service):
    return _env(f'SHOP_HOST_{service.upper()}', '127.0.0.1')


def port(service, protocol='http'):
    return int(_env(f'SHOP_PORT_{protocol.upper()}_{service.upper()}',
                    PORTS[service][protocol]))


def transport(target):
    value = _env(f'SHOP_TRANSPORT_{target.upper()}', _env('SHOP_TRANSPORT', 'http'))
    if value not in ('http', 'grpc'):
        raise ValueError(f'SHOP_TRANSPORT for {target}: http or grpc, not {value!r}')
    return value


def profile():
    return _env('SHOP_PROFILE', 'dev')


def key(caller, target):
    secret = _env('SHOP_SECRET', 'demo-secret-do-not-use-in-production').encode()
    return hmac.new(secret, f'{caller}->{target}'.encode(), hashlib.sha256).hexdigest()


def incoming_keys(target):
    """`{key id: secret}` that `target` accepts: the key id is the caller."""
    return {caller: key(caller, target) for caller in CALLERS[target]}


def http_url(target):
    return f'http://{host(target)}:{port(target)}/api'


def url(target):
    """Where `target` is called: the scheme chooses the client's transport."""
    if transport(target) == 'grpc':
        return f'grpc://{host(target)}:{port(target, "grpc")}'
    return http_url(target)


def remote_services(caller, targets):
    """The `REMOTE_SERVICES` section of `caller`: one entry per target."""
    return {
        target: {
            'url': url(target),
            'profile': profile(),
            'signing_key': key(caller, target),
            'signing_key_id': caller,
            'timeout': 5,
            'max_retries': 2,
            'retry_backoff': 0.05,
            # Short for the demo: after an outage, the circuit is tried
            # again after 3 s instead of the default 30.
            'circuit_reset_timeout': 3,
        }
        for target in targets
    }
