"""The Customer actions: set and check the password, which the contract doesn't expose."""

from __future__ import annotations

from django.contrib.auth.hashers import check_password, make_password

from .customers.models import Customer


def set_password(record, password):
    # The framework only writes the changes the action returns, and the hash
    # column isn't in the contract: it is written here directly.
    Customer.objects.filter(pk=record['id']).update(password_hash=make_password(password))
    return None


def authenticate(record, password):
    stored = Customer.objects.filter(pk=record['id']).values_list('password_hash', flat=True)
    return {'valid': bool(stored and stored[0] and check_password(password, stored[0]))}


ACTIONS = {'Customer': {'set_password': set_password, 'authenticate': authenticate}}
