"""JSON logs, one line per event, with the request's correlation and trace.

What an aggregator (Loki, CloudWatch, Datadog) needs to join the lines of a
purchase that crossed four services: the `correlation_id` the framework
propagates (`X-Correlation-Id`), the OpenTelemetry `trace_id`, the caller and
the user. The framework provides all of it: `ContextFilter` on every line and
`JsonFormatter` to write it. This module used to do it by hand. The redacting
filter strips credentials from URLs.

A line's own data goes in `extra={'data': {...}}`.
"""

from __future__ import annotations

import logging.config
import os


def configure(service: str) -> None:
    level = os.environ.get('MARKETPLACE_LOG_LEVEL', 'INFO')
    logging.config.dictConfig({
        'version': 1,
        'disable_existing_loggers': False,
        'filters': {'redact': {'()': 'remote_framework.logging.RedactingFilter'},
                    'context': {'()': 'remote_framework.logging.ContextFilter'}},
        'formatters': {'json': {'()': 'remote_framework.logging.JsonFormatter',
                                'service': service}},
        'handlers': {'stdout': {'class': 'logging.StreamHandler', 'formatter': 'json',
                                'filters': ['redact', 'context']}},
        'root': {'handlers': ['stdout'], 'level': level},
        'loggers': {
            # The proxy already gives uvicorn's and gunicorn's access logs.
            'uvicorn.access': {'level': 'WARNING'},
            'gunicorn.access': {'level': 'WARNING'},
        },
    })
