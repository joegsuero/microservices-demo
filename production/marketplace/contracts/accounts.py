"""Accounts: Marketplace's customers. Served by Django (DRF + ORM) on Postgres."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from remote_framework import Field, Message, Resource, action, service


class Address(Message):
    street: str = Field(max_length=200)
    city: str = Field(max_length=80)
    postal_code: str = Field(max_length=12, pattern=r'^[0-9A-Z -]{3,12}$')
    country: Literal['DO', 'ES', 'MX', 'US']


class Session(Message):
    """What `authenticate` answers: whether the password is right. Never the password or hash."""
    valid: bool


@service(name='accounts', version='v1')
class Accounts:

    class Customer(Resource, operations=['list', 'get', 'create', 'update'],
                   callers={'list': ['gateway'],
                            'get': ['gateway', 'orders', 'notifications'],
                            'create': ['gateway'], 'update': ['gateway'],
                            'actions': ['gateway']}):
        id: int = Field(pk=True)
        email: str = Field(max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$',
                           filterable=True)
        name: str = Field(max_length=120)
        addresses: list[Address] = Field(default=[])
        accepts_emails: bool = Field(default=True)
        created: datetime = Field(read_only=True)

        # The password is not a field: the contract has no write-only fields,
        # so it travels as an action parameter and is stored (its hash) in a
        # column the contract doesn't know about.
        @action()
        def set_password(self, password: Annotated[str, Field(min_length=10, max_length=128)]
                         ) -> Customer: ...

        # Not idempotent on purpose: with an idempotency key, the adapter
        # stores the SHA-256 fingerprint of the body (which holds the password) in Redis.
        @action()
        def authenticate(self, password: Annotated[str, Field(max_length=128)]) -> Session: ...
