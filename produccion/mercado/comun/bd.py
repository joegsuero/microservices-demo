"""La base de datos de un servicio: Postgres, con la contraseña en un secreto montado.

    MERCADO_BD_HOST, MERCADO_BD_NOMBRE, MERCADO_BD_USUARIO
    MERCADO_BD_CLAVE_FICHERO   el fichero del secreto (/run/secrets/...)
    MERCADO_BD_URL             o la URL entera (pruebas: sqlite:///...)

El motor se crea la primera vez que se pide, no al importar: gunicorn
importa la app en el maestro y luego hace fork, y un pool de conexiones
abierto antes del fork se comparte entre workers, que es como dos procesos
acaban escribiendo en el mismo socket.
"""

from __future__ import annotations

import os
import threading

import sqlalchemy as sa

_motor: dict[str, sa.Engine] = {}
_cerrojo = threading.Lock()


def url() -> sa.URL | str:
    if os.environ.get('MERCADO_BD_URL'):
        return os.environ['MERCADO_BD_URL']
    with open(os.environ['MERCADO_BD_CLAVE_FICHERO'], encoding='utf-8') as fichero:
        clave = fichero.read().strip()
    return sa.URL.create('postgresql+psycopg', username=os.environ['MERCADO_BD_USUARIO'],
                         password=clave, host=os.environ.get('MERCADO_BD_HOST', 'postgres'),
                         database=os.environ['MERCADO_BD_NOMBRE'])


def motor() -> sa.Engine:
    pid = str(os.getpid())
    with _cerrojo:
        if pid not in _motor:
            destino = url()
            if str(destino).startswith('sqlite'):
                _motor[pid] = sa.create_engine(destino,
                                               connect_args={'check_same_thread': False})
            else:
                _motor[pid] = sa.create_engine(destino, pool_size=5, max_overflow=5,
                                               pool_pre_ping=True, pool_recycle=1800)
        return _motor[pid]


class MotorPerezoso:
    """Se comporta como el motor, pero lo crea en el primer uso (en el worker, no en el maestro).

    `SQLAlchemyStore` recibe un motor al construirse, y la puerta se
    construye al importar la app, en el maestro de gunicorn.
    """

    def __getattr__(self, nombre):
        return getattr(motor(), nombre)
