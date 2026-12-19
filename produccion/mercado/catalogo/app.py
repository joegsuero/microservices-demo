"""Catálogo: FastAPI sobre Postgres.

    uvicorn mercado.catalogo.app:app --workers 2
"""

from __future__ import annotations

from fastapi import Depends, FastAPI
from remote_framework.fastapi import contract_router, signed
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from mercado.comun import bd
from mercado.comun.configuracion import configurar
from mercado.contratos import Catalogo

from .dominio import HOOKS, productos

configurar('catalogo')

app = FastAPI(title='catalogo', docs_url='/api/docs', openapi_url='/api/openapi.json')
app.include_router(
    contract_router(Catalogo, {'Producto': SQLAlchemyStore(Catalogo.Producto, productos,
                                                           bd.MotorPerezoso())},
                    hooks=HOOKS, dependencies=[Depends(signed())]),
    prefix='/api')
# Lista para tráfico: `/api/_ready`, del framework (ADR-048), que pregunta a la
# tabla y al Redis de nonces e idempotencia. `/api/_health` solo dice que vive.
