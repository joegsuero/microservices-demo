"""Crea la tabla de productos y la siembra."""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa

from mercado.comun import bd, semilla

from .dominio import metadata, productos


def main() -> None:
    motor = bd.motor()
    metadata.create_all(motor)
    with motor.begin() as conexion:
        if conexion.execute(sa.select(sa.func.count()).select_from(productos)).scalar_one():
            return
        conexion.execute(sa.insert(productos), [
            # Sin valores por defecto en la base de datos: los del contrato
            # los pone el framework al crear, y aquí se inserta a mano.
            {'moneda': 'DOP', 'activo': True}
            | {k: v for k, v in p.items() if k != 'existencias'}
            | {'actualizado': datetime.now(timezone.utc)} for p in semilla.PRODUCTOS])
    print('catalogo: tabla creada y sembrada')


if __name__ == '__main__':
    main()
