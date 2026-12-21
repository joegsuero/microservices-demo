"""Catalog: FastAPI on Postgres.

    uvicorn marketplace.catalog.app:app --workers 2
"""

from __future__ import annotations

from fastapi import Depends, FastAPI
from remote_framework.fastapi import contract_router, signed
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from marketplace.common import db
from marketplace.common.config import configure_service
from marketplace.contracts import Catalog

from .domain import HOOKS, products

configure_service('catalog')

app = FastAPI(title='catalog', docs_url='/api/docs', openapi_url='/api/openapi.json')
app.include_router(
    contract_router(Catalog, {'Product': SQLAlchemyStore(Catalog.Product, products,
                                                         db.LazyEngine())},
                    hooks=HOOKS, dependencies=[Depends(signed())]),
    prefix='/api')
# Ready for traffic: `/api/_ready`, from the framework, which checks the table
# and the Redis that holds nonces and idempotency keys. `/api/_health` only says it is alive.
