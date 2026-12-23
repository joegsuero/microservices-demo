from __future__ import annotations

from django.urls import include, path
from remote_framework.server import serve

from marketplace.contracts import Accounts

from .actions import ACTIONS, HOOKS
from .customers.models import Customer

# Ready for traffic: `api/_ready`, which `serve()` provides and which checks
# the customers table.
urlpatterns = [
    path('api/', include(serve(Accounts, Customer=Customer.objects.all(), actions=ACTIONS,
                               hooks=HOOKS))),
]
