"""Los contratos de la tienda: la única declaración compartida entre servicios.

Cada servicio importa el contrato del que *sirve* y los de los que *consume*.
Nadie escribe a mano una URL, un parámetro de filtro, un serializer ni una
validación de «mayor que cero»: todo sale de aquí (servidor HTTP y gRPC,
cliente, fakes, OpenAPI y protobuf). Junto a cada contrato está su *lock* de
protobuf (`<servicio>.v1.lock.json`), que fija el número de cada campo:
`remote contract lock contratos.<modulo>:<Clase>` lo actualiza.
"""

from .catalogo import Catalogo
from .inventario import Inventario
from .pedidos import Pedidos

__all__ = ['Catalogo', 'Inventario', 'Pedidos']
