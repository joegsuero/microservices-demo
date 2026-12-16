"""Las acciones de Cliente: fijar y comprobar la clave, que el contrato no expone."""

from __future__ import annotations

from django.contrib.auth.hashers import check_password, make_password

from .clientes.models import Cliente


def fijar_clave(registro, clave):
    # El framework solo escribe los cambios que la acción devuelve, y la
    # columna del hash no está en el contrato: se escribe aquí directamente.
    Cliente.objects.filter(pk=registro['id']).update(clave_hash=make_password(clave))
    return None


def autenticar(registro, clave):
    guardado = Cliente.objects.filter(pk=registro['id']).values_list('clave_hash', flat=True)
    return {'valida': bool(guardado and guardado[0] and check_password(clave, guardado[0]))}


ACCIONES = {'Cliente': {'fijar_clave': fijar_clave, 'autenticar': autenticar}}
