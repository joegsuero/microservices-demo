"""Quién es quién en la tienda: puertos, quién llama a quién y con qué clave.

Todo sale del entorno, con valores por defecto para correr en una sola
máquina:

    TIENDA_HOST_<SERVICIO>        host del servicio (127.0.0.1)
    TIENDA_TRANSPORTE             http | grpc, para todos los destinos (http)
    TIENDA_TRANSPORTE_<SERVICIO>  lo mismo para un destino concreto
    TIENDA_PERFIL                 perfil de seguridad del framework (dev)
    TIENDA_SECRETO                secreto maestro de la demo

**Claves.** Una por par llamante -> destino, como pide el framework ("una
clave de firma pertenece a exactamente un par de servicios"). En la demo se
derivan de un secreto maestro con HMAC para no repartir nueve ficheros; en
producción cada una sería un secreto propio (`EnvSecret`, `VaultSecret`).
"""

import hashlib
import hmac
import os

PUERTOS = {
    'tienda': {'http': 8000},
    'catalogo': {'http': 8001, 'grpc': 9001},
    'inventario': {'http': 8002, 'grpc': 9002},
    'pedidos': {'http': 8003, 'grpc': 9003},
}

#: Quién puede llamar a quién. El servidor solo conoce las claves de estos.
LLAMANTES = {
    'catalogo': ('pedidos', 'tienda'),
    'inventario': ('catalogo', 'pedidos', 'tienda'),
    'pedidos': ('tienda',),
}


def _env(nombre, defecto=None):
    return os.environ.get(nombre, defecto)


def host(servicio):
    return _env(f'TIENDA_HOST_{servicio.upper()}', '127.0.0.1')


def puerto(servicio, protocolo='http'):
    return int(_env(f'TIENDA_PUERTO_{protocolo.upper()}_{servicio.upper()}',
                    PUERTOS[servicio][protocolo]))


def transporte(destino):
    valor = _env(f'TIENDA_TRANSPORTE_{destino.upper()}', _env('TIENDA_TRANSPORTE', 'http'))
    if valor not in ('http', 'grpc'):
        raise ValueError(f'TIENDA_TRANSPORTE para {destino}: http o grpc, no {valor!r}')
    return valor


def perfil():
    return _env('TIENDA_PERFIL', 'dev')


def clave(llamante, destino):
    secreto = _env('TIENDA_SECRETO', 'secreto-de-demo-no-usar-en-produccion').encode()
    return hmac.new(secreto, f'{llamante}->{destino}'.encode(), hashlib.sha256).hexdigest()


def claves_entrantes(destino):
    """`{key id: secreto}` que acepta `destino`: el key id es el llamante."""
    return {llamante: clave(llamante, destino) for llamante in LLAMANTES[destino]}


def url_http(destino):
    return f'http://{host(destino)}:{puerto(destino)}/api'


def url(destino):
    """Por donde se llama a `destino`: el esquema elige el transporte del cliente."""
    if transporte(destino) == 'grpc':
        return f'grpc://{host(destino)}:{puerto(destino, "grpc")}'
    return url_http(destino)


def servicios_remotos(llamante, destinos):
    """La sección `REMOTE_SERVICES` de `llamante`: una entrada por destino."""
    return {
        destino: {
            'url': url(destino),
            'profile': perfil(),
            'signing_key': clave(llamante, destino),
            'signing_key_id': llamante,
            'timeout': 5,
            'max_retries': 2,
            'retry_backoff': 0.05,
            # Corto para la demo: tras una caída, el circuito se vuelve a
            # probar a los 3 s y no a los 30 por defecto.
            'circuit_reset_timeout': 3,
        }
        for destino in destinos
    }
