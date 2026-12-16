"""Crea la tabla y siembra existencias. Un paso de despliegue, no del arranque de cada worker."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa

from mercado.comun import bd, semilla

from .dominio import existencias, metadata


def main() -> None:
    motor = bd.motor()
    metadata.create_all(motor)
    with motor.begin() as conexion:
        if conexion.execute(sa.select(sa.func.count()).select_from(existencias)).scalar_one():
            return
        ahora = datetime.now(timezone.utc)
        conexion.execute(sa.insert(existencias), [
            {'sku': p['sku'], 'cantidad': p['existencias'], 'reservada': 0,
             'actualizado': ahora} for p in semilla.PRODUCTOS])
    print('inventario: tabla creada y sembrada')


if __name__ == '__main__':
    main()
