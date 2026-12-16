import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mercado.cuentas.settings')

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
