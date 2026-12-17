"""Lo que notificaciones lee de otros servicios: `RemoteModel` del núcleo, sin Django."""

from __future__ import annotations

from remote_framework import RemoteModel

from mercado.contratos import Cuentas, Pedidos


class Cliente(RemoteModel, contract=Cuentas.Cliente):
    def saludo(self) -> str:
        return self.nombre.split()[0] if self.nombre else 'hola'


class Pedido(RemoteModel, contract=Pedidos.Pedido):
    pass
