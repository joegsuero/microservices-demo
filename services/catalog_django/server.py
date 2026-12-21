"""Starts the catalog: Django over HTTP and the same contract over gRPC.

    python -m services.catalog_django.server

The tables are created, and seeded if empty. HTTP is served by werkzeug's
threaded WSGI server (enough for the demo; in production, gunicorn). The gRPC
server serves from the same tables with `DjangoStore`.
"""

import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'services.catalog_django.settings')

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402
from django.db import connection  # noqa: E402
from remote_framework.server import DjangoStore  # noqa: E402
from remote_framework.serving import signed  # noqa: E402

from common import seed, topology  # noqa: E402
from contracts import Catalog  # noqa: E402

from .products.models import Category, Product  # noqa: E402


def prepare_database():
    with connection.schema_editor() as editor:
        tables = connection.introspection.table_names()
        for model in (Category, Product):
            if model._meta.db_table not in tables:
                editor.create_model(model)
    if not Category.objects.exists():
        Category.objects.bulk_create(Category(**c) for c in seed.CATEGORIES)
        Product.objects.bulk_create(
            Product(**{('category_id' if k == 'category' else k): v for k, v in p.items()})
            for p in seed.PRODUCTS)


def start_grpc():
    from remote_framework import contract_of
    from remote_framework.grpc_server import grpc_server
    spec = contract_of(Catalog)
    return grpc_server(
        Catalog,
        {'Category': DjangoStore(spec.resource('Category'), Category.objects.all()),
         'Product': DjangoStore(spec.resource('Product'), Product.objects.all())},
        f'0.0.0.0:{topology.port("catalog", "grpc")}',
        authenticate=signed(keys=topology.incoming_keys('catalog')))


def main():
    call_command('check')
    prepare_database()
    grpc_door = start_grpc() if os.environ.get('SHOP_NO_GRPC') != '1' else None
    from werkzeug.serving import run_simple
    try:
        run_simple('0.0.0.0', topology.port('catalog'), get_wsgi_application(),
                   threaded=True, use_reloader=False)
    finally:
        if grpc_door is not None:
            grpc_door.stop(1)


if __name__ == '__main__':
    main()
