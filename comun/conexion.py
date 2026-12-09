"""El cliente de un servicio, por HTTP o por gRPC según la configuración.

Ya no elige nada: `client()` del framework mira la `url` de
`REMOTE_SERVICES[<servicio>]` (`http://` o `grpc://`, que pone
`comun.topologia`). Se conserva para que una prueba pueda cambiar de
transporte con una variable de entorno sin reconfigurar el proceso.
"""

from remote_framework.client import client
from remote_framework.config import ServiceSettings
from remote_framework.contract import contract_of

from . import topologia


def conectar(contrato, asincrono=False, llamante='tienda'):
    """El cliente de `contrato` por el transporte que dice ahora el entorno."""
    nombre = contract_of(contrato).name
    config = ServiceSettings(nombre, topologia.servicios_remotos(llamante, [nombre])[nombre])
    from remote_framework.client import backend_for
    return client(contrato, backend=backend_for(contrato, asynchronous=asincrono,
                                                config=config))
