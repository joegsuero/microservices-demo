from __future__ import annotations

from mercado.comun import bd

from .dominio import metadata


def main() -> None:
    metadata.create_all(bd.motor())
    print('pedidos: tablas creadas')


if __name__ == '__main__':
    main()
