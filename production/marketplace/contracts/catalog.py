"""Catalog: what is for sale and at what price. Served by FastAPI on Postgres (SQLAlchemy)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from remote_framework import Field, Resource, service


@service(name='catalog', version='v1')
class Catalog:

    class Product(Resource, operations=['list', 'get', 'create', 'update'],
                  page_size=24, max_page_size=200,
                  # What a page shows may be 30 s old. What is charged may not: orders
                  # asks with `fresh()`.
                  cache=30,
                  callers={'list': ['gateway', 'orders'], 'get': ['gateway', 'orders'],
                           'create': ['gateway'], 'update': ['gateway']}):
        id: int = Field(pk=True, filterable=['in'])
        sku: str = Field(max_length=32, pattern=r'^[A-Z]{3,5}-[0-9]{3,6}$', filterable=True)
        name: str = Field(max_length=120, searchable=True, orderable=True)
        description: str = Field(max_length=2000, default='', searchable=True)
        category: Literal['tools', 'garden', 'kitchen', 'electrical'] = Field(
            filterable=True)
        price: Decimal = Field(gt=Decimal('0'), le=Decimal('100000'),
                               filterable=['lt', 'lte', 'gt', 'gte'], orderable=True)
        currency: Literal['DOP', 'USD'] = Field(default='DOP', filterable=True)
        active: bool = Field(default=True, filterable=True)
        updated: datetime = Field(read_only=True, orderable=True)
