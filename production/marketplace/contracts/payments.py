"""Payments: charges to customers, against an external payment provider (simulated).

Served by Flask (`contract_blueprint`) on Postgres. Only orders calls it.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from remote_framework import DomainError, Field, Resource, action, service


class CardDeclined(DomainError, status=402):
    """The card issuer declined the charge."""
    reason: Literal['limit_exceeded']


@service(name='payments', version='v1')
class Payments:

    class Charge(Resource, operations=['list', 'get', 'create'], callers=['orders'],
                 errors={'create': [CardDeclined]}):
        id: int = Field(pk=True)
        order: str = Field(max_length=64, filterable=True)
        customer: int = Field(ref='accounts.Customer', filterable=True)
        amount: Decimal = Field(gt=Decimal('0'), le=Decimal('500000'))
        currency: Literal['DOP', 'USD']
        status: Literal['authorized', 'refunded'] = Field(read_only=True,
                                                          initial='authorized',
                                                          filterable=True)
        # What the external payment provider returns when it authorizes.
        authorization: str = Field(read_only=True, initial='', max_length=64)
        created: datetime = Field(read_only=True, orderable=True)

        @action(idempotent=True)
        def refund(self) -> Charge: ...
