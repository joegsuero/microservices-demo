"""Inventario: cuántas unidades hay de cada SKU.

Lo sirven dos procesos sobre la misma tabla de Postgres: una puerta gRPC
(la que usa pedidos) y una puerta ASGI pura (la que usa la pasarela para
leer). Las acciones solo las puede llamar pedidos.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from remote_framework import Field, Resource, action, service

Unidades = Annotated[int, Field(ge=1, le=1000)]
Referencia = Annotated[str, Field(max_length=64)]


@service(name='inventario', version='v1')
class Inventario:

    class Existencia(Resource, operations=['list', 'get', 'create', 'update'],
                     page_size=100, max_page_size=500,
                     callers={'list': ['pasarela', 'pedidos'], 'get': ['pasarela', 'pedidos'],
                              'create': ['pasarela'], 'update': ['pasarela'],
                              'actions': ['pedidos']}):
        sku: str = Field(pk=True, read_only=False, max_length=32, filterable=['exact', 'in'])
        # Lo que hay en el almacén, reservado o no.
        cantidad: int = Field(ge=0, filterable=['lt', 'lte'], orderable=True)
        # Lo apartado por pedidos aún sin confirmar. Solo lo mueven las acciones.
        reservada: int = Field(read_only=True, initial=0)
        actualizado: datetime = Field(read_only=True)

        # Ninguna es idempotente por sí misma: quien llama pasa una
        # `idempotency_key` derivada del pedido y la línea.
        @action()
        def reservar(self, cantidad: Unidades, pedido: Referencia) -> Existencia: ...

        @action()
        def liberar(self, cantidad: Unidades, pedido: Referencia) -> Existencia: ...

        @action()
        def confirmar(self, cantidad: Unidades, pedido: Referencia) -> Existencia: ...
