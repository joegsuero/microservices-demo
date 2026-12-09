"""Los modelos del catálogo, y uno remoto: la existencia, que vive en el inventario.

`Categoria` y `Producto` son tablas locales: el contrato `Catalogo` se sirve
desde ellas con `serve()`, que comprueba al arrancar que no contradicen al
contrato (tipos, nulos, longitudes).

`Existencia` es un `RemoteModel` declarado desde el contrato del inventario
(H-04, ADR-031 del framework): sus campos, su clave (`sku`), su URL y su
servicio salen de `contratos.inventario`, y usa el transporte de la sección
`inventario` de `REMOTE_SERVICES`, gRPC incluido. Lo que el contrato no
declara (un filtro, un valor fuera de rango) se rechaza antes de enviar, y sus
acciones son métodos: `existencia.reservar(cantidad=2)`.
"""

from django.db import models
from remote_framework.models import RemoteModel

from contratos import Inventario


class Categoria(models.Model):
    nombre = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ['id']


class Producto(models.Model):
    sku = models.CharField(max_length=32, unique=True)
    nombre = models.CharField(max_length=120)
    precio = models.DecimalField(max_digits=10, decimal_places=2)
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT)
    activo = models.BooleanField(default=True)
    etiquetas = models.JSONField(default=list)

    class Meta:
        ordering = ['id']


class Existencia(RemoteModel, contract=Inventario.Existencia):
    class Meta:
        verbose_name_plural = 'existencias'
