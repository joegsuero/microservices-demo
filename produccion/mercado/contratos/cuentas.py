"""Cuentas: los clientes de Mercado. Lo sirve Django (DRF + ORM) sobre Postgres."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from remote_framework import Field, Message, Resource, action, service


class Direccion(Message):
    calle: str = Field(max_length=200)
    ciudad: str = Field(max_length=80)
    codigo_postal: str = Field(max_length=12, pattern=r'^[0-9A-Z -]{3,12}$')
    pais: Literal['DO', 'ES', 'MX', 'US']


class Sesion(Message):
    """Lo que contesta `autenticar`: si la clave vale. Nunca la clave ni su hash."""
    valida: bool


@service(name='cuentas', version='v1')
class Cuentas:

    class Cliente(Resource, operations=['list', 'get', 'create', 'update'],
                  callers={'list': ['pasarela'],
                           'get': ['pasarela', 'pedidos', 'notificaciones'],
                           'create': ['pasarela'], 'update': ['pasarela'],
                           'actions': ['pasarela']}):
        id: int = Field(pk=True)
        email: str = Field(max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$',
                           filterable=True)
        nombre: str = Field(max_length=120)
        direcciones: list[Direccion] = Field(default=[])
        acepta_correos: bool = Field(default=True)
        creado: datetime = Field(read_only=True)

        # La clave no es un campo: el contrato no tiene campos de solo
        # escritura, así que viaja como parámetro de una acción y se guarda
        # (su hash) en una columna que el contrato no conoce.
        @action()
        def fijar_clave(self, clave: Annotated[str, Field(min_length=10, max_length=128)]
                        ) -> Cliente: ...

        # No idempotente a propósito: con una clave de idempotencia, la puerta
        # guarda la huella SHA-256 del cuerpo (que lleva la clave) en Redis.
        @action()
        def autenticar(self, clave: Annotated[str, Field(max_length=128)]) -> Sesion: ...
