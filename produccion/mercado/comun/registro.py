"""Registros en JSON, una línea por evento, con la correlación y la traza de la petición.

Lo que un agregador (Loki, CloudWatch, Datadog) necesita para unir las
líneas de una compra que cruzó cuatro servicios: el `correlation_id` que el
framework propaga (`X-Correlation-Id`), el `trace_id` de OpenTelemetry, quién
llama y el usuario. Todo lo pone el framework (ADR-049): `ContextFilter` en
cada línea y `JsonFormatter` para escribirla. Antes, este módulo lo hacía a
mano. El filtro de redacción quita credenciales de las URL.

Los datos propios de una línea van en `extra={'data': {...}}`.
"""

from __future__ import annotations

import logging.config
import os


def configurar(servicio: str) -> None:
    nivel = os.environ.get('MERCADO_NIVEL_REGISTRO', 'INFO')
    logging.config.dictConfig({
        'version': 1,
        'disable_existing_loggers': False,
        'filters': {'redactar': {'()': 'remote_framework.logging.RedactingFilter'},
                    'contexto': {'()': 'remote_framework.logging.ContextFilter'}},
        'formatters': {'json': {'()': 'remote_framework.logging.JsonFormatter',
                                'service': servicio}},
        'handlers': {'salida': {'class': 'logging.StreamHandler', 'formatter': 'json',
                                'filters': ['redactar', 'contexto']}},
        'root': {'handlers': ['salida'], 'level': nivel},
        'loggers': {
            # Los registros de acceso de uvicorn y gunicorn ya los da el proxy.
            'uvicorn.access': {'level': 'WARNING'},
            'gunicorn.access': {'level': 'WARNING'},
        },
    })
