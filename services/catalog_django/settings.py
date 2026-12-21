"""Catalog settings (Django). A project with a single settings file."""

import os

from common import topology

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get('SHOP_DATA', '.data')
os.makedirs(DATA, exist_ok=True)

SECRET_KEY = 'demo-do-not-use-in-production'
DEBUG = False
ALLOWED_HOSTS = ['*']
ROOT_URLCONF = 'services.catalog_django.urls'
USE_TZ = True

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'rest_framework',
    'services.catalog_django.products',
]

MIDDLEWARE = [
    # At the very top: it reads request.body to verify the signature.
    'remote_framework.middleware.RemoteSignatureMiddleware',
    'remote_framework.middleware.RemoteDeadlineMiddleware',
    'remote_framework.middleware.RemoteContextMiddleware',
    'django.middleware.common.CommonMiddleware',
]

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.path.join(DATA, 'catalog.sqlite3'),
        'OPTIONS': {'timeout': 15},
    }
}
DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

REST_FRAMEWORK = {
    # Authentication is the signature (middleware); DRF adds none of its own.
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.AllowAny'],
    'UNAUTHENTICATED_USER': None,
}

# --- remote_framework -----------------------------------------------------------

REMOTE_MODEL_SECURITY_PROFILE = topology.profile()
# Server side: who may call the catalog, and with which key.
REMOTE_MODEL_SIGNING_KEYS = topology.incoming_keys('catalog')
REMOTE_MODEL_SIGNATURE_REQUIRED_PREFIXES = ['/api/']
REMOTE_MODEL_DEADLINE = 10
# Client side: the catalog queries the inventory.
# One section for both the generated client and the `Stock` RemoteModel:
# both go over the transport it names (H-04).
REMOTE_SERVICES = topology.remote_services('catalog', ['inventory'])

LOGGING = {
    'version': 1,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'loggers': {'remote_framework': {'handlers': ['console'], 'level': 'WARNING'}},
}
