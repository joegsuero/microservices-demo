"""Pagos: Flask, con el blueprint del contrato y la extensión del framework.

    gunicorn 'mercado.pagos.app:app' -w 2
"""

from __future__ import annotations

from flask import Flask
from remote_framework.flask import RemoteFramework, contract_blueprint
from remote_framework.serving import signed
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from mercado.comun import bd
from mercado.comun.configuracion import configurar
from mercado.contratos import Pagos

from .dominio import ACCIONES, HOOKS, cobros

configurar('pagos')

app = Flask(__name__)
RemoteFramework(app)
app.register_blueprint(
    contract_blueprint(Pagos, {'Cobro': SQLAlchemyStore(Pagos.Cobro, cobros, bd.MotorPerezoso())},
                       authenticate=signed(), hooks=HOOKS, actions=ACCIONES),
    url_prefix='/api')
# Lista para tráfico: `/api/_ready`, del framework (ADR-048), que pregunta a la
# tabla y al Redis de nonces e idempotencia.
