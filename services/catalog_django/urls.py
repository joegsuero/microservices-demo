"""Catalog routes: the contract under /api/, and two reports that call the inventory."""

from django.http import JsonResponse
from django.urls import include, path
from remote_framework.server import serve

from common import topology
from contracts import Catalog, Inventory

from .products.models import Category, Product, Stock


def low_stock(request):
    """Active products with fewer than `threshold` units available.

    With the contract's generated client: it works over HTTP or gRPC depending
    on `SHOP_TRANSPORT_INVENTORY`, without changing a line.
    """
    from remote_framework.client import client
    threshold = int(request.GET.get('threshold', 5))
    inventory = client(Inventory)
    products = {p.sku: p for p in Product.objects.filter(active=True)}
    low = [s for s in inventory.Stock.objects.filter(sku__in=list(products))
           if s.quantity - s.reserved < threshold]
    return JsonResponse({'transport': topology.transport('inventory'), 'products': [
        {'sku': s.sku, 'name': products[s.sku].name, 'available': s.quantity - s.reserved}
        for s in low]})


def low_stock_orm(request):
    """The same, with the Django `RemoteModel` declared from the contract:
    over the same transport as the generated client (H-04)."""
    threshold = int(request.GET.get('threshold', 5))
    products = {p.sku: p for p in Product.objects.filter(active=True)}
    low = [s for s in Stock.objects.filter(sku__in=list(products))
           if s.quantity - s.reserved < threshold]
    backend = type(Stock.objects.get_backend()).__name__
    return JsonResponse({'transport': topology.transport('inventory'),
                         'backend': backend, 'products': [
        {'sku': s.sku, 'name': products[s.sku].name, 'available': s.quantity - s.reserved}
        for s in low]})


def health(request):
    return JsonResponse({'service': 'catalog', 'framework': 'django',
                         'products': Product.objects.count()})


urlpatterns = [
    path('api/', include(serve(Catalog, Category=Category.objects.all(),
                               Product=Product.objects.all()))),
    path('reports/low-stock/', low_stock),
    path('reports/low-stock-orm/', low_stock_orm),
    path('health', health),
]
