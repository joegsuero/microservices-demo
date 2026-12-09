"""Pedidos: Flask + SQLAlchemy. Orquesta catálogo (Django) e inventario (FastAPI).

    python -m services.pedidos_flask.app

Crear un pedido es un hook de alta (`al_crear`):

1. pedir el producto al catálogo (precio, SKU, si está activo);
2. reservar las unidades en el inventario (acción `reservar`, con clave de
   idempotencia);
3. guardar el pedido; si eso falla, liberar la reserva (compensación, tras el
   `yield` del hook).

Cancelar (acción `cancelar`, idempotente) libera la reserva.

El contrato `Pedidos` se sirve con la puerta WSGI del framework bajo `/api`,
junto a rutas propias de Flask; y por gRPC con `grpc_server` del framework.
"""

import logging
import os
import threading
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from flask import Flask, jsonify
from remote_framework import configure
from remote_framework.client import client
from remote_framework.exceptions import RemoteNotFound
from remote_framework.handler import InvalidInput
from remote_framework.serving import signed
from remote_framework.sqlalchemy_store import SQLAlchemyStore
from remote_framework.wsgi import wsgi_app
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from comun import topologia
from contratos import Catalogo, Inventario, Pedidos

logger = logging.getLogger('pedidos')

CLAVES = topologia.claves_entrantes('pedidos')
configure(REMOTE_MODEL_SECURITY_PROFILE=topologia.perfil(),
          REMOTE_MODEL_SIGNING_KEYS=CLAVES,
          REMOTE_MODEL_DEADLINE=10,
          REMOTE_SERVICES=topologia.servicios_remotos('pedidos', ['catalogo', 'inventario']))


# --- los clientes de los otros servicios ------------------------------------------

_clientes = {}
_cerrojo = threading.Lock()


def cliente(contrato):
    """Uno por servicio y proceso: cada backend tiene su pool de conexiones."""
    with _cerrojo:
        if contrato not in _clientes:
            _clientes[contrato] = client(contrato)
        return _clientes[contrato]


# --- el almacenamiento -------------------------------------------------------------

metadata = sa.MetaData()
pedidos = sa.Table(
    'pedidos', metadata,
    sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
    sa.Column('cliente', sa.String(80), nullable=False),
    sa.Column('producto', sa.Integer, nullable=False),
    sa.Column('cantidad', sa.Integer, nullable=False),
    sa.Column('sku', sa.String(32), nullable=False),
    sa.Column('precio_unitario', sa.Numeric(10, 2), nullable=False),
    sa.Column('total', sa.Numeric(12, 2), nullable=False),
    sa.Column('estado', sa.String(12), nullable=False),
    sa.Column('motivo_cancelacion', sa.String(200), nullable=False),
    sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
)


def al_crear(valores):
    """El alta de un pedido, entre la validación del contrato y la tabla (hook).

    Lo que antes era un `SQLAlchemyStore` con `create` sobrescrito (H-06), un
    bucle de reintentos ante el 409 del inventario (H-09) y una traducción de
    cada error remoto a mano (H-18). El contrato ya rechazó una cantidad que no
    es positiva (H-08), y los errores de catálogo o inventario que no se
    capturan aquí se responden solos: su 400 campo a campo, 503 si no responde.
    """
    try:
        producto = cliente(Catalogo).Producto.get(valores['producto'])
    except RemoteNotFound:
        raise InvalidInput({'producto': [f'el producto {valores["producto"]} no existe']})
    if not producto.activo:
        raise InvalidInput({'producto': [f'{producto.nombre} está descatalogado']})

    # Una clave por alta: si la respuesta de la reserva se pierde, el cliente
    # la reintenta y el inventario contesta la misma reserva sin repetirla
    # (H-11, ADR-028 del framework).
    clave = f'pedido-{uuid.uuid4().hex}'
    cliente(Inventario).Existencia.reservar(producto.sku, cantidad=valores['cantidad'],
                                            idempotency_key=clave)
    try:
        yield dict(valores, sku=producto.sku, precio_unitario=producto.precio,
                   total=producto.precio * valores['cantidad'],
                   creado=datetime.now(timezone.utc))
    except Exception:
        # No se guardó el pedido: la reserva se devuelve (compensación).
        logger.exception('No se guardó el pedido; se libera la reserva')
        cliente(Inventario).Existencia.liberar(producto.sku, cantidad=valores['cantidad'],
                                               idempotency_key=f'{clave}-liberar')
        raise


def cancelar(registro, motivo=''):
    if registro['estado'] == 'cancelado':
        return None         # idempotente: cancelar dos veces no libera dos veces
    # Una clave por pedido: dos cancelaciones a la vez liberan una sola vez.
    cliente(Inventario).Existencia.liberar(registro['sku'], cantidad=registro['cantidad'],
                                           idempotency_key=f'cancelar-{registro["id"]}')
    return {'estado': 'cancelado', 'motivo_cancelacion': motivo[:200]}


def _motor():
    datos = os.environ.get('TIENDA_DATOS', '.datos')
    os.makedirs(datos, exist_ok=True)
    motor = sa.create_engine(f'sqlite:///{datos}/pedidos.sqlite3',
                             connect_args={'check_same_thread': False, 'timeout': 15})
    metadata.create_all(motor)
    return motor


motor = _motor()
store = SQLAlchemyStore(Pedidos.Pedido, pedidos, motor)
ACCIONES = {'Pedido': {'cancelar': cancelar}}
HOOKS = {'Pedido': {'create': al_crear}}


# --- la app Flask ------------------------------------------------------------------

app = Flask(__name__)


@app.get('/salud')
def salud():
    with motor.connect() as conexion:
        total = conexion.execute(sa.select(sa.func.count()).select_from(pedidos)).scalar_one()
    return jsonify(servicio='pedidos', framework='flask', pedidos=total)


app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {
    '/api': wsgi_app(Pedidos, {'Pedido': store}, authenticate=signed(keys=CLAVES),
                     actions=ACCIONES, hooks=HOOKS),
})


def arrancar_grpc():
    from remote_framework.grpc_server import grpc_server
    return grpc_server(Pedidos, {'Pedido': store},
                       f'0.0.0.0:{topologia.puerto("pedidos", "grpc")}',
                       authenticate=signed(keys=CLAVES), actions=ACCIONES, hooks=HOOKS)


if __name__ == '__main__':
    grpc_servidor = arrancar_grpc() if os.environ.get('TIENDA_SIN_GRPC') != '1' else None
    try:
        app.run(host='0.0.0.0', port=topologia.puerto('pedidos'), threaded=True)
    finally:
        if grpc_servidor is not None:
            grpc_servidor.stop(1)
