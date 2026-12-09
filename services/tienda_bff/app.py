"""La tienda: un BFF en FastAPI, asíncrono, delante de los tres servicios.

    python -m services.tienda_bff.app

Es la cara pública: no sirve ningún contrato, solo los consume, todo con el
cliente asíncrono y en paralelo (`asyncio.gather`), también las acciones
(`acancelar`, H-10). Los errores de los servicios se responden solos
(`install_error_handlers`, H-18): su 400 campo a campo, 404, 503 si no
responden.
"""

import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import FastAPI, Query
from pydantic import BaseModel, Field
from remote_framework import configure
from remote_framework.client import client
from remote_framework.fastapi import install_error_handlers

from comun import topologia
from contratos import Catalogo, Inventario, Pedidos
from contratos.pedidos import Linea

configure(REMOTE_MODEL_SECURITY_PROFILE=topologia.perfil(),
          REMOTE_MODEL_DEADLINE=8,
          REMOTE_SERVICES=topologia.servicios_remotos(
              'tienda', ['catalogo', 'inventario', 'pedidos']))

C = {}


@asynccontextmanager
async def ciclo_de_vida(app):
    C['catalogo'] = client(Catalogo, asynchronous=True)
    C['inventario'] = client(Inventario, asynchronous=True)
    C['pedidos'] = client(Pedidos, asynchronous=True)
    yield
    for _nombre, c in C.items():
        cerrar = getattr(c.backend, 'aclose', None)
        if cerrar is not None:
            await cerrar()


app = install_error_handlers(FastAPI(title='tienda', lifespan=ciclo_de_vida))


# --- lecturas -------------------------------------------------------------------------

@app.get('/escaparate')
async def escaparate(buscar: str | None = None, precio_max: Decimal | None = None,
                     categoria: int | None = None):
    """Productos activos con lo que queda de cada uno: catálogo + inventario."""
    productos = C['catalogo'].Producto.objects.filter(activo=True).order_by('nombre')
    if buscar:
        productos = productos.search(buscar)
    if precio_max is not None:
        productos = productos.filter(precio__lte=precio_max)
    if categoria is not None:
        productos = productos.filter(categoria=categoria)
    lista, categorias = await asyncio.gather(
        _todos(productos), _todos(C['catalogo'].Categoria.objects.all()))
    skus = [p.sku for p in lista]
    existencias = {e.sku: e async for e in
                   C['inventario'].Existencia.objects.filter(sku__in=skus)} if skus else {}
    nombres = {c.id: c.nombre for c in categorias}
    return [{
        'id': p.id, 'sku': p.sku, 'nombre': p.nombre, 'precio': str(p.precio),
        'categoria': nombres.get(p.categoria),
        'disponible': (existencias[p.sku].cantidad - existencias[p.sku].reservada
                       if p.sku in existencias else 0),
    } for p in lista]


async def _todos(queryset):
    return [registro async for registro in queryset]


@app.get('/productos/{producto_id}')
async def producto(producto_id: int):
    p = await C['catalogo'].Producto.aget(producto_id)
    e, categoria = await asyncio.gather(
        C['inventario'].Existencia.aget(p.sku), C['catalogo'].Categoria.aget(p.categoria))
    return {'id': p.id, 'sku': p.sku, 'nombre': p.nombre, 'precio': str(p.precio),
            'categoria': categoria.nombre, 'etiquetas': p.etiquetas,
            'disponible': e.cantidad - e.reservada, 'almacen': e.almacen}


@app.get('/pedidos')
async def pedidos_de(cliente: str = Query(...)):
    lista = await _todos(C['pedidos'].Pedido.objects.filter(cliente=cliente)
                         .order_by('-creado'))
    return [_pedido(p) for p in lista]


def _pedido(p):
    # `p.detalle` son instancias de `Renglon`, el mensaje del contrato (H-05).
    return {'id': p.id, 'cliente': p.cliente, 'total': str(p.total), 'estado': p.estado,
            'creado': p.creado.isoformat(),
            'lineas': [{'producto': r.producto, 'sku': r.sku, 'cantidad': r.cantidad,
                        'precio_unitario': str(r.precio_unitario),
                        'subtotal': str(r.subtotal)} for r in p.detalle]}


# --- escrituras -----------------------------------------------------------------------

class LineaCompra(BaseModel):
    producto: int
    cantidad: int = 1


class Compra(BaseModel):
    cliente: str = Field(max_length=80)
    lineas: list[LineaCompra]


@app.post('/comprar', status_code=201)
async def comprar(compra: Compra):
    # Las líneas van como `Linea` del contrato: el cliente generado las juzga
    # antes de enviar y nombra la que falla (H-05).
    lineas = [Linea(**linea.model_dump()) for linea in compra.lineas]
    return _pedido(await C['pedidos'].Pedido.acreate(cliente=compra.cliente, lineas=lineas))


class Cancelacion(BaseModel):
    motivo: str = ''


@app.post('/pedidos/{pedido_id}/cancelar')
async def cancelar(pedido_id: int, cancelacion: Cancelacion):
    return _pedido(await C['pedidos'].Pedido.acancelar(pedido_id, motivo=cancelacion.motivo))


@app.get('/salud')
async def salud():
    """Cada servicio, preguntado en paralelo por su salud (`/_health` o
    `grpc.health.v1`, según el transporte; H-19)."""
    async def uno(nombre):
        try:
            await C[nombre].aping()
            return nombre, 'ok'
        except Exception as error:
            return nombre, type(error).__name__
    estado = dict(await asyncio.gather(uno('catalogo'), uno('inventario'), uno('pedidos')))
    return {'servicio': 'tienda', 'dependencias': estado,
            'transporte': {n: topologia.transporte(n) for n in estado}}


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=topologia.puerto('tienda'), log_level='warning')
