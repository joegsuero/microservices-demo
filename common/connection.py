"""A service's client, over HTTP or gRPC depending on the configuration.

It no longer chooses anything: the framework's `client()` looks at the `url`
in `REMOTE_SERVICES[<service>]` (`http://` or `grpc://`, set by
`common.topology`). It is kept so a test can switch transport with an
environment variable without reconfiguring the process.
"""

from remote_framework.client import client
from remote_framework.config import ServiceSettings
from remote_framework.contract import contract_of

from . import topology


def connect(contract, asynchronous=False, caller='shop'):
    """The client of `contract`, over the transport the environment says now."""
    name = contract_of(contract).name
    config = ServiceSettings(name, topology.remote_services(caller, [name])[name])
    from remote_framework.client import backend_for
    return client(contract, backend=backend_for(contract, asynchronous=asynchronous,
                                                config=config))
