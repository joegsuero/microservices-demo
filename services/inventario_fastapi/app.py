"""Inventario: FastAPI + SQLAlchemy, servido por HTTP y por gRPC desde el mismo contrato.

    python -m services.inventario_fastapi.app

- HTTP: `contract_router` del framework bajo `/api`, autenticado con la firma
  HMAC (dependencia `comun.firma_fastapi`).
- gRPC: la puerta del prototipo (`grpc_puente`), sobre el mismo store y las
  mismas acciones, arrancada en el `lifespan`.
"""

import os
from contextlib import asynccontextmanager

import sqlalchemy as sa
from fastapi import Depends, FastAPI
from remote_framework.fastapi import contract_router
from remote_framework.serving import signed

from comun import semilla, topologia
from comun.ajustes import configurar
from comun.firma_fastapi import firma_requerida
from contratos import Inventario

from .dominio import ACCIONES, StoreConCondicion, existencias, metadata

CLAVES = topologia.claves_entrantes('inventario')
configurar(REMOTE_MODEL_SECURITY_PROFILE=topologia.perfil(),
           REMOTE_MODEL_SIGNING_KEYS=CLAVES,
           REMOTE_MODEL_DEADLINE=10)


def _motor():
    datos = os.environ.get('TIENDA_DATOS', '.datos')
    os.makedirs(datos, exist_ok=True)
    motor = sa.create_engine(f'sqlite:///{datos}/inventario.sqlite3',
                             connect_args={'check_same_thread': False, 'timeout': 15})
    metadata.create_all(motor)
    with motor.begin() as conexion:
        if conexion.execute(sa.select(sa.func.count()).select_from(existencias)).scalar_one() == 0:
            conexion.execute(sa.insert(existencias), semilla.EXISTENCIAS)
    return motor


motor = _motor()
store = StoreConCondicion(Inventario.Existencia, existencias, motor)




# --- las puertas -------------------------------------------------------------------

_grpc = {}


@asynccontextmanager
async def ciclo_de_vida(app):
    if os.environ.get('TIENDA_SIN_GRPC') != '1':
        from grpc_puente.servidor import servidor_grpc
        _grpc['servidor'] = servidor_grpc(
            Inventario, {'Existencia': store},
            f'0.0.0.0:{topologia.puerto("inventario", "grpc")}',
            authenticate=signed(keys=CLAVES), actions=ACCIONES)
    yield
    if 'servidor' in _grpc:
        _grpc.pop('servidor').stop(1)


app = FastAPI(title='inventario', lifespan=ciclo_de_vida)
app.include_router(
    contract_router(Inventario, {'Existencia': store}, actions=ACCIONES,
                    dependencies=[Depends(firma_requerida(CLAVES))]),
    prefix='/api')

@app.get('/salud')
def salud():
    with motor.connect() as conexion:
        total = conexion.execute(sa.select(sa.func.count()).select_from(existencias)).scalar_one()
    return {'servicio': 'inventario', 'framework': 'fastapi', 'existencias': total,
            'grpc': 'servidor' in _grpc}


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=topologia.puerto('inventario'), log_level='warning')
