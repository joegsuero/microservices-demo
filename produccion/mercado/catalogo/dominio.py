"""Catálogo: la tabla de productos."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa

metadata = sa.MetaData()
productos = sa.Table(
    'productos', metadata,
    sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
    sa.Column('sku', sa.String(32), nullable=False, unique=True),
    sa.Column('nombre', sa.String(120), nullable=False),
    sa.Column('descripcion', sa.String(2000), nullable=False, server_default=''),
    sa.Column('categoria', sa.String(20), nullable=False),
    sa.Column('precio', sa.Numeric(12, 2), nullable=False),
    sa.Column('moneda', sa.String(3), nullable=False, server_default='DOP'),
    sa.Column('activo', sa.Boolean, nullable=False, server_default=sa.true()),
    sa.Column('actualizado', sa.DateTime(timezone=True), nullable=False),
)


def _sellar(valores):
    return dict(valores, actualizado=datetime.now(timezone.utc))


HOOKS = {'Producto': {'create': _sellar, 'update': lambda registro, cambios: _sellar(cambios)}}
