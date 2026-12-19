"""La pasarela: la API pública de Mercado (FastAPI, asíncrona).

    uvicorn mercado.pasarela.app:app --workers 4

No tiene base de datos: compone llamadas a cuentas, catálogo, inventario y
pedidos con los clientes asíncronos del framework.
"""

from __future__ import annotations

import functools
import logging
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field
from remote_framework.asgi import RemoteDeadlineMiddleware
from remote_framework.exceptions import ObjectDoesNotExist
from remote_framework.fastapi import close_clients, install_error_handlers, remote_client

from mercado.comun.configuracion import configurar
from mercado.contratos import Catalogo, Cuentas, Inventario, Pedidos

from . import seguridad

configurar('pasarela')
logger = logging.getLogger('pasarela')

cuentas = remote_client(Cuentas)
catalogo = remote_client(Catalogo)
inventario = remote_client(Inventario)
pedidos = remote_client(Pedidos)


@asynccontextmanager
async def vida(app):
    yield
    await close_clients()


app = FastAPI(title='Mercado', version='1.0', lifespan=vida, docs_url='/docs')
install_error_handlers(app)
# El último añadido es el de fuera: el plazo envuelve al contexto.
app.add_middleware(seguridad.ContextoDeUsuario)
app.add_middleware(RemoteDeadlineMiddleware)


# --- cuentas ---------------------------------------------------------------------

class Registro(BaseModel):
    email: str
    nombre: str = Field(min_length=1, max_length=120)
    clave: str = Field(min_length=10, max_length=128)


class Credenciales(BaseModel):
    email: str
    clave: str


@app.post('/v1/registro', status_code=201)
async def registrar(datos: Registro, c=Depends(cuentas)):
    # Dos llamadas, no atómicas: el contrato no deja mandar la clave en el
    # alta sin exponerla en las lecturas (no hay campos de solo escritura, P-02).
    cliente = await c.Cliente.acreate(email=datos.email.lower(), nombre=datos.nombre)
    await c.Cliente.afijar_clave(cliente.id, clave=datos.clave)
    return {'id': cliente.id, 'email': cliente.email}


@app.post('/v1/sesiones')
async def iniciar_sesion(datos: Credenciales, c=Depends(cuentas)):
    try:
        cliente = await c.Cliente.objects.filter(email=datos.email.lower()).aget()
    except ObjectDoesNotExist:
        raise HTTPException(401, 'credenciales incorrectas')
    sesion = await c.Cliente.aautenticar(cliente.id, clave=datos.clave)
    if not sesion.valida:
        raise HTTPException(401, 'credenciales incorrectas')
    return {'token': seguridad.emitir(cliente.id), 'tipo': 'Bearer'}


@app.get('/v1/yo')
async def yo(usuario: int = Depends(seguridad.usuario), c=Depends(cuentas)):
    cliente = await c.Cliente.aget(usuario)
    return {'id': cliente.id, 'email': cliente.email, 'nombre': cliente.nombre}


# --- catálogo ----------------------------------------------------------------------

@app.get('/v1/productos')
async def productos(q: Optional[str] = None,
                    categoria: Optional[Literal['herramientas', 'jardin', 'cocina',
                                                'electricidad']] = None,
                    pagina: int = Query(1, ge=1, le=100),
                    cat=Depends(catalogo), inv=Depends(inventario)):
    consulta = cat.Producto.objects.filter(activo=True)
    if categoria:
        consulta = consulta.filter(categoria=categoria)
    if q:
        consulta = consulta.search(q)
    inicio = (pagina - 1) * 24
    lista = [p async for p in consulta.order_by('nombre')[inicio:inicio + 24]]
    skus = [p.sku for p in lista]
    existencias = ({e.sku: e async for e in inv.Existencia.objects.filter(sku__in=skus)}
                   if skus else {})
    return [{'id': p.id, 'sku': p.sku, 'nombre': p.nombre, 'precio': str(p.precio),
             'moneda': p.moneda, 'categoria': p.categoria,
             'disponible': _libre(existencias.get(p.sku))} for p in lista]


def _libre(existencia) -> int:
    return 0 if existencia is None else existencia.cantidad - existencia.reservada


@app.get('/v1/productos/{producto_id}')
async def producto(producto_id: int, cat=Depends(catalogo), inv=Depends(inventario)):
    p = await cat.Producto.aget(producto_id)
    try:
        e = await inv.Existencia.aget(p.sku)
    except Exception:       # sin existencia: se muestra agotado
        e = None
    return {'id': p.id, 'sku': p.sku, 'nombre': p.nombre, 'descripcion': p.descripcion,
            'precio': str(p.precio), 'moneda': p.moneda, 'disponible': _libre(e)}


# --- pedidos -----------------------------------------------------------------------

class LineaPedido(BaseModel):
    producto: int
    cantidad: int = Field(ge=1, le=50)


class NuevoPedido(BaseModel):
    lineas: list[LineaPedido] = Field(min_length=1, max_length=20)


def _pedido(p) -> dict:
    return {'id': p.id, 'estado': p.estado, 'total': str(p.total), 'moneda': p.moneda,
            'lineas': [r.as_dict() if hasattr(r, 'as_dict') else r for r in p.detalle],
            'creado': p.creado.isoformat() if p.creado else None,
            'motivo_cancelacion': p.motivo_cancelacion or None}


@app.post('/v1/pedidos', status_code=201)
async def crear_pedido(datos: NuevoPedido,
                       idempotency_key: str = Header(pattern=r'^[A-Za-z0-9_-]{8,64}$'),
                       usuario: int = Depends(seguridad.usuario), p=Depends(pedidos)):
    # La clave del cliente final es la referencia del pedido y la clave de
    # idempotencia de la llamada: un reintento de la app móvil no cobra dos veces.
    pedido = await p.Pedido.acreate(
        idempotency_key=f'{usuario}-{idempotency_key}', referencia=f'{usuario}-{idempotency_key}'[:64],
        cliente=usuario, lineas=[linea.model_dump() for linea in datos.lineas])
    return _pedido(pedido)


@app.get('/v1/pedidos')
async def mis_pedidos(usuario: int = Depends(seguridad.usuario), p=Depends(pedidos)):
    return [_pedido(x) async for x in
            p.Pedido.objects.filter(cliente=usuario).order_by('-creado')[:50]]


async def _mio(p, pedido_id: int, usuario: int):
    pedido = await p.Pedido.aget(pedido_id)
    if pedido.cliente != usuario:
        raise HTTPException(404, 'no existe')
    return pedido


@app.get('/v1/pedidos/{pedido_id}')
async def un_pedido(pedido_id: int, usuario: int = Depends(seguridad.usuario),
                    p=Depends(pedidos)):
    return _pedido(await _mio(p, pedido_id, usuario))


class Cancelacion(BaseModel):
    motivo: str = Field(min_length=1, max_length=200)


@app.post('/v1/pedidos/{pedido_id}/cancelar')
async def cancelar(pedido_id: int, datos: Cancelacion,
                   usuario: int = Depends(seguridad.usuario), p=Depends(pedidos)):
    await _mio(p, pedido_id, usuario)
    return _pedido(await p.Pedido.acancelar(pedido_id, motivo=datos.motivo))


# --- salud ---------------------------------------------------------------------------

@app.get('/salud/vivo')
async def vivo():
    return {'vivo': True}


@functools.cache
def _idempotencia():
    """El almacén de claves de la pasarela, el mismo cliente de Redis en cada sondeo."""
    from remote_framework.config import instance_from_setting
    return instance_from_setting('REMOTE_MODEL_IDEMPOTENCY_STORE')


@app.get('/salud/listo')
def listo():
    """Lista para tráfico: su Redis (nonces y claves de idempotencia) contesta.

    Solo lo suyo. Antes preguntaba a los cuatro servicios, y si caía uno el
    balanceador sacaba también a la pasarela, que aún podía servir el resto
    (ADR-048 del framework). Lo que falte de otro servicio ya se responde con
    503 y `X-Remote-Dependency: failed` en la ruta que lo necesita.
    """
    try:
        listo = _idempotencia().ready()
    except Exception as error:
        raise HTTPException(503, {'listo': False, 'motivo': type(error).__name__})
    if not listo:
        raise HTTPException(503, {'listo': False})
    return {'listo': True}
