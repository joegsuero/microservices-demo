"""Los modelos del catálogo, y uno remoto: la existencia, que vive en el inventario.

`Categoria` y `Producto` son tablas locales: el contrato `Catalogo` se sirve
desde ellas con `serve()`, que comprueba al arrancar que no contradicen al
contrato (tipos, nulos, longitudes).

`Existencia` es un `RemoteModel` escrito a mano. El framework todavía no sabe
generarlo del contrato (`RemoteModel(contract=...)` sigue pendiente), así que
aquí se repite la declaración de `contratos.inventario` campo a campo, y nada
avisa si las dos se separan; y solo habla HTTP, así que tiene su propia
sección de `REMOTE_SERVICES`. HALLAZGOS.md, H-04. El cliente generado
(`client(Inventario)`, en `urls.py`) no tiene ninguno de los dos problemas.
"""

from django.db import models
from remote_framework.models import RemoteModel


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


class Existencia(RemoteModel):
    # No `primary_key=True`: la clave de Django de un RemoteModel es su
    # `remote_id`, y la clave remota se nombra con `pk_field` (H-04).
    sku = models.CharField(max_length=32)
    cantidad = models.IntegerField()
    reservada = models.IntegerField()
    almacen = models.CharField(max_length=10)
    actualizado = models.DateTimeField(null=True)

    pk_field = 'sku'
    remote_service = 'inventario_orm'      # su sección es siempre HTTP
    remote_endpoint = 'v1/existencias/'

    class Meta:
        managed = False
