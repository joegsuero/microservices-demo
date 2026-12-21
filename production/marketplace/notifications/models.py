"""What notifications reads from other services: the core `RemoteModel`, without Django."""

from __future__ import annotations

from remote_framework import RemoteModel

from marketplace.contracts import Accounts, Orders


class Customer(RemoteModel, contract=Accounts.Customer):
    def greeting(self) -> str:
        return self.name.split()[0] if self.name else 'there'


class Order(RemoteModel, contract=Orders.Order):
    pass
