"""Catalog: what is for sale and at what price. Served by Django (DRF + ORM)."""

from decimal import Decimal

from remote_framework import Field, Resource, service


@service(name='catalog', version='v1')
class Catalog:

    class Category(Resource, operations=['list', 'get', 'create'], path='categories',
                   # Every page asks for them and they hardly change: whoever reads them
                   # keeps the answer for a minute.
                   cache=60):
        id: int = Field(pk=True)
        name: str = Field(max_length=60, filterable=True, orderable=True)

    class Product(Resource, operations=['list', 'get', 'create', 'update'],
                  page_size=20, max_page_size=200):
        # `in`: orders asks for the products of all its lines in one query.
        id: int = Field(pk=True, filterable=['in'])
        sku: str = Field(max_length=32, pattern=r'^[A-Z]{4}-[0-9]{2}$', filterable=True)
        name: str = Field(max_length=120, filterable=['icontains'], searchable=True,
                          orderable=True)
        price: Decimal = Field(gt=Decimal('0'), filterable=['lt', 'lte', 'gt', 'gte'],
                               orderable=True)
        category: int = Field(ref='Category', filterable=True)
        active: bool = Field(default=True, filterable=True)
        tags: list[str] = Field(default=[])
