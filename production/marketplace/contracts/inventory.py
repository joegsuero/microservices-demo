"""Inventory: how many units there are of each SKU.

Served by two processes on the same Postgres table: a gRPC adapter (the one
orders uses) and a plain ASGI adapter (the one the gateway uses to read).
Only orders may call the actions.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from remote_framework import DomainError, Field, Resource, action, service

Units = Annotated[int, Field(ge=1, le=1000)]
Reference = Annotated[str, Field(max_length=64)]


class OutOfStock(DomainError, status=409):
    """There are not enough units left."""
    sku: str
    available: int = Field(ge=0)


@service(name='inventory', version='v1')
class Inventory:

    class Stock(Resource, operations=['list', 'get', 'create', 'update'],
                page_size=100, max_page_size=500,
                callers={'list': ['gateway', 'orders'], 'get': ['gateway', 'orders'],
                         'create': ['gateway'], 'update': ['gateway'],
                         'actions': ['orders']}):
        sku: str = Field(pk=True, read_only=False, max_length=32, filterable=['exact', 'in'])
        # What is in the warehouse, reserved or not.
        quantity: int = Field(ge=0, filterable=['lt', 'lte'], orderable=True)
        # What orders not yet confirmed have set aside. Only the actions move it.
        reserved: int = Field(read_only=True, initial=0)
        updated: datetime = Field(read_only=True)

        # Inventory knows what each order holds, so an order gives back or takes out
        # exactly what it set aside, and an undo of a reservation that never
        # happened releases nothing of anybody else's.
        #
        # `batch=`: every line of an order in one request, all of them or none.
        @action(errors=[OutOfStock], batch=50)
        def reserve(self, quantity: Units, order: Reference) -> Stock: ...

        @action(batch=50)
        def release(self, order: Reference) -> Stock: ...

        @action(batch=50)
        def confirm(self, order: Reference) -> Stock: ...
