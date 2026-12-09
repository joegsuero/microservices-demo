"""Catálogo: qué se vende y a qué precio. Lo sirve Django (DRF + ORM)."""

from decimal import Decimal

from remote_framework import Field, Resource, service


@service(name='catalogo', version='v1')
class Catalogo:

    class Categoria(Resource, operations=['list', 'get', 'create']):
        id: int = Field(pk=True)
        nombre: str = Field(max_length=60, filterable=True, orderable=True)

    class Producto(Resource, operations=['list', 'get', 'create', 'update'],
                   page_size=20, max_page_size=200):
        # `in`: pedidos pide los productos de todas sus líneas en una consulta.
        id: int = Field(pk=True, filterable=['in'])
        sku: str = Field(max_length=32, pattern=r'^[A-Z]{4}-[0-9]{2}$', filterable=True)
        nombre: str = Field(max_length=120, filterable=['icontains'], searchable=True,
                            orderable=True)
        precio: Decimal = Field(gt=Decimal('0'), filterable=['lt', 'lte', 'gt', 'gte'],
                                orderable=True)
        categoria: int = Field(ref='Categoria', filterable=True)
        activo: bool = Field(default=True, filterable=True)
        etiquetas: list[str] = Field(default=[])
