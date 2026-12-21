"""A service's configuration: one file per service, with the environment on top.

    MARKETPLACE_CONFIG=config/orders.toml        the file (required)
    MARKETPLACE_URL_<TARGET>=http://...          changes only a target's `url`
    REMOTE_MODEL_*                               any framework setting

Why `MARKETPLACE_URL_<TARGET>`: the framework reads `REMOTE_SERVICES` from
the environment, but whole (a JSON that replaces the one in the file). What
changes between environments is almost always only where each service lives,
and repeating every target's keys and timeouts in each deployment just to
change a host is how staging and production drift apart. See
docs/findings/PRODUCTION_FINDINGS.md (P-05).
"""

from __future__ import annotations

import os

from remote_framework import configure
from remote_framework.config import FileSource, Source


class _WithUrlsFromEnv(Source):
    """The file, with each target's `url` replaced if the environment gives one."""

    def __init__(self, path: str) -> None:
        self.file = FileSource(path)
        self.label = f'{path} + MARKETPLACE_URL_*'

    def read(self) -> dict:
        data = self.file.read()
        for target, section in (data.get('REMOTE_SERVICES') or {}).items():
            url = os.environ.get(f'MARKETPLACE_URL_{target.upper()}')
            if url:
                section['url'] = url
        return data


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
    configure(_WithUrlsFromEnv(config_path(service)), from_env=True, **settings)
