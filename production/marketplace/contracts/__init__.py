"""Marketplace's contracts: the only thing the services share.

Each one gives its server (HTTP and gRPC), its client, its fakes, its
OpenAPI and its protobuf. Next to each module sits the protobuf lock
(`<name>.v1.lock.json`), which is committed and checked in CI.
"""

from .accounts import Accounts
from .catalog import Catalog
from .inventory import Inventory
from .orders import Orders
from .payments import Payments

__all__ = ['Accounts', 'Catalog', 'Inventory', 'Orders', 'Payments']
