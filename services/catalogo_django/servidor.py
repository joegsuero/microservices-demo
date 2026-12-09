"""Arranca el catálogo: Django por HTTP y el mismo contrato por gRPC.

    python -m services.catalogo_django.servidor

La tabla se crea y se siembra si está vacía. HTTP lo sirve el servidor WSGI
de werkzeug con hilos (suficiente para la demo; en producción, gunicorn). El
servidor gRPC sirve desde las mismas tablas con `DjangoStore`.
"""

import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'services.catalogo_django.settings')

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402
from django.db import connection  # noqa: E402
from remote_framework.server import DjangoStore  # noqa: E402
from remote_framework.serving import signed  # noqa: E402

from comun import semilla, topologia  # noqa: E402
from contratos import Catalogo  # noqa: E402

from .productos.models import Categoria, Producto  # noqa: E402


def preparar_base():
    with connection.schema_editor() as editor:
        tablas = connection.introspection.table_names()
        for modelo in (Categoria, Producto):
            if modelo._meta.db_table not in tablas:
                editor.create_model(modelo)
    if not Categoria.objects.exists():
        Categoria.objects.bulk_create(Categoria(**c) for c in semilla.CATEGORIAS)
        Producto.objects.bulk_create(
            Producto(**{('categoria_id' if k == 'categoria' else k): v for k, v in p.items()})
            for p in semilla.PRODUCTOS)


def arrancar_grpc():
    from remote_framework import contract_of
    from remote_framework.grpc_server import grpc_server
    spec = contract_of(Catalogo)
    return grpc_server(
        Catalogo,
        {'Categoria': DjangoStore(spec.resource('Categoria'), Categoria.objects.all()),
         'Producto': DjangoStore(spec.resource('Producto'), Producto.objects.all())},
        f'0.0.0.0:{topologia.puerto("catalogo", "grpc")}',
        authenticate=signed(keys=topologia.claves_entrantes('catalogo')))


def main():
    call_command('check')
    preparar_base()
    grpc_servidor = arrancar_grpc() if os.environ.get('TIENDA_SIN_GRPC') != '1' else None
    from werkzeug.serving import run_simple
    try:
        run_simple('0.0.0.0', topologia.puerto('catalogo'), get_wsgi_application(),
                   threaded=True, use_reloader=False)
    finally:
        if grpc_servidor is not None:
            grpc_servidor.stop(1)


if __name__ == '__main__':
    main()
