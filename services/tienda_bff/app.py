"""La tienda: un BFF en FastAPI, asíncrono, delante de los tres servicios.

    python -m services.tienda_bff.app

Es la cara pública: no sirve ningún contrato, solo los consume. Las lecturas
son asíncronas y en paralelo (`asyncio.gather`); las acciones van en un hilo
porque el cliente generado no tiene versión async de las acciones (H-10).
"""

import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from remote_framework.exceptions import (
    RemoteConnectionError,
    RemoteNotFound,
    RemoteServerError,
    RemoteValidationError,
)
from remote_framework.resilience import CircuitOpen

from comun import topologia
from comun.ajustes import configurar
from comun.conexion import conectar
from contratos import Catalogo, Inventario, Pedidos

configurar(REMOTE_MODEL_SECURITY_PROFILE=topologia.perfil(),
           REMOTE_MODEL_DEADLINE=8,
           REMOTE_SERVICES=topologia.servicios_remotos(
               'tienda', ['catalogo', 'inventario', 'pedidos']))

C = {}


@asynccontextmanager
async def ciclo_de_vida(app):
    C['catalogo'] = conectar(Catalogo, asincrono=True)
    C['inventario'] = conectar(Inventario, asincrono=True)
    C['pedidos'] = conectar(Pedidos, asincrono=True)
    # Las acciones y los PATCH solo existen en síncrono: un segundo cliente.
    C['pedidos_sync'] = conectar(Pedidos)
    yield
    for _nombre, c in C.items():
        cerrar = getattr(c.backend, 'aclose', None)
        if cerrar is not None:
            await cerrar()


app = FastAPI(title='tienda', lifespan=ciclo_de_vida)


def _error(error):
    """Una excepción del framework como respuesta HTTP de la tienda."""
    if isinstance(error, RemoteValidationError):
        return HTTPException(400, detail=error.error_dict or error.messages)
    if isinstance(error, RemoteNotFound):
        return HTTPException(404, detail='no existe')
    if isinstance(error, (RemoteConnectionError, RemoteServerError, CircuitOpen)):
        return HTTPException(503, detail=f'un servicio no responde ({type(error).__name__})')
    return HTTPException(502, detail=str(error))


# --- lecturas -------------------------------------------------------------------------

@app.get('/escaparate')
async def escaparate(buscar: str | None = None, precio_max: Decimal | None = None,
                     categoria: int | None = None):
    """Productos activos con lo que queda de cada uno: catálogo + inventario."""
    productos = C['catalogo'].Producto.objects.filter(activo=True).order_by('nombre')
    if buscar:
        # `search=` no se puede pedir desde el cliente generado (H-16).
        productos = productos.filter(nombre__icontains=buscar)
    if precio_max is not None:
        productos = productos.filter(precio__lte=precio_max)
    if categoria is not None:
        productos = productos.filter(categoria=categoria)
    try:
        lista, categorias = await asyncio.gather(
            _todos(productos), _todos(C['catalogo'].Categoria.objects.all()))
        skus = [p.sku for p in lista]
        existencias = {e.sku: e async for e in
                       C['inventario'].Existencia.objects.filter(sku__in=skus)} if skus else {}
    except Exception as error:
        raise _error(error)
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
    try:
        p = await C['catalogo'].Producto.aget(producto_id)
        e, categoria = await asyncio.gather(
            C['inventario'].Existencia.aget(p.sku), C['catalogo'].Categoria.aget(p.categoria))
    except Exception as error:
        raise _error(error)
    return {'id': p.id, 'sku': p.sku, 'nombre': p.nombre, 'precio': str(p.precio),
            'categoria': categoria.nombre, 'etiquetas': p.etiquetas,
            'disponible': e.cantidad - e.reservada, 'almacen': e.almacen}


@app.get('/pedidos')
async def pedidos_de(cliente: str = Query(...)):
    try:
        lista = await _todos(C['pedidos'].Pedido.objects.filter(cliente=cliente)
                             .order_by('-creado'))
    except Exception as error:
        raise _error(error)
    return [_pedido(p) for p in lista]


def _pedido(p):
    return {'id': p.id, 'cliente': p.cliente, 'producto': p.producto, 'sku': p.sku,
            'cantidad': p.cantidad, 'total': str(p.total), 'estado': p.estado,
            'creado': p.creado.isoformat()}


# --- escrituras -----------------------------------------------------------------------

class Compra(BaseModel):
    cliente: str = Field(max_length=80)
    producto: int
    cantidad: int = 1


@app.post('/comprar', status_code=201)
async def comprar(compra: Compra):
    try:
        pedido = await C['pedidos'].Pedido.acreate(**compra.model_dump())
    except Exception as error:
        raise _error(error)
    return _pedido(pedido)


class Cancelacion(BaseModel):
    motivo: str = ''


@app.post('/pedidos/{pedido_id}/cancelar')
async def cancelar(pedido_id: int, cancelacion: Cancelacion):
    try:
        pedido = await asyncio.to_thread(C['pedidos_sync'].Pedido.cancelar, pedido_id,
                                         motivo=cancelacion.motivo)
    except Exception as error:
        raise _error(error)
    return _pedido(pedido)


@app.get('/salud')
async def salud():
    """Cada servicio, consultado en paralelo con su cliente."""
    async def uno(nombre, consulta):
        try:
            await consulta
            return nombre, 'ok'
        except Exception as error:
            return nombre, type(error).__name__
    estado = dict(await asyncio.gather(
        uno('catalogo', C['catalogo'].Categoria.objects.limit(1).acount()),
        uno('inventario', C['inventario'].Existencia.objects.limit(1).acount()),
        uno('pedidos', C['pedidos'].Pedido.objects.limit(1).acount())))
    return {'servicio': 'tienda', 'dependencias': estado,
            'transporte': {n: topologia.transporte(n) for n in estado}}


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=topologia.puerto('tienda'), log_level='warning')
