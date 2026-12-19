from __future__ import annotations

from django.urls import include, path
from remote_framework.server import serve

from mercado.contratos import Cuentas

from .acciones import ACCIONES
from .clientes.models import Cliente

# Lista para tráfico: `api/_ready`, que `serve()` sirve (ADR-048 del framework)
# y que pregunta a la tabla de clientes.
urlpatterns = [
    path('api/', include(serve(Cuentas, Cliente=Cliente.objects.all(), actions=ACCIONES))),
]
