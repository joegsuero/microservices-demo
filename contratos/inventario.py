"""Inventario: cuántas unidades hay de cada SKU. Lo sirve FastAPI sobre SQLAlchemy."""

from datetime import datetime
from typing import Literal

from remote_framework import Field, Resource, action, service


@service(name='inventario', version='v1')
class Inventario:

    class Existencia(Resource, operations=['list', 'get', 'create', 'update'],
                     page_size=50, max_page_size=500):
        # La clave la pone quien da de alta: es el SKU del catálogo.
        sku: str = Field(pk=True, read_only=False, max_length=32, filterable=True)
        cantidad: int = Field(filterable=['exact', 'lt', 'lte', 'gt', 'gte'],
                              orderable=True)
        reservada: int = Field(read_only=True)
        almacen: Literal['central', 'norte', 'sur'] = Field(default='central',
                                                            filterable=True)
        actualizado: datetime | None = Field(read_only=True, orderable=True)

        # No idempotentes: repetir una reserva reserva dos veces, y el servidor
        # todavía no deduplica por Idempotency-Key (ver HALLAZGOS.md, H-11).
        @action()
        def reservar(self, cantidad: int) -> 'Existencia': ...

        @action()
        def liberar(self, cantidad: int) -> 'Existencia': ...
