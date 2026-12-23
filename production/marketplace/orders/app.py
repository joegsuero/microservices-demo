"""Orders: Flask, with the framework's extension and the contract's blueprint.

    gunicorn 'marketplace.orders.app:app' -w 3
"""

from __future__ import annotations

from flask import Flask

from marketplace.common import db
from marketplace.common.config import configure_service
from marketplace.contracts import Orders

configure_service('orders')

from remote_framework.flask import RemoteFramework, contract_blueprint  # noqa: E402
from remote_framework.serving import signed  # noqa: E402
from remote_framework.sqlalchemy_store import SQLAlchemyStore  # noqa: E402

from .domain import ACTIONS, HOOKS, orders  # noqa: E402

app = Flask(__name__)
remote = RemoteFramework(app)
app.register_blueprint(
    contract_blueprint(Orders, {'Order': SQLAlchemyStore(Orders.Order, orders, db.engine())},
                       authenticate=signed(), hooks=HOOKS, actions=ACTIONS),
    url_prefix='/api')
# Ready for traffic: `/api/_ready`, from the framework, which checks the table
# and the Redis that holds nonces and idempotency keys.
