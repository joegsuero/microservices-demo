"""The framework's gRPC door answers the same as HTTP, query by query.

The reference is the framework's fake: the real server in memory, reached by
the client through its real HTTP backend. Facing it, the same contract and
the same data served by `grpc_server` on a `MemoryStore`, with the protobuf
lock that sits next to the contract. This used to be this demo's prototype
(`grpc_bridge/`, ~940 lines); the framework ships it now, so it was deleted.
"""

from decimal import Decimal

import pytest
from remote_framework import contract_of
from remote_framework.backends.grpc_backend import GrpcBackend
from remote_framework.binding.protobuf import load_lock, to_proto
from remote_framework.client import client
from remote_framework.config import ServiceSettings
from remote_framework.exceptions import InvalidFilter, RemoteNotFound, RemoteValidationError
from remote_framework.grpc_server import grpc_server
from remote_framework.handler import MemoryStore
from remote_framework.testing import fake

from common import seed
from contracts import Catalog

SPEC = contract_of(Catalog)
SEED = {'Category': seed.CATEGORIES, 'Product': seed.PRODUCTS}


def _config(url, **others):
    return ServiceSettings('catalog', {'url': url, 'profile': 'dev', **others})


@pytest.fixture(scope='module')
def clients():
    with fake(Catalog, seed=SEED) as reference:
        stores = {name: MemoryStore(SPEC.resource(name), records)
                  for name, records in SEED.items()}
        server = grpc_server(Catalog, stores, '127.0.0.1:0', anonymous=True)
        # Only the URL changes: the grpc:// scheme chooses the backend.
        from remote_framework.client import backend_for
        grpc_ = client(Catalog, backend=backend_for(
            Catalog, config=_config(f'grpc://127.0.0.1:{server.port}')))
        assert isinstance(grpc_.backend, GrpcBackend)
        yield reference.client(), grpc_
        server.stop(0)


QUERIES = {
    'all (4 pages)': lambda c: c.Product.objects.all(),
    'exact': lambda c: c.Product.objects.filter(sku='HAMM-01'),
    'in': lambda c: c.Product.objects.filter(sku__in=['HAMM-01', 'PLUG-05', 'NO-SUCH']),
    'empty in': lambda c: c.Product.objects.filter(sku__in=[]),
    'decimal range': lambda c: c.Product.objects.filter(price__gte=Decimal('2.10'),
                                                        price__lt=Decimal('24.90')),
    'icontains': lambda c: c.Product.objects.filter(name__icontains='SCREW'),
    'boolean': lambda c: c.Product.objects.filter(active=False),
    'exclude': lambda c: c.Product.objects.exclude(category=2),
    'exclude in': lambda c: c.Product.objects.exclude(category__in=[1, 2]),
    'reverse order': lambda c: c.Product.objects.order_by('-price', 'name'),
    'slice': lambda c: c.Product.objects.order_by('name')[5:27],
    'reference': lambda c: c.Product.objects.filter(category=3),
    'another resource': lambda c: c.Category.objects.order_by('-name'),
}


@pytest.mark.parametrize('name', list(QUERIES))
def test_each_query_returns_the_same_over_grpc_as_over_http(clients, name):
    http, grpc_ = clients
    expected = [r.as_dict() for r in QUERIES[name](http)]
    got = [r.as_dict() for r in QUERIES[name](grpc_)]
    assert got == expected
    assert QUERIES[name](grpc_).count() == QUERIES[name](http).count()


def test_values_arrive_with_their_type(clients):
    _, grpc_ = clients
    hammer = grpc_.Product.get(1)
    assert hammer.price == Decimal('12.50') and isinstance(hammer.price, Decimal)
    assert hammer.tags == ['steel', 'basic']


def test_create_and_partial_update_respect_defaults_and_the_mask(clients):
    http, grpc_ = clients
    for c in (http, grpc_):
        new = c.Product.create(sku=f'NEWP-{id(c) % 97:02d}', name='new',
                               price=Decimal('1'), category=1)
        # active and tags were not sent: they take the contract's defaults.
        assert (new.active, new.tags) == (True, [])
        changed = c.Product.update(new.id, tags=[])
        assert changed.name == 'new' and changed.tags == []


def test_errors_are_the_same_exceptions(clients):
    http, grpc_ = clients
    for c in (http, grpc_):
        with pytest.raises(RemoteNotFound):
            c.Product.get(9999)
        with pytest.raises(RemoteValidationError) as error:
            c.Product.create(sku='NOPR-01', name='no price', category=1)
        assert 'price' in error.value.error_dict
        # What the contract rules out never leaves, over any transport.
        with pytest.raises(RemoteValidationError) as error:
            c.Product.create(sku='x', name='bad', price=Decimal('-1'), category=1)
        assert error.value.status_code is None
        assert set(error.value.error_dict) == {'sku', 'price'}
        with pytest.raises(InvalidFilter):        # before leaving, on both
            list(c.Product.objects.filter(price=Decimal('1')))


def test_the_proto_comes_from_the_contract_and_the_versioned_lock():
    lock = load_lock(Catalog)            # contracts/catalog.v1.lock.json
    assert to_proto(Catalog, lock) == to_proto(Catalog, lock)
    assert 'rpc ListProduct(ListProductRequest) returns (ProductPage);' in \
        to_proto(Catalog, lock)


@pytest.mark.parametrize('profile, url, reason', [
    ('public', 'grpc://10.0.0.7:9', 'plaintext gRPC'),   # no TLS, no plaintext channel
    ('internal', 'grpc://10.0.0.7:9', 'identity'),       # no identity, no channel
])
def test_the_grpc_backend_applies_the_security_profile_before_opening_the_channel(
        profile, url, reason):
    from remote_framework.exceptions import SecurityError
    with pytest.raises(SecurityError, match=reason):
        GrpcBackend(Catalog, config=_config(url, profile=profile))


def test_under_internal_the_signature_is_identity_and_loopback_is_refused():
    # H-21: signing is enough as identity; and the HTTP target validator
    # applies to gRPC too, on the first call just as over HTTP.
    from remote_framework.exceptions import SecurityError
    signed = {'profile': 'internal', 'signing_key': 'k', 'signing_key_id': 't'}
    for target in ('grpc://127.0.0.1:9001', 'grpc://169.254.169.254:80'):
        remote = client(Catalog, backend=GrpcBackend(Catalog, config=_config(target, **signed)))
        with pytest.raises(SecurityError, match='blocked'):
            remote.Product.get(1)
    GrpcBackend(Catalog, config=_config('grpc://10.0.0.7:9001', **signed)).close()
