"""Las mismas funciones que `cliente_manual.py`, con el cliente generado del contrato.

Para comparar línea a línea (`bench/lineas.py`) y resultado a resultado
(`tests/test_manual.py`). La configuración (URL, clave, timeout,
reintentos) está en `REMOTE_SERVICES`, una vez por proceso.
"""


def producto(catalogo, producto_id):
    return catalogo.Producto.get(producto_id)


def productos_activos(catalogo, nombre_contiene=None, precio_max=None):
    consulta = catalogo.Producto.objects.filter(activo=True).order_by('nombre')
    if nombre_contiene:
        consulta = consulta.filter(nombre__icontains=nombre_contiene)
    if precio_max is not None:
        consulta = consulta.filter(precio__lte=precio_max)
    return list(consulta)


def existencias(inventario, skus):
    return list(inventario.Existencia.objects.filter(sku__in=skus))


def reservar(inventario, sku, cantidad):
    return inventario.Existencia.reservar(sku, cantidad=cantidad)


def liberar(inventario, sku, cantidad):
    return inventario.Existencia.liberar(sku, cantidad=cantidad)
