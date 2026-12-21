"""Starts (and stops) the whole shop on this machine.

    python shop.py                          # HTTP between services
    python shop.py --transport grpc         # gRPC between services
    python shop.py --transport inventory=grpc   # mixed, per target

Every service always serves both ways (HTTP on 800x, gRPC on 900x);
`--transport` decides how they call *each other*. Ctrl-C stops everything.
The tests use it too (`Mesh`).
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))

SERVICES = {
    # name: (module, HTTP port)
    'inventory': ('services.inventory_fastapi.app', 8002),
    'catalog': ('services.catalog_django.server', 8001),
    'orders': ('services.orders_flask.app', 8003),
    'shop': ('services.shop_bff.app', 8000),
}


class Mesh:
    """The four processes, with a shared environment."""

    def __init__(self, transport='http', data=None, logs=None, env=None):
        self.data = data or tempfile.mkdtemp(prefix='shop-')
        self.logs = logs or self.data
        self.env = dict(os.environ, SHOP_DATA=self.data, PYTHONUNBUFFERED='1',
                        **(env or {}))
        self.env.pop('SHOP_TRANSPORT', None)
        for part in transport.split(','):
            if '=' in part:
                target, value = part.split('=')
                self.env[f'SHOP_TRANSPORT_{target.upper()}'] = value
            else:
                self.env['SHOP_TRANSPORT'] = part
        self.processes = {}

    def start(self, name, wait=True):
        module, port = SERVICES[name]
        output = open(os.path.join(self.logs, f'{name}.log'), 'ab')
        self.processes[name] = subprocess.Popen(
            [sys.executable, '-m', module], cwd=ROOT, env=self.env,
            stdout=output, stderr=subprocess.STDOUT)
        if wait:
            self.wait(name, port)

    def wait(self, name, port, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.processes[name].poll() is not None:
                raise RuntimeError(f'{name} exited while starting; see '
                                   f'{self.logs}/{name}.log')
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=1):
                    return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError(f'{name} did not answer within {timeout}s')

    def stop(self, name):
        process = self.processes.pop(name, None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()

    def __enter__(self):
        try:
            for name in SERVICES:
                self.start(name)
        except Exception:
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc):
        for name in reversed(list(self.processes)):
            self.stop(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--transport', default='http')
    parser.add_argument('--data', default=os.path.join(ROOT, '.data'))
    options = parser.parse_args()
    os.makedirs(options.data, exist_ok=True)
    with Mesh(options.transport, data=options.data) as mesh:
        with urllib.request.urlopen('http://127.0.0.1:8000/health') as response:
            print(json.dumps(json.load(response), indent=2, ensure_ascii=False))
        print(f'Shop at http://127.0.0.1:8000  (logs in {mesh.logs}).')
        print('Ctrl-C to stop.')
        try:
            while all(p.poll() is None for p in mesh.processes.values()):
                time.sleep(1)
            print('A service exited; stopping everything.')
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
