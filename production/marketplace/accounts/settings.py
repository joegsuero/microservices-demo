"""Django settings for accounts.

The framework settings come from the same `config/accounts.toml` the other
services use, with the environment on top. Django reads its own settings
first, so here it is `load_settings()` and not `configure()`.
"""

from __future__ import annotations

import os

from remote_framework.django import load_settings

from marketplace.common import logs, observability
from marketplace.common.config import config_path

logs.configure('accounts')
observability.configure('accounts')

load_settings(config_path('accounts'), globals(), from_env=True)

with open(os.environ['DJANGO_SECRET_KEY_FILE'], encoding='utf-8') as _f:
    SECRET_KEY = _f.read().strip()
DEBUG = False
ALLOWED_HOSTS = os.environ.get('DJANGO_ALLOWED_HOSTS', 'accounts,localhost').split(',')
USE_TZ = True
ROOT_URLCONF = 'marketplace.accounts.urls'
WSGI_APPLICATION = 'marketplace.accounts.wsgi.application'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'rest_framework',
    'marketplace.accounts.customers',
]

MIDDLEWARE = [
    'remote_framework.middleware.RemoteSignatureMiddleware',
    'remote_framework.middleware.RemoteContextMiddleware',
    'remote_framework.middleware.RemoteDeadlineMiddleware',
    'django.middleware.common.CommonMiddleware',
]
# Health checks carry no signature: the orchestrator and the load balancer ask for them.
REMOTE_MODEL_SIGNATURE_REQUIRED_PREFIXES = ['/api/v1/']

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': [],
    'UNAUTHENTICATED_USER': None,
}

if os.environ.get('MARKETPLACE_DB_URL', '').startswith('sqlite'):
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3',
                             'NAME': os.environ['MARKETPLACE_DB_URL'].split('///', 1)[1]}}
else:
    with open(os.environ['MARKETPLACE_DB_PASSWORD_FILE'], encoding='utf-8') as _f:
        _password = _f.read().strip()
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST': os.environ.get('MARKETPLACE_DB_HOST', 'postgres'),
        'NAME': os.environ['MARKETPLACE_DB_NAME'],
        'USER': os.environ['MARKETPLACE_DB_USER'],
        'PASSWORD': _password,
        'CONN_MAX_AGE': 60,
        'CONN_HEALTH_CHECKS': True,
    }}

PASSWORD_HASHERS = ['django.contrib.auth.hashers.PBKDF2PasswordHasher']
