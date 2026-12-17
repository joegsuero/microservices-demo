"""Catálogo: FastAPI sobre Postgres.

    uvicorn mercado.catalogo.app:app --workers 2
"""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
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


@app.get('/salud/listo')
def listo():
    """Lista para tráfico: la base de datos contesta. `/api/_health` solo dice que vive."""
    try:
        with bd.motor().connect() as conexion:
            conexion.execute(sa.text('select 1'))
    except Exception as error:
        return JSONResponse({'listo': False, 'motivo': type(error).__name__}, status_code=503)
    return {'listo': True}
