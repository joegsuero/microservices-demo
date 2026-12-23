"""Payments: the charges table and the external provider (simulated)."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import sqlalchemy as sa
from remote_framework.handler import DependencyFailed
from remote_framework.sqlalchemy_store import table_for

from marketplace.common import chaos
from marketplace.contracts import Payments
from marketplace.contracts.payments import CardDeclined

logger = logging.getLogger('payments')

metadata = sa.MetaData()
# Declared from the contract, with the amount's digits.
charges = table_for(Payments.Charge, metadata, types={'amount': sa.Numeric(12, 2)})


class ProviderDown(Exception):
    pass


def _provider_authorize(amount: Decimal) -> str:
    """The call to the real payment provider (Stripe, Azul, CardNet...), simulated."""
    chaos.maybe_fail('payments', ProviderDown)
    if amount > Decimal(os.environ.get('PAYMENTS_LIMIT', '50000')):
        raise CardDeclined('the card issuer declined the charge (limit exceeded)',
                           reason='limit_exceeded')
    return f'AUTH-{uuid.uuid4().hex[:12].upper()}'


def on_create(values):
    try:
        authorization = _provider_authorize(values['amount'])
    except ProviderDown as error:
        # A 503 for the caller: not their error, and not a 500 of ours.
        raise DependencyFailed(503, 'the payment provider is not responding') from error
    logger.info('charge authorized', extra={'data': {'order': values['order'],
                                                     'amount': str(values['amount'])}})
    return dict(values, authorization=authorization, created=datetime.now(timezone.utc))


def refund(record):
    if record['status'] == 'refunded':
        return None
    chaos.maybe_fail('payments-refund', ProviderDown)
    logger.info('charge refunded', extra={'data': {'charge': record['id']}})
    return {'status': 'refunded'}


HOOKS = {'Charge': {'create': on_create}}
ACTIONS = {'Charge': {'refund': refund}}
