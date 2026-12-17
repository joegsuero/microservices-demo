"""Pedidos: lo que un cliente compró. Lo sirve Flask (`contract_blueprint`) sobre Postgres."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from remote_framework import Field, Message, Resource, action, service


class Linea(Message):
    producto: int = Field(ref='catalogo.Producto')
    cantidad: int = Field(ge=1, le=50)


class Renglon(Message):
    producto: int = Field(ref='catalogo.Producto')
    sku: str = Field(max_length=32)
    nombre: str = Field(max_length=120)
    cantidad: int = Field(ge=1)
    precio_unitario: Decimal
    subtotal: Decimal


@service(name='pedidos', version='v1')
class Pedidos:

    class Pedido(Resource, operations=['list', 'get', 'create'],
                 callers={'list': ['pasarela', 'notificaciones'],
                          'get': ['pasarela', 'notificaciones'],
                          'create': ['pasarela'], 'actions': ['pasarela']}):
        id: int = Field(pk=True)
        # La pone quien crea el pedido, una por compra: de ella salen las
        # claves de idempotencia de las reservas y del cobro. El hook de alta
        # no ve la `Idempotency-Key` de la petición ni el id que tendrá el
        # pedido, así que sin ella un alta repetida reservaría otra vez.
        referencia: str = Field(max_length=64, pattern=r'^[A-Za-z0-9_-]{8,64}$',
                                filterable=True)
        cliente: int = Field(ref='cuentas.Cliente', filterable=True)
        # «Al menos una línea» no se puede decir: `min_length` en una lista se
        # rechaza (se aplicaría a cada elemento). Lo comprueba el hook de alta.
        lineas: list[Linea]
        detalle: list[Renglon] = Field(read_only=True)
        total: Decimal = Field(read_only=True, orderable=True)
        moneda: Literal['DOP', 'USD'] = Field(read_only=True)
        estado: Literal['confirmado', 'despachado', 'cancelado'] = Field(read_only=True,
                                                          initial='confirmado',
                                                          filterable=True)
        cobro: int = Field(read_only=True, ref='pagos.Cobro')
        motivo_cancelacion: str = Field(read_only=True, initial='', max_length=200)
        creado: datetime = Field(read_only=True, orderable=True)

        @action(idempotent=True)
        def cancelar(self, motivo: Annotated[str, Field(max_length=200)] = '') -> Pedido: ...

        # Sale del almacén: las reservas pasan a ser unidades vendidas.
        @action(idempotent=True)
        def despachar(self) -> Pedido: ...
