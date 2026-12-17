from __future__ import annotations

from django.db import models


class Cliente(models.Model):
    email = models.CharField(max_length=254, unique=True)
    nombre = models.CharField(max_length=120)
    direcciones = models.JSONField(default=list)
    acepta_correos = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)
    # Fuera del contrato: nunca sale por la red.
    clave_hash = models.CharField(max_length=256, default='')

    class Meta:
        app_label = 'clientes'
