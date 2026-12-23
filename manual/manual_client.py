"""What orders and the shop do with other services, written by hand with `requests`.

It is the honest baseline: what a team would write without the framework to
talk to these same servers, with the *minimum* reasonable guarantees
(signature, timeout, retrying reads, pagination, per-field errors, types).
What it deliberately does NOT have, and the framework does, is at the end of
the file. It is compared in `tests/test_manual.py` (same result) and in
`bench/` (lines and latency).
"""

import base64
import hashlib
import hmac
import os
import random
import time
import uuid
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode, urlsplit

import requests


class RemoteError(Exception):
    def __init__(self, status, data):
        super().__init__(f'{status}: {data}')
        self.status, self.data = status, data


class NotFound(RemoteError):
    pass


class Invalid(RemoteError):
    pass


class Unavailable(RemoteError):
    pass


class Service:
    """A remote service: base URL, signing key and a session."""

    def __init__(self, url, key, key_id, timeout=5, retries=2):
        self.url = url.rstrip('/')
        self.key, self.key_id = key.encode(), key_id
        self.timeout, self.retries = timeout, retries
        self.session = requests.Session()
        self.session.trust_env = False

    def _signature(self, method, path, body):
        # Reimplementation of remote_framework.signing.canonical_request: if the
        # server changes the format, this breaks without anything warning you.
        stamp, nonce = int(time.time()), base64.urlsafe_b64encode(os.urandom(16)).rstrip(
            b'=').decode()
        canonical = '\n'.join(('remote-framework-v1', method, path, str(stamp), nonce,
                               hashlib.sha256(body).hexdigest())).encode()
        return {'X-Signature': 'v1=' + hmac.new(self.key, canonical, hashlib.sha256).hexdigest(),
                'X-Signature-Timestamp': str(stamp), 'X-Signature-Nonce': nonce,
                'X-Signature-Key-Id': self.key_id}

    def call(self, method, path, params=None, json=None, correlation=None):
        url = self.url + path
        if params:
            url += '?' + urlencode(params)
        body = b'' if json is None else requests.models.complexjson.dumps(json).encode()
        idempotent = method in ('GET', 'PUT', 'DELETE')
        for attempt in range(self.retries + 1):
            signed_path = urlsplit(url).path + ('?' + urlsplit(url).query if params else '')
            headers = self._signature(method, signed_path, body)
            headers['X-Correlation-Id'] = correlation or uuid.uuid4().hex
            if json is not None:
                headers['Content-Type'] = 'application/json'
            try:
                r = self.session.request(method, url, data=body or None, headers=headers,
                                         timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as error:
                if idempotent and attempt < self.retries:
                    time.sleep(random.uniform(0, 0.05 * 2 ** attempt))
                    continue
                raise Unavailable(None, str(error))
            if r.status_code >= 500 and idempotent and attempt < self.retries:
                time.sleep(random.uniform(0, 0.05 * 2 ** attempt))
                continue
            break
        data = r.json() if r.content else None
        if r.status_code == 404:
            raise NotFound(404, data)
        if r.status_code == 400:
            raise Invalid(400, data)
        if r.status_code >= 500:
            raise Unavailable(r.status_code, data)
        if r.status_code >= 400:
            raise RemoteError(r.status_code, data)
        return data

    def list_all(self, path, params, page_size=None):
        """Every page: growing offset until `count`."""
        results, offset = [], 0
        while True:
            page = dict(params, offset=offset)
            if page_size:
                page['limit'] = page_size
            data = self.call('GET', path, page)
            results += data['results']
            offset += len(data['results'])
            if not data['results'] or offset >= data['count']:
                return results


def _date(text):
    return None if text is None else datetime.fromisoformat(text.replace('Z', '+00:00'))


# --- catalog ----------------------------------------------------------------------

def product(catalog, product_id):
    p = catalog.call('GET', f'/v1/products/{product_id}/')
    p['price'] = Decimal(p['price'])
    return p


def active_products(catalog, name_contains=None, max_price=None):
    params = {'active': 'true', 'ordering': 'name'}
    if name_contains:
        params['name__icontains'] = name_contains
    if max_price is not None:
        params['price__lte'] = str(max_price)
    listing = catalog.list_all('/v1/products/', params)
    for p in listing:
        p['price'] = Decimal(p['price'])
    return listing


# --- inventory --------------------------------------------------------------------

def stock(inventory, skus):
    if not skus:
        return []
    # A comma in a SKU would break this. The framework sends such a member apart (H-17).
    listing = inventory.list_all('/v1/stocks/', {'sku__in': ','.join(skus)})
    for s in listing:
        s['updated'] = _date(s['updated'])
    return listing


def reserve(inventory, sku, quantity):
    # Non-idempotent POST: a timeout here leaves you unsure whether it reserved.
    s = inventory.call('POST', f'/v1/stocks/{sku}/reserve/', json={'quantity': quantity})
    s['updated'] = _date(s['updated'])
    return s


def release(inventory, sku, quantity):
    s = inventory.call('POST', f'/v1/stocks/{sku}/release/', json={'quantity': quantity})
    s['updated'] = _date(s['updated'])
    return s


# What this version does NOT do and the framework does, without one more line from the user:
# - validate against the contract before sending (a misspelled filter is a 400
#   in production, not an error where it was written);
# - circuit breaker, propagated deadline, trace (traceparent), tenant context;
# - check the target (SSRF), pin the resolved IP, mTLS/SPIFFE;
# - rotate the signing key without restarting; read secrets from Vault/AWS;
# - typed records (here they are dicts) and the types of *all* fields;
# - a fake for tests: testing this needs a server or HTTP mocks;
# - gRPC: switching transport means rewriting this whole file.
