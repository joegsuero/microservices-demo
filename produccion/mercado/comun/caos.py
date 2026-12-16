"""Fallos inyectables en caliente, para las pruebas de resiliencia del sistema en marcha.

Un servicio lee `mercado:caos:<servicio>` de Redis (JSON) antes de un paso que
quiera poder romper: `{"latencia_ms": 1500, "fallo": 0.3}`. Sin Redis o sin
clave, no hace nada. Nunca se activa en producción: solo si
`MERCADO_CAOS=1` está en el entorno del contenedor.
"""

from __future__ import annotations

import json
import os
import random
import time

_cliente = {}


def _redis():
    if 'r' not in _cliente:
        import redis
        with open(os.environ['MERCADO_REDIS_URL_FICHERO'], encoding='utf-8') as f:
            _cliente['r'] = redis.Redis.from_url(f.read().strip(), socket_timeout=0.5)
    return _cliente['r']


def ajustes(servicio: str) -> dict:
    if os.environ.get('MERCADO_CAOS') != '1':
        return {}
    try:
        crudo = _redis().get(f'mercado:caos:{servicio}')
    except Exception:
        return {}
    return json.loads(crudo) if crudo else {}


def quizas_fallar(servicio: str, error: type[Exception] = RuntimeError) -> None:
    a = ajustes(servicio)
    if a.get('latencia_ms'):
        time.sleep(a['latencia_ms'] / 1000)
    if a.get('fallo') and random.random() < a['fallo']:
        raise error(f'fallo inyectado en {servicio}')
