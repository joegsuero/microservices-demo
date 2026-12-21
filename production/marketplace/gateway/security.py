"""Who the end user is: a gateway JWT, signed with its own secret.

The gateway is the only thing exposed. It issues the token on sign-up or
sign-in, and checks it with the framework's `bearer()`: algorithm fixed by the
service, `exp`, `iss`, `aud` and `sub` required, and a 401 with
`WWW-Authenticate`. It calls the services signing with its key; the user
travels as `X-User-Id` (see P-14 in docs/findings/PRODUCTION_FINDINGS.md on what that
protects and what it doesn't).

With an identity provider (Keycloak, Auth0) instead of our own tokens,
`jwks_url=` replaces `secret=` and `issue` goes away.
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

ISSUER = 'marketplace-gateway'
#: Who the token is for: without `aud`, a token from this issuer would be
#: valid in any service that trusted it.
AUDIENCE = 'marketplace'
LIFETIME_S = 3600

# Read at startup (a file that can't be read stops the gateway) and read
# again per request, so it can be rotated without a restart.
_SECRET = FileSecret(os.environ['MARKETPLACE_JWT_SECRET_FILE'])
_OPTIONS = {'issuer': ISSUER, 'audience': AUDIENCE, 'secret': _SECRET}

verifier = BearerVerifier(**_OPTIONS)
valid_token = bearer(**_OPTIONS)


def issue(customer_id: int) -> str:
    now = int(time.time())
    return jwt.encode({'sub': str(customer_id), 'iss': ISSUER, 'aud': AUDIENCE, 'iat': now,
                       'exp': now + LIFETIME_S}, reveal(_SECRET), algorithm='HS256')


class UserContext(RemoteContextMiddleware):
    """The context's user is the token's `sub`, not whatever a header says."""

    def get_user_id(self, scope):
        for name, value in scope.get('headers', ()):
            if name == b'authorization':
                try:
                    return verifier.verify(value.decode('latin-1'))
                except BearerRefused:
                    return None
        return None

    def get_tenant(self, scope):
        return None


async def user(sub: str = Depends(valid_token)) -> int:
    """The token's customer. Without a valid token, `valid_token` has already answered 401."""
    return int(sub)
