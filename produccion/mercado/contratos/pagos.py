"""Pagos: los cobros a clientes, contra una pasarela de pago externa (simulada).

Lo sirve Flask (`contract_blueprint`) sobre Postgres. Solo lo llama pedidos.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from remote_framework import Field, Resource, action, service


@service(name='pagos', version='v1')
class Pagos:

    class Cobro(Resource, operations=['list', 'get', 'create'], callers=['pedidos']):
        id: int = Field(pk=True)
        pedido: str = Field(max_length=64, filterable=True)
        cliente: int = Field(ref='cuentas.Cliente', filterable=True)
        importe: Decimal = Field(gt=Decimal('0'), le=Decimal('500000'))
        moneda: Literal['DOP', 'USD']
        estado: Literal['autorizado', 'reembolsado'] = Field(read_only=True,
                                                             initial='autorizado',
                                                             filterable=True)
        # Lo que da la pasarela de pago externa al autorizar.
        autorizacion: str = Field(read_only=True, initial='', max_length=64)
        creado: datetime = Field(read_only=True, orderable=True)

        @action(idempotent=True)
        def reembolsar(self) -> Cobro: ...
