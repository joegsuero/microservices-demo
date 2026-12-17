"""El relevo de la bandeja de salida: publica en Redis los eventos que pedidos guardó.

    python -m mercado.pedidos.relevo

Varias réplicas pueden correr a la vez: `FOR UPDATE SKIP LOCKED` reparte
las filas. Si Redis no está, los eventos esperan en la tabla.

Cada minuto, además, concilia: reembolsa los cobros que quedaron
autorizados sin pedido (un alta que falló mientras pagos aún trabajaba).
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time

import redis

from mercado.comun import bd, registro

from .dominio import conciliar_cobros, publicar_pendientes

logger = logging.getLogger('pedidos.relevo')
COLA = 'mercado:eventos'
CADA_S = float(os.environ.get('MERCADO_CONCILIACION_S', '60'))
EDAD_S = float(os.environ.get('MERCADO_CONCILIACION_EDAD_S', '120'))


def _conciliar() -> None:
    # Los clientes de pedidos son los de su app Flask (RemoteFramework):
    # fuera de una petición hace falta su contexto.
    from .app import app
    with app.app_context(), bd.motor().connect() as conexion:
        n = conciliar_cobros(conexion, segundos=EDAD_S)
    if n:
        logger.warning('cobros huérfanos reembolsados', extra={'datos': {'n': n}})


def main() -> None:
    registro.configurar('pedidos-relevo')
    proxima_conciliacion = 0.0
    with open(os.environ['MERCADO_REDIS_URL_FICHERO'], encoding='utf-8') as f:
        cliente = redis.Redis.from_url(f.read().strip(), socket_timeout=2)
    parar = threading.Event()
    for senal in (signal.SIGTERM, signal.SIGINT):
        signal.signal(senal, lambda *_: parar.set())
    logger.info('relevo en marcha')
    while not parar.is_set():
        if time.monotonic() >= proxima_conciliacion:
            proxima_conciliacion = time.monotonic() + CADA_S
            try:
                _conciliar()
            except Exception:
                logger.exception('la conciliación falló; se reintenta en un minuto')
        try:
            with bd.motor().begin() as conexion:
                n = publicar_pendientes(conexion, lambda e: cliente.lpush(COLA, e))
            if n:
                logger.info('eventos publicados', extra={'datos': {'n': n}})
                continue
        except Exception:
            logger.exception('no se pudo publicar; se reintenta')
        parar.wait(1.0)


if __name__ == '__main__':
    main()
