"""Inventario: cuántas unidades hay de cada SKU. Lo sirve FastAPI sobre SQLAlchemy."""

from datetime import datetime
from typing import Annotated, Literal

from remote_framework import Field, Resource, action, service


@service(name='inventario', version='v1')
class Inventario:

    class Existencia(Resource, operations=['list', 'get', 'create', 'update'],
                     page_size=50, max_page_size=500):
        # La clave la pone quien da de alta: es el SKU del catálogo.
        sku: str = Field(pk=True, read_only=False, max_length=32, filterable=True)
        cantidad: int = Field(ge=0, filterable=['exact', 'lt', 'lte', 'gt', 'gte'],
                              orderable=True)
        # La pone el servidor: empieza en 0 en cada alta, y solo la mueven
        # las acciones.
        reservada: int = Field(read_only=True, initial=0)
        almacen: Literal['central', 'norte', 'sur'] = Field(default='central',
                                                            filterable=True)
        actualizado: datetime | None = Field(read_only=True, orderable=True)

        # No idempotentes: repetir una reserva reserva dos veces. Quien llama
        # pasa `idempotency_key=` y el servidor responde la repetición sin
        # volver a reservar (ADR-028 del framework).
        @action()
        def reservar(self, cantidad: Annotated[int, Field(ge=1)]) -> 'Existencia': ...

        @action()
        def liberar(self, cantidad: Annotated[int, Field(ge=1)]) -> 'Existencia': ...
