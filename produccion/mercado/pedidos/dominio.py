"""Pedidos: la tabla, la bandeja de salida de eventos y la saga del alta."""

from __future__ import annotations

import json
import uuid
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import sqlalchemy as sa
from remote_framework.concurrency import capture
from remote_framework.exceptions import RemoteNotFound
from remote_framework.flask import remote_client
from remote_framework.handler import InvalidInput
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from mercado.contratos import Catalogo, Cuentas, Inventario, Pagos

logger = logging.getLogger('pedidos')

metadata = sa.MetaData()
pedidos = sa.Table(
    'pedidos', metadata,
    sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
    sa.Column('referencia', sa.String(64), nullable=False, unique=True),
    sa.Column('cliente', sa.Integer, nullable=False, index=True),
    sa.Column('lineas', sa.JSON, nullable=False),
    sa.Column('detalle', sa.JSON, nullable=False),
    sa.Column('total', sa.Numeric(12, 2), nullable=False),
    sa.Column('moneda', sa.String(3), nullable=False),
    sa.Column('estado', sa.String(12), nullable=False),
    sa.Column('cobro', sa.Integer, nullable=False),
    sa.Column('motivo_cancelacion', sa.String(200), nullable=False),
    sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
)

#: Bandeja de salida (patrón outbox): el evento se escribe en la misma
#: transacción que el pedido, y `relevo.py` lo publica después. Sin esto, un
#: pedido guardado cuya publicación falla no se notifica nunca, y una
#: publicación hecha antes de guardar notifica un pedido que no existe.
salida = sa.Table(
    'eventos_salida', metadata,
    sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
    sa.Column('tipo', sa.String(40), nullable=False),
    sa.Column('datos', sa.JSON, nullable=False),
    sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
    sa.Column('publicado', sa.DateTime(timezone=True), nullable=True, index=True),
)


def _ahora():
    return datetime.now(timezone.utc)


def _evento(tipo: str, **datos) -> dict:
    contexto = capture()
    # El plazo de la petición HTTP no es el del correo que se manda después:
    # `capture()` lo lleva siempre y no hay forma de pedirle que no (P-11).
    contexto.pop('deadline_ms', None)
    return {'tipo': tipo, 'datos': dict(datos, contexto=contexto), 'creado': _ahora()}


class PedidoStore(SQLAlchemyStore):
    """El store del framework, más el evento en la misma transacción.

    Hace falta subclasear: un hook corre fuera de la transacción del store,
    y `SQLAlchemyStore` no deja añadir filas a la suya (P-09). Copia las
    pocas líneas de `create` y `update` del framework.
    """

    def create(self, values: dict[str, Any]) -> dict[str, Any]:
        evento = values.pop('_evento', None)
        with self.engine.begin() as conexion:
            resultado = conexion.execute(sa.insert(self.table).values(**self._in(values)))
            pk = resultado.inserted_primary_key[0]
            if evento:
                evento['datos']['pedido'] = pk
                conexion.execute(sa.insert(salida).values(**evento))
        return self.get(pk)

    def update(self, pk, values, expected=None):
        evento = values.pop('_evento', None)
        if evento is None:
            return super().update(pk, values, expected)
        condicion = [self._pk == pk] + [
            self.table.c[n] == v for n, v in self._in(
                {n: v for n, v in (expected or {}).items()
                 if not self.resource.field(n).stored_as_json}).items()]
        with self.engine.begin() as conexion:
            hecho = conexion.execute(sa.update(self.table).where(*condicion)
                                     .values(**self._in(values))).rowcount
            if hecho:
                evento['datos']['pedido'] = pk
                conexion.execute(sa.insert(salida).values(**evento))
        if not hecho:
            from remote_framework.handler import Conflict
            if expected and self.get(pk) is not None:
                raise Conflict(f'Pedido {pk} cambió mientras se leía')
            return None
        return self.get(pk)


# --- los clientes: los de la app Flask (RemoteFramework), uno por servicio ----------

def cuentas():
    return remote_client(Cuentas)


def catalogo():
    return remote_client(Catalogo)


def inventario():
    return remote_client(Inventario)


def pagos():
    return remote_client(Pagos)


# --- el alta: una saga con compensación ------------------------------------------------

def al_crear(valores):
    """Cliente, precios, reservas y cobro; si algo falla, se deshace lo hecho.

    Cada paso remoto lleva una clave de idempotencia derivada de la
    `referencia`: si quien llama repite el alta (un timeout, un reintento de
    la pasarela), las reservas y el cobro no se repiten.
    """
    ref = valores['referencia']
    lineas = valores['lineas']
    if not lineas:
        raise InvalidInput({'lineas': ['un pedido tiene al menos una línea']})
    ids = [linea['producto'] for linea in lineas]
    if len(set(ids)) != len(ids):
        raise InvalidInput({'lineas': ['un producto aparece en más de una línea']})

    try:
        cuentas().Cliente.get(valores['cliente'])
    except RemoteNotFound:
        raise InvalidInput({'cliente': [f'no existe el cliente {valores["cliente"]}']}) from None

    productos = {p.id: p for p in catalogo().Producto.objects.filter(id__in=ids)}
    problemas = [f'línea {n}: el producto {i} no existe' if i not in productos else
                 f'línea {n}: {productos[i].nombre} no está a la venta'
                 for n, i in enumerate(ids, 1)
                 if i not in productos or not productos[i].activo]
    if problemas:
        raise InvalidInput({'lineas': problemas})
    monedas = {productos[i].moneda for i in ids}
    if len(monedas) > 1:
        raise InvalidInput({'lineas': ['todas las líneas tienen que ser de la misma moneda']})

    detalle = [{'producto': p.id, 'sku': p.sku, 'nombre': p.nombre,
                'cantidad': linea['cantidad'], 'precio_unitario': p.precio,
                'subtotal': p.precio * linea['cantidad']}
               for linea in lineas for p in [productos[linea['producto']]]]
    total = sum(r['subtotal'] for r in detalle)

    # Las claves de cada paso son de este intento, no del pedido: si el alta
    # falla y se compensa, y quien llama la repite con la misma clave, una
    # clave por pedido devolvería la reserva ya liberada como si siguiera
    # hecha y el pedido saldría confirmado sin stock (P-12).
    intento = f'{ref}-{uuid.uuid4().hex[:8]}'
    reservadas, cobro = [], None
    try:
        for r in detalle:
            inventario().Existencia.reservar(r['sku'], cantidad=r['cantidad'], pedido=ref,
                                             idempotency_key=f'{intento}-reservar-{r["sku"]}')
            reservadas.append(r)
        cobro = pagos().Cobro.create(pedido=ref, cliente=valores['cliente'], importe=total,
                                     moneda=monedas.pop(), idempotency_key=f'{intento}-cobro')
        yield dict(valores, detalle=detalle, total=total, moneda=cobro.moneda, cobro=cobro.id,
                   creado=_ahora(),
                   _evento=_evento('pedido_confirmado', referencia=ref))
    except BaseException:
        logger.warning('alta de pedido fallida; se compensa',
                       extra={'datos': {'referencia': ref, 'reservadas': len(reservadas),
                                        'cobrado': cobro is not None}})
        _compensar(intento, ref, reservadas, cobro)
        raise
    logger.info('pedido confirmado', extra={'datos': {'referencia': ref, 'total': str(total)}})


def _compensar(intento, ref, reservadas, cobro):
    """Deshace lo hecho. Cada paso por separado: un fallo no impide los demás.

    Si el cobro no contestó (un timeout), pudo hacerse igual: se busca por
    la referencia. Uno que pagos termine después de esta búsqueda lo
    reembolsa la conciliación (`conciliar_cobros`).
    """
    cobros = [cobro] if cobro is not None else []
    if cobro is None:
        try:
            cobros = list(pagos().Cobro.objects.filter(pedido=ref, estado='autorizado'))
        except Exception:
            logger.exception('no se pudo buscar el cobro; queda para conciliación',
                             extra={'datos': {'referencia': ref}})
    for c in cobros:
        try:
            pagos().Cobro.reembolsar(c.id, idempotency_key=f'{intento}-reembolso-{c.id}')
        except Exception:
            logger.exception('no se pudo reembolsar; queda para conciliación',
                             extra={'datos': {'referencia': ref, 'cobro': c.id}})
    for r in reservadas:
        try:
            inventario().Existencia.liberar(r['sku'], cantidad=r['cantidad'], pedido=ref,
                                            idempotency_key=f'{intento}-liberar-{r["sku"]}')
        except Exception:
            # Sin registro de reservas por pedido en inventario, esto no se
            # puede conciliar después: es la fuga que el framework no evita (P-13).
            logger.exception('no se pudo liberar; stock retenido',
                             extra={'datos': {'referencia': ref, 'sku': r['sku']}})


def conciliar_cobros(conexion, segundos: float = 120) -> int:
    """Reembolsa cobros autorizados cuyo pedido no existe o está cancelado.

    Lo corre el relevo cada minuto. Es lo que una saga durable haría sola:
    aquí hay que escribirla a mano porque la compensación del hook vive en
    memoria (P-13).
    """
    limite = datetime.now(timezone.utc) - timedelta(seconds=segundos)
    vivos = {fila.referencia for fila in conexion.execute(
        sa.select(pedidos.c.referencia).where(pedidos.c.estado != 'cancelado'))}
    hechos = 0
    for c in pagos().Cobro.objects.filter(estado='autorizado'):
        if c.pedido in vivos or c.creado > limite:
            continue
        pagos().Cobro.reembolsar(c.id, idempotency_key=f'conciliacion-{c.id}')
        logger.warning('cobro huérfano reembolsado', extra={'datos': {'cobro': c.id,
                                                                     'referencia': c.pedido}})
        hechos += 1
    return hechos


# --- acciones ---------------------------------------------------------------------------

def cancelar(registro, motivo=''):
    if registro['estado'] == 'cancelado':
        return None
    if registro['estado'] != 'confirmado':
        raise InvalidInput({'estado': [f'un pedido {registro["estado"]} no se puede cancelar']})
    ref = registro['referencia']
    # Puede correr más de una vez (si el registro cambió entre leer y escribir,
    # el framework la repite): por eso cada paso lleva su clave.
    pagos().Cobro.reembolsar(registro['cobro'], idempotency_key=f'{ref}-reembolso')
    for r in registro['detalle']:
        inventario().Existencia.liberar(r['sku'], cantidad=r['cantidad'], pedido=ref,
                                        idempotency_key=f'{ref}-liberar-{r["sku"]}')
    return {'estado': 'cancelado', 'motivo_cancelacion': motivo,
            '_evento': _evento('pedido_cancelado', referencia=ref)}


def despachar(registro):
    if registro['estado'] == 'despachado':
        return None
    if registro['estado'] != 'confirmado':
        raise InvalidInput({'estado': [f'un pedido {registro["estado"]} no se despacha']})
    ref = registro['referencia']
    for r in registro['detalle']:
        inventario().Existencia.confirmar(r['sku'], cantidad=r['cantidad'], pedido=ref,
                                          idempotency_key=f'{ref}-confirmar-{r["sku"]}')
    return {'estado': 'despachado'}


HOOKS = {'Pedido': {'create': al_crear}}
ACCIONES = {'Pedido': {'cancelar': cancelar, 'despachar': despachar}}


def publicar_pendientes(conexion, enviar, lote: int = 100) -> int:
    """Publica eventos de la bandeja; los marca como publicados en la misma transacción."""
    filas = conexion.execute(
        sa.select(salida).where(salida.c.publicado.is_(None)).order_by(salida.c.id)
        .limit(lote).with_for_update(skip_locked=True)).all()
    for fila in filas:
        enviar(json.dumps({'id': fila.id, 'tipo': fila.tipo, 'datos': fila.datos},
                          default=str))
        conexion.execute(sa.update(salida).where(salida.c.id == fila.id)
                         .values(publicado=_ahora()))
    return len(filas)
