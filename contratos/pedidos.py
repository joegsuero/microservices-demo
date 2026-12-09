"""Pedidos: lo que un cliente compró. Lo sirve Flask (puerta WSGI).

Un pedido tiene varias líneas (H-05, ADR-030 del framework). Dos mensajes,
porque un mensaje se escribe entero: `Linea` es lo que pide el cliente
(producto y cantidad) y `Renglon` lo que quedó cobrado, que pone el servidor
en un campo de solo lectura.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from remote_framework import Field, Message, Resource, action, service


class Linea(Message):
    producto: int = Field(ref='catalogo.Producto')
    cantidad: int = Field(ge=1)


class Renglon(Message):
    producto: int = Field(ref='catalogo.Producto')
    sku: str = Field(max_length=32)
    cantidad: int = Field(ge=1)
    precio_unitario: Decimal
    subtotal: Decimal


@service(name='pedidos', version='v1')
class Pedidos:

    class Pedido(Resource, operations=['list', 'get', 'create']):
        id: int = Field(pk=True)
        cliente: str = Field(max_length=80, filterable=True)
        # Un mensaje no se filtra por dentro: «pedidos con el producto 7» ya
        # no es un filtro del contrato (ADR-030).
        lineas: list[Linea]
        detalle: list[Renglon] = Field(read_only=True)
        total: Decimal = Field(read_only=True, orderable=True)
        estado: Literal['confirmado', 'cancelado'] = Field(read_only=True, initial='confirmado',
                                                          filterable=True)
        motivo_cancelacion: str = Field(read_only=True, initial='', max_length=200)
        creado: datetime = Field(read_only=True, orderable=True)

        @action(idempotent=True)
        def cancelar(self, motivo: str = '') -> 'Pedido': ...
