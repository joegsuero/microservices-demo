"""Dos reservas a la vez no venden de más, y ya no hace falta un store a medida.

`ResourceHandler.act()` lee el registro, llama a la implementación y escribe
lo que devuelve. Entre la lectura y la escritura otra petición puede leer el
mismo valor. La demo lo encontró (HALLAZGOS.md, H-09) y lo resolvía con
`StoreConCondicion`, un `SQLAlchemyStore` que escribía solo si `reservada`
seguía siendo la leída, y un bucle de reintentos ante su 409.

El framework lo hace ahora (ADR-024): escribe con
`update(pk, cambios, expected=<lo leído>)` y, si el registro cambió, repite la
acción. Aquí una tanda de reservas de 1 unidad contra 10 existencias, con el
`SQLAlchemyStore` tal cual:

- se confirman **exactamente 10**, y el resto recibe «solo hay 0»;
- un store cuyo `update` no acepta `expected` ya no puede servir acciones:
  el handler no arranca, en vez de vender de más en silencio.

La implementación duerme un poco entre leer y decidir: es la latencia que
tendría cualquier acción real, y lo que hace la ventana visible.
"""

import threading
import time

import pytest
import sqlalchemy as sa
from remote_framework import contract_of
from remote_framework.exceptions import ConfigurationError
from remote_framework.handler import HandlerError, InvalidInput, ResourceHandler
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from contratos import Inventario
from services.inventario_fastapi import dominio

RECURSO = contract_of(Inventario).resource('Existencia')
HILOS = 30


def _reservar_lento(registro, cantidad):
    time.sleep(0.02)
    return dominio.reservar(registro, cantidad)


def _tanda(store):
    handler = ResourceHandler(RECURSO, store, actions={
        'reservar': _reservar_lento, 'liberar': dominio.liberar})
    # Con 30 a la vez, alguna pierde la carrera más de 3 veces seguidas.
    handler.conflict_retries = HILOS
    confirmadas, agotadas, conflictos = [], [], []
    salida = threading.Barrier(HILOS)

    def uno():
        salida.wait()
        try:
            handler.act('X-1', 'reservar', {'cantidad': 1})
            confirmadas.append(1)
        except InvalidInput:
            agotadas.append(1)
        except HandlerError as error:
            assert error.status == 409
            conflictos.append(1)

    hilos = [threading.Thread(target=uno) for _ in range(HILOS)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    return len(confirmadas), store.get('X-1')['reservada'], len(agotadas), len(conflictos)


@pytest.fixture
def motor(tmp_path):
    motor = sa.create_engine(f'sqlite:///{tmp_path}/inv.sqlite3',
                             connect_args={'check_same_thread': False, 'timeout': 30})
    dominio.metadata.create_all(motor)
    with motor.begin() as c:
        c.execute(sa.insert(dominio.existencias), [{'sku': 'X-1', 'cantidad': 10}])
    return motor


def test_con_el_store_del_framework_nunca_se_vende_de_mas(motor):
    store = SQLAlchemyStore(RECURSO, dominio.existencias, motor)
    confirmadas, reservada, agotadas, conflictos = _tanda(store)
    assert confirmadas == reservada == 10
    assert agotadas + conflictos == HILOS - 10


def test_un_store_que_no_sabe_escribir_con_condicion_no_arranca(motor):
    class SinCondicion(SQLAlchemyStore):
        def update(self, pk, values):          # lo que tenía un store escrito "normal"
            return super().update(pk, values)

    with pytest.raises(ConfigurationError, match='second write would erase the first'):
        ResourceHandler(RECURSO, SinCondicion(RECURSO, dominio.existencias, motor),
                        actions={'reservar': dominio.reservar, 'liberar': dominio.liberar})
