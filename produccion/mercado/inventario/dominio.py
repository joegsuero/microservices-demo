"""Inventario: la tabla y las acciones, compartidas por la puerta gRPC y la ASGI."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from remote_framework.handler import InvalidInput

from mercado.comun import bd

metadata = sa.MetaData()
existencias = sa.Table(
    'existencias', metadata,
    sa.Column('sku', sa.String(32), primary_key=True),
    sa.Column('cantidad', sa.Integer, nullable=False),
    sa.Column('reservada', sa.Integer, nullable=False, server_default='0'),
    sa.Column('actualizado', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('cantidad >= 0', name='cantidad_no_negativa'),
    sa.CheckConstraint('reservada >= 0 AND reservada <= cantidad', name='reserva_valida'),
)


def _ahora():
    return datetime.now(timezone.utc)


# Las acciones devuelven valores absolutos calculados de lo que leyeron: el
# framework solo los escribe si el registro sigue como estaba (ADR-024), y si
# no, vuelve a leer y a decidir. No hace falta ningún bloqueo aquí.

def reservar(registro, cantidad, pedido):
    libre = registro['cantidad'] - registro['reservada']
    if cantidad > libre:
        raise InvalidInput({'cantidad': [f'solo quedan {libre} de {registro["sku"]}']})
    return {'reservada': registro['reservada'] + cantidad, 'actualizado': _ahora()}


def liberar(registro, cantidad, pedido):
    if cantidad > registro['reservada']:
        raise InvalidInput({'cantidad': [
            f'{registro["sku"]} tiene {registro["reservada"]} reservadas, no {cantidad}']})
    return {'reservada': registro['reservada'] - cantidad, 'actualizado': _ahora()}


def confirmar(registro, cantidad, pedido):
    """La reserva sale del almacén: baja lo reservado y lo que hay."""
    if cantidad > registro['reservada']:
        raise InvalidInput({'cantidad': [
            f'{registro["sku"]} tiene {registro["reservada"]} reservadas, no {cantidad}']})
    return {'reservada': registro['reservada'] - cantidad,
            'cantidad': registro['cantidad'] - cantidad, 'actualizado': _ahora()}


def al_crear(valores):
    return dict(valores, actualizado=_ahora())


def al_cambiar(registro, cambios):
    return dict(cambios, actualizado=_ahora())


ACCIONES = {'Existencia': {'reservar': reservar, 'liberar': liberar, 'confirmar': confirmar}}
HOOKS = {'Existencia': {'create': al_crear, 'update': al_cambiar}}


def store():
    from mercado.contratos import Inventario
    from remote_framework.sqlalchemy_store import SQLAlchemyStore
    return SQLAlchemyStore(Inventario.Existencia, existencias, bd.MotorPerezoso())
