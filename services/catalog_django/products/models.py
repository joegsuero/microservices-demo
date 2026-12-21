"""The catalog's models, and a remote one: the stock, which lives in the inventory.

`Category` and `Product` are local tables: the `Catalog` contract is served
from them with `serve()`, which checks at startup that they don't contradict
the contract (types, nulls, lengths).

`Stock` is a `RemoteModel` declared from the inventory's contract (H-04):
its fields, its key (`sku`), its URL and its service come from
`contracts.inventory`, and it uses the transport of the `inventory` section
of `REMOTE_SERVICES`, gRPC included. Whatever the contract doesn't declare (a
filter, an out-of-range value) is rejected before sending, and its actions
are methods: `stock.reserve(quantity=2)`.
"""

from django.db import models
from remote_framework.django import RemoteModel

from contracts import Inventory


class Category(models.Model):
    name = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ['id']


class Product(models.Model):
    sku = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    active = models.BooleanField(default=True)
    tags = models.JSONField(default=list)

    class Meta:
        ordering = ['id']


class Stock(RemoteModel, contract=Inventory.Stock):
    class Meta:
        verbose_name_plural = 'stock'
