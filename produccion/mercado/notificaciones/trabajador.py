"""El trabajador de notificaciones: saca eventos de Redis y manda correos.

    python -m mercado.notificaciones.trabajador

Cada evento lleva el contexto de la petición que lo creó (`capture()` en
pedidos): con `restore()` el correo y sus llamadas a cuentas y pedidos
quedan en la misma traza y con la misma correlación que el alta.

Entrega al menos una vez: el evento pasa a una lista de "en curso" con
`BLMOVE` y se quita al terminar; uno que falla vuelve a la cola hasta tres
veces y luego va a `mercado:eventos:muertos`. El id del evento evita
mandar dos veces el mismo correo (clave `mercado:notificado:<id>`).
"""

from __future__ import annotations

import json
import logging
import os
import signal
import smtplib
import threading
from email.message import EmailMessage

import redis
from remote_framework.concurrency import restore
from remote_framework.exceptions import RemoteModelException

from mercado.comun.configuracion import configurar

from .modelos import Cliente, Pedido

logger = logging.getLogger('notificaciones')
COLA, EN_CURSO, MUERTOS = 'mercado:eventos', 'mercado:eventos:en-curso', 'mercado:eventos:muertos'
INTENTOS = 3


def _redis() -> redis.Redis:
    with open(os.environ['MERCADO_REDIS_URL_FICHERO'], encoding='utf-8') as f:
        return redis.Redis.from_url(f.read().strip(), socket_timeout=10)


def _correo(destino: str, asunto: str, cuerpo: str) -> None:
    mensaje = EmailMessage()
    mensaje['From'] = os.environ.get('MERCADO_CORREO_REMITENTE', 'mercado@ejemplo.invalid')
    mensaje['To'] = destino
    mensaje['Subject'] = asunto
    mensaje.set_content(cuerpo)
    host, _, puerto = os.environ.get('MERCADO_SMTP', 'mailpit:1025').partition(':')
    with smtplib.SMTP(host, int(puerto or 25), timeout=10) as smtp:
        smtp.send_message(mensaje)


def atender(evento: dict) -> None:
    datos = evento['datos']
    with restore(datos.get('contexto')):
        pedido = Pedido.objects.get(pk=datos['pedido'])
        cliente = Cliente.objects.get(pk=pedido.cliente)
        if not cliente.acepta_correos:
            logger.info('cliente sin correos', extra={'datos': {'evento': evento['id']}})
            return
        if evento['tipo'] == 'pedido_confirmado':
            asunto = f'Pedido {pedido.id} confirmado'
            cuerpo = (f'Hola {cliente.saludo()}, recibimos tu pedido de {pedido.total} '
                      f'{pedido.moneda}.\n')
        elif evento['tipo'] == 'pedido_cancelado':
            asunto = f'Pedido {pedido.id} cancelado'
            cuerpo = f'Hola {cliente.saludo()}, cancelamos tu pedido. Motivo: {pedido.motivo_cancelacion}\n'
        else:
            logger.info('evento ignorado', extra={'datos': {'tipo': evento['tipo']}})
            return
        _correo(cliente.email, asunto, cuerpo)
        logger.info('correo enviado', extra={'datos': {'evento': evento['id'],
                                                       'pedido': pedido.id}})


def main() -> None:
    configurar('notificaciones')
    r = _redis()
    parar = threading.Event()
    for senal in (signal.SIGTERM, signal.SIGINT):
        signal.signal(senal, lambda *_: parar.set())
    # Lo que quedó a medias de una vida anterior vuelve a la cola.
    while r.lmove(EN_CURSO, COLA, 'RIGHT', 'LEFT'):
        pass
    logger.info('notificaciones en marcha')
    while not parar.is_set():
        try:
            crudo = r.blmove(COLA, EN_CURSO, 2, 'RIGHT', 'LEFT')
        except redis.RedisError:
            logger.exception('redis no responde')
            parar.wait(1.0)
            continue
        if crudo is None:
            continue
        evento = json.loads(crudo)
        hecho = f'mercado:notificado:{evento["id"]}'
        try:
            if not r.exists(hecho):
                atender(evento)
                r.set(hecho, 1, ex=7 * 24 * 3600)
        except (RemoteModelException, OSError) as error:
            evento['intentos'] = evento.get('intentos', 0) + 1
            destino = MUERTOS if evento['intentos'] >= INTENTOS else COLA
            logger.warning('evento fallido', extra={'datos': {
                'evento': evento['id'], 'intentos': evento['intentos'],
                'error': type(error).__name__}})
            r.lpush(destino, json.dumps(evento))
        except Exception:
            logger.exception('evento inválido', extra={'datos': {'evento': evento.get('id')}})
            r.lpush(MUERTOS, crudo)
        r.lrem(EN_CURSO, 1, crudo)


if __name__ == '__main__':
    main()
