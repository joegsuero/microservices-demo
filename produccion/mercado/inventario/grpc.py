"""Inventario por gRPC: el proceso que llama pedidos.

    python -m mercado.inventario.grpc

Un proceso aparte de la puerta HTTP, sobre la misma tabla: se escala y se
reinicia por separado.
"""

from __future__ import annotations

import logging
import os
import signal
import threading

from remote_framework.grpc_server import grpc_server
from remote_framework.serving import signed

from mercado.comun.configuracion import configurar
from mercado.contratos import Inventario

from .dominio import ACCIONES, HOOKS, store

logger = logging.getLogger('inventario.grpc')


def main() -> None:
    configurar('inventario')
    direccion = f'0.0.0.0:{os.environ.get("MERCADO_PUERTO_GRPC", "9000")}'
    servidor = grpc_server(Inventario, {'Existencia': store()}, direccion,
                           authenticate=signed(), actions=ACCIONES, hooks=HOOKS)
    parar = threading.Event()
    for senal in (signal.SIGTERM, signal.SIGINT):
        signal.signal(senal, lambda *_: parar.set())
    logger.info('gRPC escuchando', extra={'datos': {'direccion': direccion}})
    parar.wait()
    # Las llamadas en curso tienen 10 s para terminar; las nuevas se rechazan.
    logger.info('parando gRPC')
    servidor.stop(10).wait()


if __name__ == '__main__':
    main()
