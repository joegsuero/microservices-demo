"""Orders: what a customer bought. Served by Flask (`contract_blueprint`) on Postgres."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from remote_framework import DomainError, Field, Message, Resource, action, service

from .inventory import OutOfStock
from .payments import CardDeclined


class Line(Message):
    product: int = Field(ref='catalog.Product')
    quantity: int = Field(ge=1, le=50)


class LineItem(Message):
    product: int = Field(ref='catalog.Product')
    sku: str = Field(max_length=32)
    name: str = Field(max_length=120)
    quantity: int = Field(ge=1)
    unit_price: Decimal
    subtotal: Decimal


class OrderClosed(DomainError, status=409):
    """The order was already shipped or cancelled."""
    state: Literal['shipped', 'cancelled']


@service(name='orders', version='v1')
class Orders:

    class Order(Resource, operations=['list', 'get', 'create'],
                callers={'list': ['gateway', 'notifications'],
                         'get': ['gateway', 'notifications'],
                         'create': ['gateway'], 'actions': ['gateway']},
                # What the services the create hook calls may refuse with. Listed
                # here, it reaches the gateway as it is, and the gateway's client.
                errors={'create': [OutOfStock, CardDeclined]}):
        id: int = Field(pk=True)
        # Set by whoever creates the order, one per purchase: the idempotency
        # keys of the reservations and the charge come from it. The create hook
        # sees neither the request's `Idempotency-Key` nor the id the order will
        # get, so without it a repeated create would reserve again.
        reference: str = Field(max_length=64, pattern=r'^[A-Za-z0-9_-]{8,64}$',
                               filterable=True)
        customer: int = Field(ref='accounts.Customer', filterable=True)
        lines: list[Line] = Field(min_items=1)
        items: list[LineItem] = Field(read_only=True)
        total: Decimal = Field(read_only=True, orderable=True)
        currency: Literal['DOP', 'USD'] = Field(read_only=True)
        status: Literal['confirmed', 'shipped', 'cancelled'] = Field(read_only=True,
                                                                     initial='confirmed',
                                                                     filterable=True)
        charge: int = Field(read_only=True, ref='payments.Charge')
        cancel_reason: str = Field(read_only=True, initial='', max_length=200)
        created: datetime = Field(read_only=True, orderable=True)

        @action(idempotent=True, errors=[OrderClosed])
        def cancel(self, reason: Annotated[str, Field(max_length=200)] = '') -> Order: ...

        # Leaves the warehouse: the reservations become units sold.
        @action(idempotent=True, errors=[OrderClosed])
        def ship(self) -> Order: ...
