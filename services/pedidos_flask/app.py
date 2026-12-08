"""Pedidos: Flask + SQLAlchemy. Orquesta catálogo (Django) e inventario (FastAPI).

    python -m services.pedidos_flask.app

Crear un pedido es:

1. pedir el producto al catálogo (precio, SKU, si está activo);
2. reservar las unidades en el inventario (acción `reservar`);
3. guardar el pedido; si eso falla, liberar la reserva (compensación).

Cancelar (acción `cancelar`, idempotente) libera la reserva.

El contrato `Pedidos` se sirve con la puerta WSGI del framework bajo `/api`,
junto a rutas propias de Flask; y por gRPC con el prototipo.
"""

import logging
import os
import threading
from datetime import datetime, timezone

import sqlalchemy as sa
from flask import Flask, jsonify
from remote_framework.exceptions import (
    RemoteConflict,
    RemoteConnectionError,
    RemoteNotFound,
    RemoteServerError,
    RemoteValidationError,
)
from remote_framework.handler import HandlerError, InvalidInput
from remote_framework.resilience import CircuitOpen
from remote_framework.serving import signed
from remote_framework.sqlalchemy_store import SQLAlchemyStore
from remote_framework.wsgi import wsgi_app
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from comun import topologia
from comun.ajustes import configurar
from comun.conexion import conectar
from contratos import Catalogo, Inventario, Pedidos

logger = logging.getLogger('pedidos')

CLAVES = topologia.claves_entrantes('pedidos')
configurar(REMOTE_MODEL_SECURITY_PROFILE=topologia.perfil(),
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
            _clientes[contrato] = conectar(contrato)
        return _clientes[contrato]


class NoDisponible(HandlerError):
    status = 503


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


def _reservar(sku, cantidad, intentos=3):
    inventario = cliente(Inventario)
    for intento in range(intentos):
        try:
            return inventario.Existencia.reservar(sku, cantidad=cantidad)
        except RemoteConflict:
            # Otro pedido reservó el mismo SKU a la vez (409 del inventario).
            if intento == intentos - 1:
                raise NoDisponible(f'el inventario de {sku} está muy disputado; reintenta')


class PedidoStore(SQLAlchemyStore):
    """El store del contrato, con la lógica de negocio del alta.

    El framework no tiene un sitio para "lo que pasa al crear" entre la
    validación del contrato y el almacenamiento: no hay hooks en el
    `ResourceHandler`. Así que va aquí, en `create`. HALLAZGOS.md, H-06.
    """

    def create(self, values):
        cantidad = values['cantidad']
        if cantidad <= 0:
            # El contrato no puede decir "mayor que cero" (H-08).
            raise InvalidInput({'cantidad': ['tiene que ser mayor que cero']})
        try:
            producto = cliente(Catalogo).Producto.get(values['producto'])
        except RemoteNotFound:
            raise InvalidInput({'producto': [f'el producto {values["producto"]} no existe']})
        except (RemoteConnectionError, RemoteServerError, CircuitOpen) as error:
            raise NoDisponible(f'el catálogo no responde: {type(error).__name__}')
        if not producto.activo:
            raise InvalidInput({'producto': [f'{producto.nombre} está descatalogado']})

        try:
            _reservar(producto.sku, cantidad)
        except RemoteValidationError as error:
            raise InvalidInput({'cantidad': error.messages})
        except (RemoteConnectionError, RemoteServerError, CircuitOpen) as error:
            raise NoDisponible(f'el inventario no responde: {type(error).__name__}')

        values = dict(values, sku=producto.sku, precio_unitario=producto.precio,
                      total=producto.precio * cantidad, estado='confirmado',
                      motivo_cancelacion='', creado=datetime.now(timezone.utc))
        try:
            return super().create(values)
        except Exception:
            logger.exception('No se guardó el pedido; se libera la reserva')
            cliente(Inventario).Existencia.liberar(producto.sku, cantidad=cantidad)
            raise


def cancelar(registro, motivo=''):
    if registro['estado'] == 'cancelado':
        return None         # idempotente: cancelar dos veces no libera dos veces
    try:
        cliente(Inventario).Existencia.liberar(registro['sku'], cantidad=registro['cantidad'])
    except (RemoteConnectionError, RemoteServerError, CircuitOpen) as error:
        raise NoDisponible(f'el inventario no responde: {type(error).__name__}')
    return {'estado': 'cancelado', 'motivo_cancelacion': motivo[:200]}


def _motor():
    datos = os.environ.get('TIENDA_DATOS', '.datos')
    os.makedirs(datos, exist_ok=True)
    motor = sa.create_engine(f'sqlite:///{datos}/pedidos.sqlite3',
                             connect_args={'check_same_thread': False, 'timeout': 15})
    metadata.create_all(motor)
    return motor


motor = _motor()
store = PedidoStore(Pedidos.Pedido, pedidos, motor)
ACCIONES = {'Pedido': {'cancelar': cancelar}}


# --- la app Flask ------------------------------------------------------------------

app = Flask(__name__)


@app.get('/salud')
def salud():
    with motor.connect() as conexion:
        total = conexion.execute(sa.select(sa.func.count()).select_from(pedidos)).scalar_one()
    return jsonify(servicio='pedidos', framework='flask', pedidos=total)


app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {
    '/api': wsgi_app(Pedidos, {'Pedido': store}, authenticate=signed(keys=CLAVES),
                     actions=ACCIONES),
})


def arrancar_grpc():
    from grpc_puente.servidor import servidor_grpc
    return servidor_grpc(Pedidos, {'Pedido': store},
                         f'0.0.0.0:{topologia.puerto("pedidos", "grpc")}',
                         authenticate=signed(keys=CLAVES), actions=ACCIONES)


if __name__ == '__main__':
    grpc_servidor = arrancar_grpc() if os.environ.get('TIENDA_SIN_GRPC') != '1' else None
    try:
        app.run(host='0.0.0.0', port=topologia.puerto('pedidos'), threaded=True)
    finally:
        if grpc_servidor is not None:
            grpc_servidor.stop(1)
