"""The shop's contracts: the only declaration the services share.

Each service imports the contract it *serves* and the ones it *consumes*.
Nobody writes a URL, a filter parameter, a serializer or a "greater than
zero" check by hand: all of it comes from here (HTTP and gRPC server,
client, fakes, OpenAPI and protobuf). Next to each contract is its protobuf
*lock* (`<service>.v1.lock.json`), which pins the number of every field:
`remote contract lock contracts.<module>:<Class>` updates it.
"""

from .catalog import Catalog
from .inventory import Inventory
from .orders import Orders

__all__ = ['Catalog', 'Inventory', 'Orders']
