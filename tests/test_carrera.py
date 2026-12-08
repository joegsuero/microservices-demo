"""Una acción del framework no es atómica: dos reservas a la vez venden de más.

`ResourceHandler.act()` lee el registro, llama a la implementación y escribe
los cambios que devuelve, en tres pasos sin transacción ni condición. Entre
la lectura y la escritura otra petición puede leer el mismo valor. Aquí se
lanza una tanda de reservas de 1 unidad contra 10 existencias:

- con el `SQLAlchemyStore` tal cual, se confirman **más de 10** (sobreventa);
- con `StoreConCondicion` (UPDATE ... WHERE reservada = <la leída>), se
  confirman **exactamente 10**, y las que perdieron la carrera reciben un 409
  que el llamante puede reintentar.

La implementación duerme un poco entre leer y decidir: es la latencia que
tendría cualquier acción real (consultar otro servicio, por ejemplo), y lo
que hace la ventana visible en una prueba. HALLAZGOS.md, H-09.
"""

import threading
import time

import pytest
import sqlalchemy as sa
from remote_framework import contract_of
from remote_framework.handler import HandlerError, InvalidInput, ResourceHandler
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from contratos import Inventario
from services.inventario_fastapi import dominio

RECURSO = contract_of(Inventario).resource('Existencia')
HILOS = 30


def _tanda(store, reintentos=0):
    def reservar_lento(registro, cantidad):
        time.sleep(0.02)
        return dominio.reservar(registro, cantidad)

    handler = ResourceHandler(RECURSO, store, actions={
        'reservar': reservar_lento, 'liberar': dominio.liberar})
    confirmadas, rechazadas, conflictos = [], [], []
    salida = threading.Barrier(HILOS)

    def uno():
        salida.wait()
        for _ in range(reintentos + 1):
            try:
                handler.act('X-1', 'reservar', {'cantidad': 1})
                confirmadas.append(1)
                return
            except InvalidInput:
                rechazadas.append(1)
                return
            except HandlerError as error:
                assert error.status == 409
                conflictos.append(1)
        # se acabaron los reintentos

    hilos = [threading.Thread(target=uno) for _ in range(HILOS)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    reservada = store.get('X-1')['reservada']
    return len(confirmadas), reservada, len(conflictos)


@pytest.fixture
def motor(tmp_path):
    motor = sa.create_engine(f'sqlite:///{tmp_path}/inv.sqlite3',
                             connect_args={'check_same_thread': False, 'timeout': 30})
    dominio.metadata.create_all(motor)
    with motor.begin() as c:
        c.execute(sa.insert(dominio.existencias), [{'sku': 'X-1', 'cantidad': 10}])
    return motor


def test_con_el_store_del_framework_se_vende_mas_de_lo_que_hay(motor):
    class SinCondicion(SQLAlchemyStore):
        def update(self, pk, values):
            values = dict(values)
            values.pop('_si', None)      # lo que haría una acción escrita "normal"
            return super().update(pk, values)

    confirmadas, reservada, _ = _tanda(SinCondicion(RECURSO, dominio.existencias, motor))
    # Más confirmaciones que existencias, y la columna no lo refleja:
    # cada escritura pisó a otra.
    assert confirmadas > 10
    assert reservada < confirmadas


def test_con_el_update_condicional_nunca_se_vende_de_mas(motor):
    store = dominio.StoreConCondicion(RECURSO, dominio.existencias, motor)
    confirmadas, reservada, conflictos = _tanda(store, reintentos=HILOS)
    assert confirmadas == reservada == 10
    assert conflictos > 0            # hubo carrera, y se detectó
