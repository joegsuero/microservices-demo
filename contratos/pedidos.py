"""Pedidos: lo que un cliente compró. Lo sirve Flask (puerta WSGI).

Un pedido es de un solo producto: el contrato no admite todavía estructuras
anidadas (líneas de pedido), ver HALLAZGOS.md, H-05.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from remote_framework import Field, Resource, action, service


@service(name='pedidos', version='v1')
class Pedidos:

    class Pedido(Resource, operations=['list', 'get', 'create']):
        id: int = Field(pk=True)
        cliente: str = Field(max_length=80, filterable=True)
        producto: int = Field(ref='catalogo.Producto', filterable=True)
        cantidad: int = Field(ge=1)
        sku: str = Field(read_only=True, max_length=32)
        precio_unitario: Decimal = Field(read_only=True)
        total: Decimal = Field(read_only=True, orderable=True)
        estado: Literal['confirmado', 'cancelado'] = Field(read_only=True, initial='confirmado',
                                                          filterable=True)
        motivo_cancelacion: str = Field(read_only=True, initial='', max_length=200)
        creado: datetime = Field(read_only=True, orderable=True)

        @action(idempotent=True)
        def cancelar(self, motivo: str = '') -> 'Pedido': ...
