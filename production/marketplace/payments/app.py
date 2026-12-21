"""Payments: Flask, with the contract's blueprint and the framework's extension.

    gunicorn 'marketplace.payments.app:app' -w 2
"""

from __future__ import annotations

from flask import Flask
from remote_framework.flask import RemoteFramework, contract_blueprint
from remote_framework.serving import signed
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from marketplace.common import db
from marketplace.common.config import configure_service
from marketplace.contracts import Payments

from .domain import ACTIONS, HOOKS, charges

configure_service('payments')

app = Flask(__name__)
RemoteFramework(app)
app.register_blueprint(
    contract_blueprint(Payments, {'Charge': SQLAlchemyStore(Payments.Charge, charges,
                                                            db.LazyEngine())},
                       authenticate=signed(), hooks=HOOKS, actions=ACTIONS),
    url_prefix='/api')
# Ready for traffic: `/api/_ready`, from the framework, which checks the table
# and the Redis that holds nonces and idempotency keys.
