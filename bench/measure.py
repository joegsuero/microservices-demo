"""Latencies: by hand vs framework over HTTP vs framework over gRPC, and the whole purchase.

    python bench/measure.py [--n 300]

Starts the mesh (everything on this machine, loopback), measures from this
process and writes `bench/RESULTS.md`. They are numbers from one machine and
one run: good for comparing with each other, not as absolute figures.
"""

import argparse
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import requests  # noqa: E402
from remote_framework import configure  # noqa: E402

from common import topology  # noqa: E402

configure(REMOTE_MODEL_SECURITY_PROFILE='dev',
          REMOTE_SERVICES=topology.remote_services('shop', ['catalog', 'inventory']))

from common.connection import connect  # noqa: E402
from contracts import Catalog, Inventory  # noqa: E402
from manual import manual_client as by_hand  # noqa: E402
from shop import Mesh  # noqa: E402


def measure(function, n, warmup=20):
    for _ in range(warmup):
        function()
    times = []
    for _ in range(n):
        start = time.perf_counter()
        function()
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    return statistics.median(times), times[int(len(times) * 0.95) - 1]


def clients():
    manual = {n: by_hand.Service(topology.http_url(n), topology.key('shop', n), 'shop')
              for n in ('catalog', 'inventory')}
    output = {'by hand (requests)': manual}
    for transport in ('http', 'grpc'):
        os.environ['SHOP_TRANSPORT'] = transport
        output[f'framework, {transport}'] = {'catalog': connect(Catalog),
                                             'inventory': connect(Inventory)}
    os.environ.pop('SHOP_TRANSPORT')
    return output


def operations(name, c):
    if name.startswith('by hand'):
        return {
            'get Product (Django)': lambda: by_hand.product(c['catalog'], 3),
            'list 50 Stock (FastAPI)': lambda: c['inventory'].call(
                'GET', '/v1/stocks/', {'quantity__gte': 0, 'limit': 50}),
            'action reserve+release (FastAPI)': lambda: (
                by_hand.reserve(c['inventory'], 'SCRW-40', 1),
                by_hand.release(c['inventory'], 'SCRW-40', 1)),
        }
    return {
        'get Product (Django)': lambda: c['catalog'].Product.get(3),
        'list 50 Stock (FastAPI)': lambda: list(
            c['inventory'].Stock.objects.filter(quantity__gte=0)[:50]),
        'action reserve+release (FastAPI)': lambda: (
            c['inventory'].Stock.reserve('SCRW-40', quantity=1),
            c['inventory'].Stock.release('SCRW-40', quantity=1)),
    }


def full_purchase(n):
    """POST /buy on the shop: shop -> orders -> catalog + inventory."""
    session = requests.Session()
    session.trust_env = False
    product = iter(range(8, 66))
    current = [next(product), 0]

    def one():
        if current[1] >= 90:
            current[:] = [next(product), 0]
        current[1] += 1
        r = session.post('http://127.0.0.1:8000/buy', timeout=10,
                         json={'customer': 'bench', 'lines': [{'product': current[0]}]})
        assert r.status_code == 201, r.text
    return measure(one, n, warmup=5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--n', type=int, default=300)
    n = parser.parse_args().n
    rows = []
    with Mesh('http') as _:
        for name, c in clients().items():
            for operation, function in operations(name, c).items():
                p50, p95 = measure(function, n)
                rows.append((operation, name, p50, p95))
                print(f'{operation:<36} {name:<18} p50 {p50:6.2f} ms  p95 {p95:6.2f} ms')
        p50, p95 = full_purchase(max(30, n // 5))
        rows.append(('full purchase (4 services)', 'mesh http', p50, p95))
        print(f'full purchase, mesh http: p50 {p50:.2f} ms  p95 {p95:.2f} ms')
    with Mesh('grpc') as _:
        p50, p95 = full_purchase(max(30, n // 5))
        rows.append(('full purchase (4 services)', 'mesh grpc', p50, p95))
        print(f'full purchase, mesh grpc: p50 {p50:.2f} ms  p95 {p95:.2f} ms')

    with open(os.path.join(ROOT, 'bench', 'RESULTS.md'), 'w', encoding='utf-8') as output:
        output.write('# Results of `bench/measure.py`\n\n')
        output.write(f'One run, n = {n} per row (the full purchase, '
                     f'{max(30, n // 5)}), all on loopback on the same machine. '
                     f'Python {sys.version.split()[0]}.\n\n')
        output.write('| Operation | Client | p50 (ms) | p95 (ms) |\n|:--|:--|--:|--:|\n')
        for operation, name, p50, p95 in rows:
            output.write(f'| {operation} | {name} | {p50:.2f} | {p95:.2f} |\n')


if __name__ == '__main__':
    main()
