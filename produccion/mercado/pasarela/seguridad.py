"""Quién es el usuario final: un JWT de la pasarela, firmado con su propio secreto.

La pasarela es lo único expuesto. Emite el token al registrarse o entrar, y lo
comprueba con `bearer()` del framework (ADR-051): algoritmo fijado por el
servicio, `exp`, `iss`, `aud` y `sub` obligatorios, y un 401 con
`WWW-Authenticate`. Llama a los servicios firmando con su clave; el usuario
viaja como `X-User-Id` (ver P-14 en HALLAZGOS_PRODUCCION.md sobre qué protege
y qué no).

Con un proveedor de identidad (Keycloak, Auth0) en lugar de tokens propios,
`jwks_url=` sustituye a `secret=` y `emitir` desaparece.
"""

from __future__ import annotations

import os
import time

import jwt
from fastapi import Depends
from remote_framework.asgi import RemoteContextMiddleware
from remote_framework.bearer import BearerRefused, BearerVerifier
from remote_framework.fastapi import bearer
from remote_framework.secret import FileSecret, reveal

EMISOR = 'mercado-pasarela'
#: A quién va dirigido el token: sin `aud`, un token de este emisor valdría
#: en cualquier servicio que confiara en él.
AUDIENCIA = 'mercado'
DURACION_S = 3600

# Leído al arrancar (un fichero que no se puede leer detiene la pasarela) y
# releído por petición, para rotarlo sin reiniciar.
_SECRETO = FileSecret(os.environ['MERCADO_JWT_SECRETO_FICHERO'])
_OPCIONES = {'issuer': EMISOR, 'audience': AUDIENCIA, 'secret': _SECRETO}

verificador = BearerVerifier(**_OPCIONES)
token_valido = bearer(**_OPCIONES)


def emitir(cliente_id: int) -> str:
    ahora = int(time.time())
    return jwt.encode({'sub': str(cliente_id), 'iss': EMISOR, 'aud': AUDIENCIA, 'iat': ahora,
                       'exp': ahora + DURACION_S}, reveal(_SECRETO), algorithm='HS256')


class ContextoDeUsuario(RemoteContextMiddleware):
    """El usuario del contexto es el `sub` del token, no lo que diga un encabezado."""

    def get_user_id(self, scope):
        for nombre, valor in scope.get('headers', ()):
            if nombre == b'authorization':
                try:
                    return verificador.verify(valor.decode('latin-1'))
                except BearerRefused:
                    return None
        return None

    def get_tenant(self, scope):
        return None


async def usuario(sub: str = Depends(token_valido)) -> int:
    """El cliente del token. Sin token válido, `token_valido` ya respondió 401."""
    return int(sub)
