"""Inventory over HTTP: the core ASGI adapter, with no web framework.

    uvicorn marketplace.inventory.asgi:app --workers 2

The gateway reads stock through here. No FastAPI or Starlette: it is the
framework's minimal adapter, to check that it is enough for a real service.
"""

from __future__ import annotations

from remote_framework.asgi import asgi_app
from remote_framework.serving import signed

from marketplace.common.config import configure_service
from marketplace.contracts import Inventory

from .domain import ACTIONS, HOOKS, store

configure_service('inventory')

# The adapter already applies the deadline, the context and the signature to
# its routes: no need to wrap it in the middlewares, which are for your own routes.
app = asgi_app(Inventory, {'Stock': store()}, authenticate=signed(),
               actions=ACTIONS, hooks=HOOKS)
