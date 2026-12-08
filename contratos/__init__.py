"""Los contratos de la tienda: la única declaración compartida entre servicios.

Cada servicio importa el contrato del que *sirve* y los de los que *consume*.
Nadie escribe a mano una URL, un parámetro de filtro ni un serializer: todo
sale de aquí (servidor, cliente, fakes, OpenAPI y, en este repositorio, el
esquema protobuf del puente gRPC).
"""

from .catalogo import Catalogo
from .inventario import Inventario
from .pedidos import Pedidos

__all__ = ['Catalogo', 'Inventario', 'Pedidos']
