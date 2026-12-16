"""Catálogo: qué se vende y a qué precio. Lo sirve FastAPI sobre Postgres (SQLAlchemy)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from remote_framework import Field, Resource, service


@service(name='catalogo', version='v1')
class Catalogo:

    class Producto(Resource, operations=['list', 'get', 'create', 'update'],
                   page_size=24, max_page_size=200,
                   callers={'list': ['pasarela', 'pedidos'], 'get': ['pasarela', 'pedidos'],
                            'create': ['pasarela'], 'update': ['pasarela']}):
        id: int = Field(pk=True, filterable=['in'])
        sku: str = Field(max_length=32, pattern=r'^[A-Z]{3,5}-[0-9]{3,6}$', filterable=True)
        nombre: str = Field(max_length=120, searchable=True, orderable=True)
        descripcion: str = Field(max_length=2000, default='', searchable=True)
        categoria: Literal['herramientas', 'jardin', 'cocina', 'electricidad'] = Field(
            filterable=True)
        precio: Decimal = Field(gt=Decimal('0'), le=Decimal('100000'),
                                filterable=['lt', 'lte', 'gt', 'gte'], orderable=True)
        moneda: Literal['DOP', 'USD'] = Field(default='DOP', filterable=True)
        activo: bool = Field(default=True, filterable=True)
        actualizado: datetime = Field(read_only=True, orderable=True)
