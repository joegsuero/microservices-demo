"""Catálogo: la tabla de productos."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from remote_framework.sqlalchemy_store import table_for

from mercado.contratos import Catalogo

metadata = sa.MetaData()
# Declarada desde el contrato (ADR-053): los tipos, los nulos y la clave salen
# de él. Lo que el contrato no dice va aquí: los dígitos del precio y qué es único.
productos = table_for(Catalogo.Producto, metadata, unique=['sku'],
                      types={'precio': sa.Numeric(12, 2)})


def _sellar(valores):
    return dict(valores, actualizado=datetime.now(timezone.utc))


HOOKS = {'Producto': {'create': _sellar, 'update': lambda registro, cambios: _sellar(cambios)}}
