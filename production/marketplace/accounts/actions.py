"""What happens to a customer's password: hashed on a write, compared on `authenticate`."""

from __future__ import annotations

from django.contrib.auth.hashers import check_password, make_password

from .customers.models import Customer


def _hashed(values):
    if 'password' not in values:
        return values
    return dict(values, password=make_password(values['password']))


def on_create(values):
    return _hashed(values)


def on_update(record, changes):
    return _hashed(changes)


def authenticate(record, password):
    stored = Customer.objects.filter(pk=record['id']).values_list('password', flat=True)
    return {'valid': bool(stored and stored[0] and check_password(password, stored[0]))}


ACTIONS = {'Customer': {'authenticate': authenticate}}
HOOKS = {'Customer': {'create': on_create, 'update': on_update}}
