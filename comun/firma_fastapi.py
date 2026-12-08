"""Una dependencia de FastAPI que exige la firma HMAC del framework.

`contract_router(..., dependencies=[...])` deja la autenticación a FastAPI,
pero el framework no trae la dependencia que verifica sus propias firmas: las
puertas ASGI/WSGI tienen `serving.signed()`, FastAPI no. Esta la envuelve.
Ver HALLAZGOS.md, H-07.
"""

from fastapi import HTTPException, Request
from remote_framework.exceptions import SecurityError
from remote_framework.serving import Headers, signed
from remote_framework.serving import Request as PeticionContrato


def firma_requerida(claves):
    autenticar = signed(keys=claves)

    async def dependencia(request: Request):
        cuerpo = await request.body()      # Starlette lo guarda: la ruta lo vuelve a leer
        peticion = PeticionContrato(
            method=request.method, path=request.url.path,
            query_string=request.url.query, headers=Headers(request.headers.items()),
            body=cuerpo)
        try:
            request.state.llamante = autenticar(peticion)
        except SecurityError as error:
            raise HTTPException(status_code=401, detail=str(error))
    return dependencia
