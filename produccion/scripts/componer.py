"""Genera docker-compose.yml a partir de quién llama a quién.

    python scripts/componer.py

El compose se escribe a mano casi siempre; aquí se genera porque los
secretos de firma (uno por par llamante -> destino) son muchos y repetirlos a
mano en cada servicio es la forma de montar uno equivocado.
"""

from __future__ import annotations

import os

from secretos import BASES, LLAMADAS, nombres

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def firmas(s: str) -> list[str]:
    salientes = [f'firma-{s}-{d}' for d in LLAMADAS.get(s, [])]
    entrantes = [f'firma-{c}-{s}' for c, ds in LLAMADAS.items() if s in ds]
    return salientes + entrantes


def lista(xs, sangria=6) -> str:
    return ''.join(f'{" " * sangria}- {x}\n' for x in xs)


def bd_env(s: str) -> str:
    return (f'      MERCADO_BD_HOST: postgres\n      MERCADO_BD_NOMBRE: {s}\n'
            f'      MERCADO_BD_USUARIO: {s}\n      MERCADO_BD_CLAVE_FICHERO: /run/secrets/bd-{s}\n')


COMUN_ENV = ('      MERCADO_REDIS_URL_FICHERO: /run/secrets/redis-url\n'
             '      OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4317\n'
             '      MERCADO_CAOS: ${MERCADO_CAOS:-0}\n')
DJANGO_ENV = '      DJANGO_SECRET_KEY_FICHERO: /run/secrets/django-cuentas\n'


def http_ok(url: str) -> str:
    codigo = (f"import urllib.request,sys; "
              f"sys.exit(urllib.request.urlopen('{url}', timeout=2).status != 200)")
    return f'["CMD", "python", "-c", "{codigo}"]'


def tcp(puerto: int) -> str:
    return (f'["CMD", "python", "-c", "import socket; '
            f"socket.create_connection(('127.0.0.1', {puerto}), 2)\"]")


def servicio(nombre, config, orden, secretos, env='', deps=(), salud=None, puertos=None):
    texto = (f'  {nombre}:\n    <<: *mercado\n    command: {orden}\n    environment:\n'
             f'      MERCADO_CONFIG: /app/config/{config}.toml\n'
             f'      OTEL_SERVICE_NAME: {nombre}\n{COMUN_ENV}{env}'
             f'    secrets:\n{lista(secretos)}')
    if puertos:
        texto += f'    ports: {puertos}\n'
    if salud:
        texto += f'    healthcheck:\n      test: {salud}\n      interval: 3s\n      retries: 40\n'
    if deps:
        texto += '    depends_on:\n' + ''.join(
            f'      {d}: {{condition: {c}}}\n' for d, c in deps)
    return texto + '\n'


CABECERA = '''\
# Mercado en una máquina: los 7 servicios, Postgres, Redis, Jaeger y Mailpit.
# Generado por scripts/componer.py: cambia el script, no este fichero.
#
#   python scripts/secretos.py && docker compose up -d --build
#   http://localhost:8080/docs       la API pública
#   http://localhost:16686           las trazas (Jaeger)
#   http://localhost:8025            los correos (Mailpit)
#
# Solo la pasarela y las consolas publican puertos, y solo en 127.0.0.1. Los
# servicios se llaman entre sí por la red interna con el perfil `internal`.

x-mercado: &mercado
  image: mercado:local
  build: .
  restart: unless-stopped
  networks: [interna]
  read_only: true
  tmpfs: [/tmp]
  stop_grace_period: 25s
  logging:
    driver: json-file
    options: {max-size: 10m, max-file: "3"}

services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: admin
      POSTGRES_PASSWORD_FILE: /run/secrets/bd-admin
    volumes:
      - pg:/var/lib/postgresql/data
      - ./infra/postgres-init.sh:/docker-entrypoint-initdb.d/10-mercado.sh:ro
    secrets:
'''

INFRA = '''\
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "admin"]
      interval: 2s
      retries: 30
    networks: [interna]

  redis:
    image: redis:7-alpine
    command: ["sh", "-c", "exec redis-server --requirepass \\"$$(cat /run/secrets/redis-clave)\\" --appendonly yes"]
    secrets: [redis-clave]
    volumes: [redis:/data]
    healthcheck:
      test: ["CMD", "sh", "-c", "redis-cli -a \\"$$(cat /run/secrets/redis-clave)\\" --no-auth-warning ping"]
      interval: 2s
      retries: 30
    networks: [interna]

  jaeger:
    image: jaegertracing/all-in-one:latest
    environment: {COLLECTOR_OTLP_ENABLED: "true"}
    ports: ["127.0.0.1:16686:16686"]
    networks: [interna]

  mailpit:
    image: axllent/mailpit:latest
    ports: ["127.0.0.1:8025:8025"]
    networks: [interna]

  # --- migraciones: una vez, antes que su servicio --------------------------------
'''

MIGRAR = {
    'cuentas': 'python -m mercado.cuentas.manage migrate --noinput',
    'catalogo': 'python -m mercado.catalogo.migrar',
    'inventario': 'python -m mercado.inventario.migrar',
    'pagos': 'python -m mercado.pagos.migrar',
    'pedidos': 'python -m mercado.pedidos.migrar',
}


def main() -> None:
    partes = [CABECERA, lista(['bd-admin'] + [f'bd-{b}' for b in BASES]), INFRA]
    for s, orden in MIGRAR.items():
        secretos = [f'bd-{s}', 'redis-url']
        env = bd_env(s)
        if s == 'cuentas':
            secretos += ['django-cuentas'] + firmas(s)
            env += DJANGO_ENV
        partes.append(
            f'  migrar-{s}:\n    <<: *mercado\n    restart: "no"\n    command: {orden}\n'
            f'    environment:\n      MERCADO_CONFIG: /app/config/{s}.toml\n{env}'
            f'    secrets:\n{lista(secretos)}'
            f'    depends_on:\n      postgres: {{condition: service_healthy}}\n\n')

    base = [('redis', 'service_healthy'), ('jaeger', 'service_started')]
    migrado = lambda s: [(f'migrar-{s}', 'service_completed_successfully')]  # noqa: E731
    sano = lambda *ss: [(s, 'service_healthy') for s in ss]  # noqa: E731
    gunicorn = ('gunicorn {} -b 0.0.0.0:8000 -w {} --threads {} --access-logfile - '
                '--graceful-timeout 20')
    uvicorn = 'uvicorn {} --host 0.0.0.0 --port 8000 --workers {}'
    partes.append('  # --- servicios ------------------------------------------------------------\n')
    partes += [
        servicio('cuentas', 'cuentas', gunicorn.format('mercado.cuentas.wsgi:application', 3, 1),
                 ['bd-cuentas', 'redis-url', 'django-cuentas'] + firmas('cuentas'),
                 bd_env('cuentas') + DJANGO_ENV
                 + '      DJANGO_ALLOWED_HOSTS: cuentas,localhost,127.0.0.1\n',
                 base + migrado('cuentas'), http_ok('http://127.0.0.1:8000/api/_ready')),
        servicio('catalogo', 'catalogo', uvicorn.format('mercado.catalogo.app:app', 2),
                 ['bd-catalogo', 'redis-url'] + firmas('catalogo'), bd_env('catalogo'),
                 base + migrado('catalogo'), http_ok('http://127.0.0.1:8000/api/_ready')),
        servicio('inventario', 'inventario', uvicorn.format('mercado.inventario.asgi:app', 2),
                 ['bd-inventario', 'redis-url'] + firmas('inventario'), bd_env('inventario'),
                 base + migrado('inventario'), http_ok('http://127.0.0.1:8000/_ready')),
        servicio('inventario-grpc', 'inventario', 'python -m mercado.inventario.grpc',
                 ['bd-inventario', 'redis-url'] + firmas('inventario'), bd_env('inventario'),
                 base + migrado('inventario'), tcp(9000)),
        servicio('pagos', 'pagos', gunicorn.format('mercado.pagos.app:app', 2, 1),
                 ['bd-pagos', 'redis-url'] + firmas('pagos'),
                 bd_env('pagos') + '      PAGOS_LIMITE: "50000"\n',
                 base + migrado('pagos'), http_ok('http://127.0.0.1:8000/api/_ready')),
        servicio('pedidos', 'pedidos', gunicorn.format('mercado.pedidos.app:app', 3, 4),
                 ['bd-pedidos', 'redis-url'] + firmas('pedidos'), bd_env('pedidos'),
                 base + migrado('pedidos') + sano('cuentas', 'catalogo', 'inventario-grpc',
                                                 'pagos'),
                 http_ok('http://127.0.0.1:8000/api/_ready')),
        servicio('relevo', 'pedidos', 'python -m mercado.pedidos.relevo',
                 ['bd-pedidos', 'redis-url'] + firmas('pedidos'),
                 bd_env('pedidos') + '      MERCADO_CONCILIACION_S: "15"\n'
                 '      MERCADO_CONCILIACION_EDAD_S: "20"\n',
                 base + migrado('pedidos')),
        servicio('notificaciones', 'notificaciones',
                 'python -m mercado.notificaciones.trabajador',
                 ['redis-url'] + firmas('notificaciones'), '      MERCADO_SMTP: mailpit:1025\n',
                 base + sano('pedidos', 'cuentas') + [('mailpit', 'service_started')]),
        servicio('pasarela', 'pasarela',
                 uvicorn.format('mercado.pasarela.app:app', 4) + ' --proxy-headers',
                 ['redis-url', 'jwt-pasarela'] + firmas('pasarela'),
                 '      MERCADO_JWT_SECRETO_FICHERO: /run/secrets/jwt-pasarela\n',
                 base + sano('pedidos', 'catalogo', 'inventario', 'cuentas'),
                 http_ok('http://127.0.0.1:8000/salud/vivo'), '["127.0.0.1:8080:8000"]'),
    ]
    partes.append('networks:\n  interna: {}\n\nvolumes:\n  pg: {}\n  redis: {}\n\nsecrets:\n')
    partes.append(''.join(f'  {s}: {{file: ./secretos/{s}}}\n' for s in sorted(nombres())))
    with open(os.path.join(RAIZ, 'docker-compose.yml'), 'w', encoding='utf-8') as f:
        f.write(''.join(partes))


if __name__ == '__main__':
    main()
