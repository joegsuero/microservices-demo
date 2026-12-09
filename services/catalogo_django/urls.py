"""Rutas del catálogo: el contrato bajo /api/, y dos informes que llaman al inventario."""

from django.http import JsonResponse
from django.urls import include, path
from remote_framework.server import serve

from comun import topologia
from contratos import Catalogo, Inventario

from .productos.models import Categoria, Existencia, Producto


def stock_bajo(request):
    """Productos activos con menos de `umbral` unidades disponibles.

    Con el cliente generado del contrato: funciona por HTTP o por gRPC según
    `TIENDA_TRANSPORTE_INVENTARIO`, sin cambiar una línea.
    """
    from remote_framework.client import client
    umbral = int(request.GET.get('umbral', 5))
    inventario = client(Inventario)
    productos = {p.sku: p for p in Producto.objects.filter(activo=True)}
    bajos = [e for e in inventario.Existencia.objects.filter(sku__in=list(productos))
             if e.cantidad - e.reservada < umbral]
    return JsonResponse({'transporte': topologia.transporte('inventario'), 'productos': [
        {'sku': e.sku, 'nombre': productos[e.sku].nombre, 'disponible': e.cantidad - e.reservada}
        for e in bajos]})


def stock_bajo_orm(request):
    """Lo mismo, con el `RemoteModel` de Django declarado desde el contrato:
    por el mismo transporte que el cliente generado (H-04)."""
    umbral = int(request.GET.get('umbral', 5))
    productos = {p.sku: p for p in Producto.objects.filter(activo=True)}
    bajos = [e for e in Existencia.objects.filter(sku__in=list(productos))
             if e.cantidad - e.reservada < umbral]
    backend = type(Existencia.objects.get_backend()).__name__
    return JsonResponse({'transporte': topologia.transporte('inventario'),
                         'backend': backend, 'productos': [
        {'sku': e.sku, 'nombre': productos[e.sku].nombre, 'disponible': e.cantidad - e.reservada}
        for e in bajos]})


def salud(request):
    return JsonResponse({'servicio': 'catalogo', 'framework': 'django',
                         'productos': Producto.objects.count()})


urlpatterns = [
    path('api/', include(serve(Catalogo, Categoria=Categoria.objects.all(),
                               Producto=Producto.objects.all()))),
    path('reportes/stock-bajo/', stock_bajo),
    path('reportes/stock-bajo-orm/', stock_bajo_orm),
    path('salud', salud),
]
