"""A service's configuration: one file per service, with the environment on top.

    MARKETPLACE_CONFIG=config/orders.toml        the file (required)
    REMOTE_SERVICES__<TARGET>__URL=http://...    one key of one target
    REMOTE_MODEL_*                               any framework setting

What changes between environments is almost always only where each service
lives, so a deployment changes that and nothing else of the file.
"""

from __future__ import annotations

import os

from remote_framework import configure
from remote_framework.config import FileSource


def config_path(service: str) -> str:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.environ.get('MARKETPLACE_CONFIG') or os.path.join(root, 'config', f'{service}.toml')


def configure_service(service: str, **settings) -> None:
    """Configures the framework for `service` and sets up logs and traces.

    Called once, when the app module is imported and before any adapter or
    client is built: gunicorn and uvicorn import the app in every worker, so
    each worker configures itself.
    """
    from . import logs, observability
    logs.configure(service)
    observability.configure(service)
    configure(FileSource(config_path(service)), from_env=True, **settings)
