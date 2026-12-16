"""La configuración de un servicio: un fichero por servicio y el entorno encima.

    MERCADO_CONFIG=config/pedidos.toml          el fichero (obligatorio)
    MERCADO_URL_<DESTINO>=http://...           cambia solo la `url` de un destino
    REMOTE_MODEL_*                              cualquier ajuste del framework

Por qué `MERCADO_URL_<DESTINO>`: el framework lee `REMOTE_SERVICES` del
entorno, pero entero (un JSON que sustituye al del fichero). Lo que cambia
entre entornos casi siempre es solo dónde vive cada servicio, y repetir en
cada despliegue las claves y los plazos de todos los destinos para cambiar
un host es la forma de que staging y producción diverjan. Ver
HALLAZGOS_PRODUCCION.md (P-05).
"""

from __future__ import annotations

import os

from remote_framework import configure
from remote_framework.config import FileSource, Source


class _ConUrlsDelEntorno(Source):
    """El fichero, con la `url` de cada destino sustituida si el entorno la da."""

    def __init__(self, ruta: str) -> None:
        self.fichero = FileSource(ruta)
        self.label = f'{ruta} + MERCADO_URL_*'

    def read(self) -> dict:
        datos = self.fichero.read()
        for destino, seccion in (datos.get('REMOTE_SERVICES') or {}).items():
            url = os.environ.get(f'MERCADO_URL_{destino.upper()}')
            if url:
                seccion['url'] = url
        return datos


def ruta_config(servicio: str) -> str:
    raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.environ.get('MERCADO_CONFIG') or os.path.join(raiz, 'config', f'{servicio}.toml')


def configurar(servicio: str, **ajustes) -> None:
    """Configura el framework para `servicio` y deja listos registros y trazas.

    Se llama una vez, al importar el módulo de la app y antes de construir
    ninguna puerta ni cliente: gunicorn y uvicorn importan la app en cada
    worker, así que cada worker se configura a sí mismo.
    """
    from . import observabilidad, registro
    registro.configurar(servicio)
    observabilidad.configurar(servicio)
    configure(_ConUrlsDelEntorno(ruta_config(servicio)), from_env=True, **ajustes)
