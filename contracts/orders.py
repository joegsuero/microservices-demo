"""Orders: what a customer bought. Served by Flask (WSGI door).

An order has several lines (H-05). Two messages, because a message is
written whole: `Line` is what the customer asks for (product and quantity)
and `LineItem` is what was charged, set by the server in a read-only field.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from remote_framework import Field, Message, Resource, action, service

from .inventory import OutOfStock


class Line(Message):
    product: int = Field(ref='catalog.Product')
    quantity: int = Field(ge=1)


class LineItem(Message):
    product: int = Field(ref='catalog.Product')
    sku: str = Field(max_length=32)
    quantity: int = Field(ge=1)
    unit_price: Decimal
    subtotal: Decimal


@service(name='orders', version='v1')
class Orders:

    # The create hook reserves in the inventory. Listing the inventory's own error
    # is all it takes for it to reach whoever is buying.
    class Order(Resource, operations=['list', 'get', 'create'],
                errors={'create': [OutOfStock]}):
        id: int = Field(pk=True)
        customer: str = Field(max_length=80, filterable=True)
        # A message is not filtered by its contents: "orders with product 7"
        # is no longer a contract filter.
        # At most what the inventory reserves in one batch: that is what makes an
        # order's reservation all or none.
        lines: list[Line] = Field(min_items=1, max_items=50)
        items: list[LineItem] = Field(read_only=True)
        total: Decimal = Field(read_only=True, orderable=True)
        status: Literal['confirmed', 'cancelled'] = Field(read_only=True, initial='confirmed',
                                                         filterable=True)
        cancel_reason: str = Field(read_only=True, initial='', max_length=200)
        created: datetime = Field(read_only=True, orderable=True)

        @action(idempotent=True)
        def cancel(self, reason: str = '') -> 'Order': ...
