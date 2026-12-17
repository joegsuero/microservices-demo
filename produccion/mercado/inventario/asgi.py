"""Inventario por HTTP: la puerta ASGI del núcleo, sin framework web.

    uvicorn mercado.inventario.asgi:app --workers 2

La pasarela lee existencias por aquí. Sin FastAPI ni Starlette: es la
puerta mínima del framework, para comprobar que basta para un servicio real.
"""

from __future__ import annotations

from remote_framework.asgi import asgi_app
from remote_framework.serving import signed

from mercado.comun.configuracion import configurar
from mercado.contratos import Inventario

from .dominio import ACCIONES, HOOKS, store

configurar('inventario')

# La puerta ya aplica a sus rutas el plazo, el contexto y la firma: no hace
# falta envolverla en los middlewares, que son para las rutas propias.
app = asgi_app(Inventario, {'Existencia': store()}, authenticate=signed(),
               actions=ACCIONES, hooks=HOOKS)
