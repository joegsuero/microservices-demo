"""Ajustes del catálogo (Django). Un proyecto de un solo fichero de ajustes."""

import os

from comun import topologia

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATOS = os.environ.get('TIENDA_DATOS', '.datos')
os.makedirs(DATOS, exist_ok=True)

SECRET_KEY = 'demo-no-usar-en-produccion'
DEBUG = False
ALLOWED_HOSTS = ['*']
ROOT_URLCONF = 'services.catalogo_django.urls'
USE_TZ = True

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'rest_framework',
    'services.catalogo_django.productos',
]

MIDDLEWARE = [
    # Arriba del todo: lee request.body para verificar la firma.
    'remote_framework.middleware.RemoteSignatureMiddleware',
    'remote_framework.middleware.RemoteDeadlineMiddleware',
    'remote_framework.middleware.RemoteContextMiddleware',
    'django.middleware.common.CommonMiddleware',
]

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.path.join(DATOS, 'catalogo.sqlite3'),
        'OPTIONS': {'timeout': 15},
    }
}
DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

REST_FRAMEWORK = {
    # La autenticación es la firma (middleware); DRF no añade otra.
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.AllowAny'],
    'UNAUTHENTICATED_USER': None,
}

# --- remote_framework -----------------------------------------------------------

REMOTE_MODEL_SECURITY_PROFILE = topologia.perfil()
# Lado servidor: quién puede llamar al catálogo, con qué clave.
REMOTE_MODEL_SIGNING_KEYS = topologia.claves_entrantes('catalogo')
REMOTE_MODEL_SIGNATURE_REQUIRED_PREFIXES = ['/api/']
REMOTE_MODEL_DEADLINE = 10
# Lado cliente: el catálogo consulta el inventario.
REMOTE_SERVICES = topologia.servicios_remotos('catalogo', ['inventario'])
# El RemoteModel escrito a mano solo habla HTTP (H-04): su propia sección,
# con la URL HTTP aunque los demás clientes vayan por gRPC.
REMOTE_SERVICES['inventario_orm'] = dict(REMOTE_SERVICES['inventario'],
                                         url=topologia.url_http('inventario'))

LOGGING = {
    'version': 1,
    'handlers': {'consola': {'class': 'logging.StreamHandler'}},
    'loggers': {'remote_framework': {'handlers': ['consola'], 'level': 'WARNING'}},
}
