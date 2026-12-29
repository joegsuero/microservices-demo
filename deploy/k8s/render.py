# ruff: noqa: E501
"""Generates base/services.yaml from who calls whom, as production/scripts/compose.py does for compose.

    python deploy/k8s/render.py            # writes the file
    python deploy/k8s/render.py --check    # fails if the file is not what this would write

    python deploy/k8s/render.py --secrets  # the Secrets, from production/secrets/, to stdout

Each service gets a Secret of its own, with its database password and the signing keys of its
pairs and nothing else, mounted in /run/secrets as compose does.
"""

from __future__ import annotations

import base64
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PRODUCTION = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'production')
sys.path.insert(0, os.path.join(PRODUCTION, 'scripts'))

from compose import MIGRATE, signing_keys  # noqa: E402
from make_secrets import DATABASES  # noqa: E402

OUTPUT = os.path.join(HERE, 'base', 'services.yaml')
IMAGE = 'marketplace:local'
GUNICORN = 'gunicorn {} -b 0.0.0.0:8000 -w {} --threads {} --access-logfile - --graceful-timeout 20 --no-control-socket'
UVICORN = 'uvicorn {} --host 0.0.0.0 --port 8000 --workers {}'

#: name -> config, command, port, path that says it is ready, database, memory asked for (Mi), extra env
SERVICES = {
    'accounts': {'command': GUNICORN.format('marketplace.accounts.wsgi:application', 3, 1), 'port': 8000,
                 'ready': '/api/_ready', 'memory': 320, 'env': {'DJANGO_ALLOWED_HOSTS': 'accounts,localhost'}},
    'catalog': {'command': UVICORN.format('marketplace.catalog.app:app', 2), 'port': 8000,
                'ready': '/api/_ready', 'memory': 256},
    'inventory': {'command': UVICORN.format('marketplace.inventory.asgi:app', 2), 'port': 8000,
                  'ready': '/_ready', 'memory': 256},
    'inventory-grpc': {'config': 'inventory', 'command': 'python -m marketplace.inventory.grpc', 'port': 9000, 'memory': 128},
    'payments': {'command': GUNICORN.format('marketplace.payments.app:app', 2, 1), 'port': 8000,
                 'ready': '/api/_ready', 'memory': 256, 'env': {'PAYMENTS_LIMIT': '50000'}},
    'orders': {'command': GUNICORN.format('marketplace.orders.app:app', 3, 4), 'port': 8000,
               'ready': '/api/_ready', 'memory': 384},
    'relay': {'config': 'orders', 'memory': 128,
              'command': 'remote relay marketplace.orders.domain:outbox --app marketplace.orders.events:start'},
    'reconciler': {'config': 'orders', 'command': 'python -m marketplace.orders.reconcile', 'memory': 128,
                   'env': {'MARKETPLACE_RECONCILE_EVERY_S': '15', 'MARKETPLACE_RECONCILE_AGE_S': '20'}},
    'notifications': {'command': 'python -m marketplace.notifications.worker', 'memory': 128, 'database': None,
                      'env': {'MARKETPLACE_SMTP': 'mailpit:1025'}},
    'gateway': {'command': UVICORN.format('marketplace.gateway.app:app', 4) + ' --proxy-headers', 'port': 8000,
                'ready': '/health/live', 'memory': 448, 'database': None,
                'env': {'MARKETPLACE_JWT_SECRET_FILE': '/run/secrets/jwt-gateway'}},
}


def config(name: str) -> str:
    return SERVICES[name].get('config', name)


def database(name: str) -> str | None:
    return SERVICES[name].get('database', config(name))


def secrets_of(name: str) -> list[str]:
    """The files a service finds in /run/secrets."""
    files = ['redis-url']
    if database(name):
        files.append(f'db-{database(name)}')
    if name != 'relay':   # it calls no service, and none calls it
        files += signing_keys(config(name))
    if name == 'accounts':
        files.append('django-accounts')
    if name == 'gateway':
        files.append('jwt-gateway')
    return sorted(files)


#: The Secrets that are not of a service of ours.
OTHER_SECRETS = {
    'redis': ['redis-password'],
    'db-admin': ['db-admin'],
    'databases': ['db-admin', *(f'db-{d}' for d in DATABASES)],
}


def env(name: str) -> list[tuple[str, str]]:
    values = {'MARKETPLACE_CONFIG': f'/app/config/{config(name)}.toml', 'OTEL_SERVICE_NAME': name,
              'MARKETPLACE_REDIS_URL_FILE': '/run/secrets/redis-url'}
    if d := database(name):
        values |= {'MARKETPLACE_DB_HOST': 'postgres', 'MARKETPLACE_DB_NAME': d, 'MARKETPLACE_DB_USER': d,
                   'MARKETPLACE_DB_PASSWORD_FILE': f'/run/secrets/db-{d}'}
    if name == 'accounts':
        values['DJANGO_SECRET_KEY_FILE'] = '/run/secrets/django-accounts'
    return list((values | SERVICES[name].get('env', {})).items())


def words(command: str) -> str:
    return json.dumps(command.split())


def container(name: str, command: str, label: str, indent: int, probes: str = '') -> str:
    memory = SERVICES[name]['memory']
    text = f'''\
- name: {label}
  image: {IMAGE}
  imagePullPolicy: IfNotPresent
  command: {words(command)}
  envFrom:
    - configMapRef: {{name: marketplace}}
  env:
''' + ''.join(f'    - {{name: {k}, value: {json.dumps(v)}}}\n' for k, v in env(name)) + probes + f'''\
  resources:
    requests: {{cpu: 50m, memory: {memory}Mi}}
    limits: {{memory: {memory * 2}Mi}}
  securityContext:
    allowPrivilegeEscalation: false
    readOnlyRootFilesystem: true
    capabilities: {{drop: [ALL]}}
  volumeMounts:
    - {{name: secrets, mountPath: /run/secrets, readOnly: true}}
    - {{name: tmp, mountPath: /tmp}}
'''
    return ''.join(' ' * indent + line + '\n' for line in text.splitlines())


def pod(name: str, indent: int) -> str:
    """What every pod of ours has: no root, no Kubernetes token, its own Secret."""
    text = f'''\
automountServiceAccountToken: false
enableServiceLinks: false
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  seccompProfile: {{type: RuntimeDefault}}
volumes:
  - name: secrets
    secret: {{secretName: {name}}}
  - name: tmp
    emptyDir: {{}}
'''
    return ''.join(' ' * indent + line + '\n' for line in text.splitlines())


def probes(name: str) -> str:
    """Ready asks the service, which looks at its table and at Redis. Alive only looks at the
    port: with Redis down, restarting every service would fix nothing. And the gateway is ready
    when it is alive, as in compose: without Redis it still answers, with a 503 that says why."""
    spec = SERVICES[name]
    if 'port' not in spec:
        return ''
    port = spec['port']
    if path := spec.get('ready'):
        # The Host is for Django, which refuses the pod's address.
        ready = f'httpGet: {{path: {path}, port: {port}, httpHeaders: [{{name: Host, value: localhost}}]}}'
    else:
        ready = f'tcpSocket: {{port: {port}}}'
    return f'''\
  ports:
    - containerPort: {port}
  readinessProbe:
    {ready}
    periodSeconds: 3
    timeoutSeconds: 3
  livenessProbe:
    tcpSocket: {{port: {port}}}
    initialDelaySeconds: 20
    periodSeconds: 10
'''


WAIT = ('import time\nfrom marketplace.common import db\n'
        'while True:\n    try:\n        db.engine().connect().close()\n        break\n'
        '    except Exception as error:\n        print(type(error).__name__, flush=True)\n        time.sleep(2)\n')


def migration(name: str) -> str:
    wait = container(name, 'WAIT', 'database', 8).replace('["WAIT"]', json.dumps(['python', '-c', WAIT]))
    return f'''\
apiVersion: batch/v1
kind: Job
metadata:
  name: migrate-{name}
  labels: {{app: migrate-{name}, tier: job}}
spec:
  backoffLimit: 4
  template:
    metadata:
      labels: {{app: migrate-{name}, tier: job}}
    spec:
      restartPolicy: Never
{pod(name, 6)}      initContainers:
{wait}      containers:
{container(name, MIGRATE[name], 'migrate', 8)}'''


def deployment(name: str) -> str:
    text = f'''\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {name}
  labels: {{app: {name}, tier: app}}
spec:
  replicas: 1
  selector:
    matchLabels: {{app: {name}}}
  template:
    metadata:
      labels: {{app: {name}, tier: app}}
    spec:
      terminationGracePeriodSeconds: 25
{pod(name, 6)}      containers:
{container(name, SERVICES[name]['command'], name, 8, probes(name))}'''
    if port := SERVICES[name].get('port'):
        text += f'''\
---
apiVersion: v1
kind: Service
metadata:
  name: {name}
  labels: {{app: {name}, tier: app}}
spec:
  selector: {{app: {name}}}
  ports:
    - {{port: {port}, targetPort: {port}}}
'''
    return text


def manifests() -> str:
    parts = ['# Generated by deploy/k8s/render.py: change the script, not this file.\n'
             '# The migrations, once each, and then the services.\n']
    parts += [migration(name) for name in MIGRATE]
    parts += [deployment(name) for name in SERVICES]
    return parts[0] + '---\n'.join(parts[1:])


def secret(name: str, files: list[str]) -> dict:
    data = {}
    for file in files:
        with open(os.path.join(PRODUCTION, 'secrets', file), 'rb') as f:
            data[file] = base64.b64encode(f.read().strip()).decode()
    return {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': name}, 'data': data}


def main() -> None:
    if '--secrets' in sys.argv:
        everything = {name: secrets_of(name) for name in SERVICES} | OTHER_SECRETS
        print(json.dumps({'apiVersion': 'v1', 'kind': 'List',
                          'items': [secret(*item) for item in everything.items()]}))
        return
    text = manifests()
    if '--check' in sys.argv:
        with open(OUTPUT, encoding='utf-8') as f:
            if f.read() != text:
                sys.exit('base/services.yaml is out of date: python deploy/k8s/render.py')
        return
    with open(OUTPUT, 'w', encoding='utf-8') as f:
        f.write(text)


if __name__ == '__main__':
    main()
