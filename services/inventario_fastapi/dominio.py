"""El dominio del inventario: la tabla y las acciones. Sin efectos al importar.

Lo que ya no está aquí, porque lo hace el framework:

- **`StoreConCondicion`**. Una acción lee, decide y escribe; dos reservas a la
  vez leían la misma `reservada` y vendían de más (H-09). El `ResourceHandler`
  escribe ahora con `update(pk, cambios, expected=<lo leído>)` y repite la
  acción si el registro cambió entre medias (ADR-024): `SQLAlchemyStore` tal
  cual basta.
- **«tiene que ser mayor que cero»**. Lo dice el contrato
  (`Annotated[int, Field(ge=1)]`) y lo comprueban el servidor y el cliente
  antes de enviar (H-08).
- **`server_default='0'` como única fuente del 0 inicial**. Lo dice el contrato,
  `Field(read_only=True, initial=0)` (H-24); la columna lo conserva para quien
  escriba en la tabla por su cuenta.
"""

from datetime import datetime, timezone

import sqlalchemy as sa
from remote_framework.handler import InvalidInput

metadata = sa.MetaData()
existencias = sa.Table(
    'existencias', metadata,
    sa.Column('sku', sa.String(32), primary_key=True),
    sa.Column('cantidad', sa.Integer, nullable=False),
    sa.Column('reservada', sa.Integer, nullable=False, server_default='0'),
    sa.Column('almacen', sa.String(10), nullable=False, server_default='central'),
    sa.Column('actualizado', sa.DateTime(timezone=True), nullable=True),
)


def _ahora():
    return datetime.now(timezone.utc)


def reservar(registro, cantidad):
    disponible = registro['cantidad'] - registro['reservada']
    if cantidad > disponible:
        raise InvalidInput({'cantidad': [f'solo hay {disponible} disponibles de '
                                         f'{registro["sku"]}']})
    return {'reservada': registro['reservada'] + cantidad, 'actualizado': _ahora()}


def liberar(registro, cantidad):
    return {'reservada': max(0, registro['reservada'] - cantidad), 'actualizado': _ahora()}


ACCIONES = {'Existencia': {'reservar': reservar, 'liberar': liberar}}
