"""Pedidos: Flask + SQLAlchemy. Orquesta catálogo (Django) e inventario (FastAPI).

    python -m services.pedidos_flask.app

Crear un pedido es un hook de alta (`al_crear`):

1. pedir al catálogo los productos de todas las líneas, en una consulta
   (precio, SKU, si está activo);
2. reservar cada línea en el inventario (acción `reservar`, con una clave de
   idempotencia por línea); si una falla, liberar las ya reservadas;
3. guardar el pedido con su detalle cobrado; si eso falla, liberar todas
   (compensación, tras el `yield` del hook).

Cancelar (acción `cancelar`, idempotente) libera cada línea.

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
    # Las líneas, pedidas y cobradas, en JSON con su forma de red (ADR-030).
    sa.Column('lineas', sa.JSON, nullable=False),
    sa.Column('detalle', sa.JSON, nullable=False),
    sa.Column('total', sa.Numeric(12, 2), nullable=False),
    sa.Column('estado', sa.String(12), nullable=False),
    sa.Column('motivo_cancelacion', sa.String(200), nullable=False),
    sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
)


def al_crear(valores):
    """El alta de un pedido, entre la validación del contrato y la tabla (hook).

    Lo que antes era un `SQLAlchemyStore` con `create` sobrescrito (H-06), un
    bucle de reintentos ante el 409 del inventario (H-09) y una traducción de
    cada error remoto a mano (H-18). El contrato ya rechazó una línea con
    cantidad que no es positiva, nombrando cuál (H-08, H-05); los errores de
    catálogo o inventario que no se capturan aquí se responden solos: su 400
    campo a campo, 503 si no responde.
    """
    lineas = valores['lineas']
    if not lineas:
        raise InvalidInput({'lineas': ['un pedido tiene al menos una línea']})
    ids = [linea['producto'] for linea in lineas]
    repetidos = sorted({i for i in ids if ids.count(i) > 1})
    if repetidos:
        raise InvalidInput({'lineas': [f'el producto {i} está en más de una línea'
                                       for i in repetidos]})
    productos = {p.id: p for p in cliente(Catalogo).Producto.objects.filter(id__in=ids)}
    problemas = [f'línea {n}: el producto {i} no existe' if i not in productos else
                 f'línea {n}: {productos[i].nombre} está descatalogado'
                 for n, i in enumerate(ids, 1)
                 if i not in productos or not productos[i].activo]
    if problemas:
        raise InvalidInput({'lineas': problemas})

    # Una clave por alta y línea: si la respuesta de una reserva se pierde, el
    # cliente la reintenta y el inventario contesta la misma reserva sin
    # repetirla (H-11, ADR-028 del framework).
    clave = f'pedido-{uuid.uuid4().hex}'
    detalle = [{'producto': linea['producto'], 'sku': productos[linea['producto']].sku,
                'cantidad': linea['cantidad'],
                'precio_unitario': productos[linea['producto']].precio,
                'subtotal': productos[linea['producto']].precio * linea['cantidad']}
               for linea in lineas]
    reservadas = []
    try:
        for renglon in detalle:
            cliente(Inventario).Existencia.reservar(
                renglon['sku'], cantidad=renglon['cantidad'],
                idempotency_key=f'{clave}-{renglon["sku"]}')
            reservadas.append(renglon)
        yield dict(valores, detalle=detalle, total=sum(r['subtotal'] for r in detalle),
                   creado=datetime.now(timezone.utc))
    except Exception:
        # Sin pedido, ninguna reserva se queda: se devuelven las hechas
        # (compensación), y el error sigue su camino hasta quien compró.
        logger.info('Pedido no creado; se liberan %d línea(s) reservadas', len(reservadas))
        _liberar(reservadas, f'{clave}-liberar')
        raise


def _liberar(renglones, clave):
    for renglon in renglones:
        cliente(Inventario).Existencia.liberar(renglon['sku'], cantidad=renglon['cantidad'],
                                               idempotency_key=f'{clave}-{renglon["sku"]}')


def cancelar(registro, motivo=''):
    if registro['estado'] == 'cancelado':
        return None         # idempotente: cancelar dos veces no libera dos veces
    # Una clave por pedido y línea: dos cancelaciones a la vez liberan una vez.
    _liberar(registro['detalle'], f'cancelar-{registro["id"]}')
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
