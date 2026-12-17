"""Pagos: la tabla de cobros y el proveedor externo (simulado)."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import sqlalchemy as sa
from remote_framework.handler import DependencyFailed, InvalidInput

from mercado.comun import caos

logger = logging.getLogger('pagos')

metadata = sa.MetaData()
cobros = sa.Table(
    'cobros', metadata,
    sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
    sa.Column('pedido', sa.String(64), nullable=False, index=True),
    sa.Column('cliente', sa.Integer, nullable=False, index=True),
    sa.Column('importe', sa.Numeric(12, 2), nullable=False),
    sa.Column('moneda', sa.String(3), nullable=False),
    sa.Column('estado', sa.String(12), nullable=False),
    sa.Column('autorizacion', sa.String(64), nullable=False),
    sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
)


class ProveedorCaido(Exception):
    pass


def _proveedor_autorizar(importe: Decimal) -> str:
    """La llamada a la pasarela de pago de verdad (Stripe, Azul, CardNet...), simulada."""
    caos.quizas_fallar('pagos', ProveedorCaido)
    if importe > Decimal(os.environ.get('PAGOS_LIMITE', '50000')):
        raise InvalidInput({'importe': ['la entidad emisora rechazó el cobro (límite excedido)']})
    return f'AUT-{uuid.uuid4().hex[:12].upper()}'


def al_crear(valores):
    try:
        autorizacion = _proveedor_autorizar(valores['importe'])
    except ProveedorCaido as error:
        # Un 503 para quien llama: no es un error suyo ni un 500 nuestro.
        raise DependencyFailed(503, 'la pasarela de pago no contesta') from error
    logger.info('cobro autorizado', extra={'datos': {'pedido': valores['pedido'],
                                                      'importe': str(valores['importe'])}})
    return dict(valores, autorizacion=autorizacion, creado=datetime.now(timezone.utc))


def reembolsar(registro):
    if registro['estado'] == 'reembolsado':
        return None
    caos.quizas_fallar('pagos-reembolso', ProveedorCaido)
    logger.info('cobro reembolsado', extra={'datos': {'cobro': registro['id']}})
    return {'estado': 'reembolsado'}


HOOKS = {'Cobro': {'create': al_crear}}
ACCIONES = {'Cobro': {'reembolsar': reembolsar}}
