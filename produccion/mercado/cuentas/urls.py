from __future__ import annotations

from django.db import connection
from django.http import JsonResponse
from django.urls import include, path
from remote_framework.server import serve

from mercado.contratos import Cuentas

from .acciones import ACCIONES
from .clientes.models import Cliente


def listo(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('select 1')
    except Exception as error:
        return JsonResponse({'listo': False, 'motivo': type(error).__name__}, status=503)
    return JsonResponse({'listo': True})


urlpatterns = [
    path('api/', include(serve(Cuentas, Cliente=Cliente.objects.all(), actions=ACCIONES))),
    path('salud/listo', listo),
]
