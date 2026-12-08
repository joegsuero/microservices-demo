"""El cliente de un servicio, por HTTP o por gRPC según la configuración.

`client(Contrato)` del framework construye siempre un `HttpBackend`, aunque
`REMOTE_SERVICES[...]` tenga una clave `backend`; y no hay una clave
`transport`. Esto elige el backend a partir de `comun.topologia.transporte()`
y devuelve el mismo `ServiceClient`: el código que lo usa no cambia al pasar
de HTTP a gRPC. Ver HALLAZGOS.md, H-02.
"""

from remote_framework.client import client
from remote_framework.config import service_settings
from remote_framework.contract import contract_of

from . import topologia


def conectar(contrato, asincrono=False):
    nombre = contract_of(contrato).name
    config = service_settings(nombre)
    if topologia.transporte(nombre) == 'grpc':
        from grpc_puente.cliente import GrpcBackend
        destino = f'{topologia.host(nombre)}:{topologia.puerto(nombre, "grpc")}'
        backend = GrpcBackend(contrato, destino, config=config)
    elif asincrono:
        from remote_framework.backends.async_http import AsyncHttpBackend
        backend = AsyncHttpBackend(config=config)
    else:
        from remote_framework.backends.http import HttpBackend
        backend = HttpBackend(config=config)
    return client(contrato, backend=backend)
