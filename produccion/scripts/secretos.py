"""Genera secretos/: un fichero por secreto, para los `secrets:` de docker compose.

    python scripts/secretos.py            # crea los que falten
    python scripts/secretos.py --rotar firma-pedidos-pagos

En producción no hay ficheros sueltos: los pone el orquestador (secretos de
Kubernetes, Vault). La forma es la misma: un fichero montado en /run/secrets.
"""

from __future__ import annotations

import argparse
import os
import secrets

LLAMADAS = {
    'pasarela': ['cuentas', 'catalogo', 'inventario', 'pedidos'],
    'pedidos': ['cuentas', 'catalogo', 'inventario', 'pagos'],
    'notificaciones': ['cuentas', 'pedidos'],
}
BASES = ['cuentas', 'catalogo', 'inventario', 'pagos', 'pedidos']
DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'secretos')


def nombres() -> dict[str, callable]:
    redis_clave = _leer('redis-clave') or secrets.token_urlsafe(24)
    todos = {f'firma-{c}-{d}': lambda: secrets.token_hex(32)
             for c, ds in LLAMADAS.items() for d in ds}
    todos |= {f'bd-{b}': lambda: secrets.token_urlsafe(24) for b in BASES}
    todos |= {
        'bd-admin': lambda: secrets.token_urlsafe(24),
        'redis-clave': lambda: redis_clave,
        'redis-url': lambda: f'redis://:{redis_clave}@redis:6379/0',
        'jwt-pasarela': lambda: secrets.token_hex(32),
        'django-cuentas': lambda: secrets.token_urlsafe(50),
    }
    return todos


def _leer(nombre: str) -> str | None:
    ruta = os.path.join(DIR, nombre)
    return open(ruta).read().strip() if os.path.exists(ruta) else None


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument('--rotar', action='append', default=[])
    args = p.parse_args()
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    for nombre, generar in nombres().items():
        ruta = os.path.join(DIR, nombre)
        if os.path.exists(ruta) and nombre not in args.rotar:
            continue
        with open(ruta, 'w') as f:
            f.write(generar() + '\n')
        # Legible por el usuario de los contenedores (uid 10001) vía compose.
        os.chmod(ruta, 0o644)
        print('escrito', nombre)


if __name__ == '__main__':
    main()
