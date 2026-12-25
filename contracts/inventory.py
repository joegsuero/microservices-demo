"""Inventory: how many units there are of each SKU. Served by FastAPI on SQLAlchemy."""

from datetime import datetime
from typing import Annotated, Literal

from remote_framework import DomainError, Field, Resource, action, service


class OutOfStock(DomainError, status=409):
    """There are not enough units left."""
    sku: str
    available: int = Field(ge=0)


@service(name='inventory', version='v1')
class Inventory:

    class Stock(Resource, operations=['list', 'get', 'create', 'update'],
                page_size=50, max_page_size=500):
        # The key is set by whoever creates the row: it is the catalog's SKU.
        sku: str = Field(pk=True, read_only=False, max_length=32, filterable=True)
        quantity: int = Field(ge=0, filterable=['exact', 'lt', 'lte', 'gt', 'gte'],
                              orderable=True)
        # Set by the server: it starts at 0 on every create, and only the
        # actions move it.
        reserved: int = Field(read_only=True, initial=0)
        warehouse: Literal['central', 'north', 'south'] = Field(default='central',
                                                                filterable=True)
        updated: datetime | None = Field(read_only=True, orderable=True)

        # Not idempotent: repeating a reservation reserves twice. The caller
        # passes `idempotency_key=` and the server answers the repeat without
        # reserving again. A caller catches `OutOfStock` as this same class, with
        # `error.available`, over HTTP and over gRPC.
        #
        # `batch=`: the lines of an order go in one request, reserved all or none.
        @action(errors=[OutOfStock], batch=50)
        def reserve(self, quantity: Annotated[int, Field(ge=1)]) -> 'Stock': ...

        @action(batch=50)
        def release(self, quantity: Annotated[int, Field(ge=1)]) -> 'Stock': ...
