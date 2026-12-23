from __future__ import annotations

from django.db import models


class Customer(models.Model):
    email = models.CharField(max_length=254, unique=True)
    name = models.CharField(max_length=120)
    addresses = models.JSONField(default=list)
    accepts_emails = models.BooleanField(default=True)
    created = models.DateTimeField(auto_now_add=True)
    # The hash. In the contract it is write-only, so it is in no answer.
    password = models.CharField(max_length=128, default='')

    class Meta:
        app_label = 'customers'
