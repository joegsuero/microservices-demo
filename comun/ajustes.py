"""Configurar el framework en un proceso sin Django (FastAPI, Flask, scripts).

El framework lee la configuración de `django.conf.settings` y, sin Django, de
un objeto global (`remote_framework.config.AGNOSTIC_SETTINGS`) que no tiene
API pública para escribirse. Además, `RemoteSettings(**kwargs)` ignora en
silencio una clave mal escrita. `configurar()` es lo que falta: escribe en ese
objeto y rechaza los nombres que no existen. Ver HALLAZGOS.md, H-01.
"""

from remote_framework.config import AGNOSTIC_SETTINGS, RemoteSettings
from remote_framework.exceptions import ConfigurationError


def configurar(**ajustes):
    """`configurar(REMOTE_SERVICES={...}, REMOTE_MODEL_SECURITY_PROFILE='dev')`."""
    desconocidos = sorted(n for n in ajustes if not hasattr(RemoteSettings, n))
    if desconocidos:
        raise ConfigurationError(
            f"ajustes desconocidos: {', '.join(desconocidos)}. El framework los "
            f"ignoraría y quedaría en vigor el valor por defecto")
    for nombre, valor in ajustes.items():
        setattr(AGNOSTIC_SETTINGS, nombre, valor)
