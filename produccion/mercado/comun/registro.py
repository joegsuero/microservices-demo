"""Registros en JSON, una línea por evento, con la correlación y la traza de la petición.

Lo que un agregador (Loki, CloudWatch, Datadog) necesita para unir las
líneas de una compra que cruzó cuatro servicios: el `correlation_id` que el
framework propaga (`X-Correlation-Id`) y el `trace_id` de OpenTelemetry.
El filtro de redacción del framework quita credenciales de las URL.
"""

from __future__ import annotations

import json
import logging
import logging.config
import os
from datetime import datetime, timezone

from remote_framework.context import current_caller, current_context

_SERVICIO = {'nombre': '?'}


class FormatoJSON(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        contexto = current_context()
        linea = {
            'ts': datetime.fromtimestamp(record.created, timezone.utc).isoformat(
                timespec='milliseconds'),
            'nivel': record.levelname,
            'servicio': _SERVICIO['nombre'],
            'logger': record.name,
            'mensaje': record.getMessage(),
        }
        if contexto.correlation_id:
            linea['correlacion'] = contexto.correlation_id
        if contexto.user_id:
            linea['usuario'] = contexto.user_id
        llamante = current_caller()
        if llamante:
            linea['llamante'] = llamante
        traza = _traza_actual()
        if traza:
            linea['traza'] = traza
        for clave, valor in getattr(record, 'datos', {}).items():
            linea[clave] = valor
        if record.exc_info:
            linea['excepcion'] = self.formatException(record.exc_info)
        return json.dumps(linea, ensure_ascii=False, default=str)


def _traza_actual() -> str | None:
    try:
        from opentelemetry import trace
    except ImportError:
        return None
    contexto = trace.get_current_span().get_span_context()
    return format(contexto.trace_id, '032x') if contexto.is_valid else None


def configurar(servicio: str) -> None:
    _SERVICIO['nombre'] = servicio
    nivel = os.environ.get('MERCADO_NIVEL_REGISTRO', 'INFO')
    logging.config.dictConfig({
        'version': 1,
        'disable_existing_loggers': False,
        'filters': {'redactar': {'()': 'remote_framework.logging.RedactingFilter'}},
        'formatters': {'json': {'()': FormatoJSON}},
        'handlers': {'salida': {'class': 'logging.StreamHandler', 'formatter': 'json',
                                'filters': ['redactar']}},
        'root': {'handlers': ['salida'], 'level': nivel},
        'loggers': {
            # Los registros de acceso de uvicorn y gunicorn ya los da el proxy.
            'uvicorn.access': {'level': 'WARNING'},
            'gunicorn.access': {'level': 'WARNING'},
        },
    })
