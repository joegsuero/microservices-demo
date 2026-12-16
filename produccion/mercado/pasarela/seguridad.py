"""Quién es el usuario final: un JWT de la pasarela, firmado con su propio secreto.

La pasarela es lo único expuesto. Comprueba el token y llama a los servicios
firmando con su clave; el usuario viaja como `X-User-Id` (ver P-14 en
HALLAZGOS_PRODUCCION.md sobre qué protege y qué no).
"""

from __future__ import annotations

import os
import time
from typing import Optional

import jwt
from fastapi import Header, HTTPException
from remote_framework.asgi import RemoteContextMiddleware

EMISOR = 'mercado-pasarela'
DURACION_S = 3600


def _secreto() -> str:
    with open(os.environ['MERCADO_JWT_SECRETO_FICHERO'], encoding='utf-8') as f:
        return f.read().strip()


def emitir(cliente_id: int) -> str:
    ahora = int(time.time())
    return jwt.encode({'sub': str(cliente_id), 'iss': EMISOR, 'iat': ahora,
                       'exp': ahora + DURACION_S}, _secreto(), algorithm='HS256')


def leer(token: str) -> Optional[str]:
    try:
        datos = jwt.decode(token, _secreto(), algorithms=['HS256'], issuer=EMISOR,
                           options={'require': ['exp', 'sub', 'iss']})
    except jwt.PyJWTError:
        return None
    return datos['sub']


def _del_encabezado(valor: Optional[str]) -> Optional[str]:
    if valor and valor.lower().startswith('bearer '):
        return leer(valor[7:].strip())
    return None


class ContextoDeUsuario(RemoteContextMiddleware):
    """El usuario del contexto es el `sub` del token, no lo que diga un encabezado."""

    def get_user_id(self, scope):
        for nombre, valor in scope.get('headers', ()):
            if nombre == b'authorization':
                return _del_encabezado(valor.decode('latin-1'))
        return None

    def get_tenant(self, scope):
        return None


async def usuario(authorization: Optional[str] = Header(default=None)) -> int:
    sub = _del_encabezado(authorization)
    if sub is None:
        raise HTTPException(401, 'falta un token válido', headers={'WWW-Authenticate': 'Bearer'})
    return int(sub)
