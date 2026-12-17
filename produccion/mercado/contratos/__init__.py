"""Los contratos de Mercado: lo único que comparten los servicios.

De cada uno salen su servidor (HTTP y gRPC), su cliente, sus fakes, su
OpenAPI y su protobuf. Junto a cada módulo, el lock de protobuf
(`<nombre>.v1.lock.json`), que se commitea y se comprueba en CI.
"""

from .catalogo import Catalogo
from .cuentas import Cuentas
from .inventario import Inventario
from .pagos import Pagos
from .pedidos import Pedidos

__all__ = ['Catalogo', 'Cuentas', 'Inventario', 'Pagos', 'Pedidos']
