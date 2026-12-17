"""Pedidos: Flask, con la extensión del framework y el blueprint del contrato.

    gunicorn 'mercado.pedidos.app:app' -w 3
"""

from __future__ import annotations

from flask import Flask, jsonify

from mercado.comun import bd
from mercado.comun.configuracion import configurar
from mercado.contratos import Pedidos

configurar('pedidos')

from remote_framework.flask import RemoteFramework, contract_blueprint  # noqa: E402
from remote_framework.serving import signed  # noqa: E402

from .dominio import ACCIONES, HOOKS, PedidoStore, pedidos  # noqa: E402

app = Flask(__name__)
remoto = RemoteFramework(app)
app.register_blueprint(
    contract_blueprint(Pedidos, {'Pedido': PedidoStore(Pedidos.Pedido, pedidos,
                                                       bd.MotorPerezoso())},
                       authenticate=signed(), hooks=HOOKS, actions=ACCIONES),
    url_prefix='/api')


@app.get('/salud/listo')
def listo():
    import sqlalchemy as sa
    try:
        with bd.motor().connect() as conexion:
            conexion.execute(sa.text('select 1'))
    except Exception as error:
        return jsonify(listo=False, motivo=type(error).__name__), 503
    return jsonify(listo=True)
