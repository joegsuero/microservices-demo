"""Ajustes de Django para cuentas.

Los ajustes del framework vienen del mismo `config/cuentas.toml` que usan
los demás servicios. `configure()` no se puede usar con Django (sus ajustes
mandan), así que el fichero se lee con `FileSource` y se vuelca aquí (P-04).
"""

from __future__ import annotations

import os

from remote_framework.config import FileSource

from mercado.comun import observabilidad, registro
from mercado.comun.configuracion import ruta_config

registro.configurar('cuentas')
observabilidad.configurar('cuentas')

globals().update(FileSource(ruta_config('cuentas')).read())
for _nombre, _valor in os.environ.items():
    if _nombre.startswith('REMOTE_MODEL_'):
        raise RuntimeError(f'{_nombre}: en Django el entorno no se lee; va en el fichero')

with open(os.environ['DJANGO_SECRET_KEY_FICHERO'], encoding='utf-8') as _f:
    SECRET_KEY = _f.read().strip()
DEBUG = False
ALLOWED_HOSTS = os.environ.get('DJANGO_ALLOWED_HOSTS', 'cuentas,localhost').split(',')
USE_TZ = True
ROOT_URLCONF = 'mercado.cuentas.urls'
WSGI_APPLICATION = 'mercado.cuentas.wsgi.application'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'rest_framework',
    'mercado.cuentas.clientes',
]

MIDDLEWARE = [
    'remote_framework.middleware.RemoteSignatureMiddleware',
    'remote_framework.middleware.RemoteContextMiddleware',
    'remote_framework.middleware.RemoteDeadlineMiddleware',
    'django.middleware.common.CommonMiddleware',
]
# La salud no lleva firma: la piden el orquestador y el balanceador.
REMOTE_MODEL_SIGNATURE_REQUIRED_PREFIXES = ['/api/v1/']

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': [],
    'UNAUTHENTICATED_USER': None,
}

if os.environ.get('MERCADO_BD_URL', '').startswith('sqlite'):
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3',
                             'NAME': os.environ['MERCADO_BD_URL'].split('///', 1)[1]}}
else:
    with open(os.environ['MERCADO_BD_CLAVE_FICHERO'], encoding='utf-8') as _f:
        _clave = _f.read().strip()
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST': os.environ.get('MERCADO_BD_HOST', 'postgres'),
        'NAME': os.environ['MERCADO_BD_NOMBRE'],
        'USER': os.environ['MERCADO_BD_USUARIO'],
        'PASSWORD': _clave,
        'CONN_MAX_AGE': 60,
        'CONN_HEALTH_CHECKS': True,
    }}

PASSWORD_HASHERS = ['django.contrib.auth.hashers.PBKDF2PasswordHasher']
