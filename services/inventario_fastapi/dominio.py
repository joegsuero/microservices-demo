"""El dominio del inventario: la tabla, el store y las acciones. Sin efectos al importar."""

from datetime import datetime, timezone

import sqlalchemy as sa
from remote_framework.handler import HandlerError, InvalidInput
from remote_framework.sqlalchemy_store import SQLAlchemyStore

# --- el almacenamiento ---------------------------------------------------------

metadata = sa.MetaData()
existencias = sa.Table(
    'existencias', metadata,
    sa.Column('sku', sa.String(32), primary_key=True),
    sa.Column('cantidad', sa.Integer, nullable=False),
    sa.Column('reservada', sa.Integer, nullable=False, server_default='0'),
    sa.Column('almacen', sa.String(10), nullable=False, server_default='central'),
    sa.Column('actualizado', sa.DateTime(timezone=True), nullable=True),
)


class Conflicto(HandlerError):
    status = 409


class StoreConCondicion(SQLAlchemyStore):
    """Un `SQLAlchemyStore` cuyo `update` puede ser condicional.

    Una acción del framework lee el registro, decide y devuelve los cambios;
    el handler los escribe después, sin transacción ni condición. Dos
    reservas a la vez leen la misma `reservada` y la segunda pisa a la
    primera: se vende más de lo que hay (HALLAZGOS.md, H-09). Aquí la acción
    devuelve además `_si`, los valores que leyó, y el UPDATE solo se aplica si
    siguen siendo esos; si no, 409 y el llamante reintenta.
    """

    def update(self, pk, values):
        values = dict(values)
        esperado = values.pop('_si', None)
        if esperado is None:
            return super().update(pk, values)
        condiciones = [self._pk == pk] + [self.table.c[k] == v for k, v in esperado.items()]
        with self.engine.begin() as conexion:
            resultado = conexion.execute(
                sa.update(self.table).where(*condiciones).values(**self._in(values)))
        if resultado.rowcount == 0:
            if self.get(pk) is None:
                return None
            raise Conflicto('la existencia cambió mientras se reservaba; reintenta')
        return self.get(pk)


# --- las acciones ------------------------------------------------------------------

def _ahora():
    return datetime.now(timezone.utc)


def reservar(registro, cantidad):
    if cantidad <= 0:
        raise InvalidInput({'cantidad': ['tiene que ser mayor que cero']})
    disponible = registro['cantidad'] - registro['reservada']
    if cantidad > disponible:
        raise InvalidInput({'cantidad': [f'solo hay {disponible} disponibles de '
                                         f'{registro["sku"]}']})
    return {'reservada': registro['reservada'] + cantidad, 'actualizado': _ahora(),
            '_si': {'reservada': registro['reservada']}}


def liberar(registro, cantidad):
    if cantidad <= 0:
        raise InvalidInput({'cantidad': ['tiene que ser mayor que cero']})
    return {'reservada': max(0, registro['reservada'] - cantidad), 'actualizado': _ahora(),
            '_si': {'reservada': registro['reservada']}}


ACCIONES = {'Existencia': {'reservar': reservar, 'liberar': liberar}}
