"""Inventory: FastAPI + SQLAlchemy, served over HTTP and gRPC from the same contract.

    python -m services.inventory_fastapi.app

- HTTP: the framework's `contract_router` under `/api`, authenticated with the
  HMAC signature (`remote_framework.fastapi.signed`).
- gRPC: the framework's `grpc_server`, on the same store, the same actions
  and the protobuf lock that sits next to the contract; started in the
  `lifespan`.
"""

import os
from contextlib import asynccontextmanager

import sqlalchemy as sa
from fastapi import Depends, FastAPI
from remote_framework import configure
from remote_framework.fastapi import contract_router, signed
from remote_framework.serving import signed as signed_door
from remote_framework.sqlalchemy_store import SQLAlchemyStore

from common import seed, topology
from contracts import Inventory

from .domain import ACTIONS, metadata, stock

KEYS = topology.incoming_keys('inventory')
configure(REMOTE_MODEL_SECURITY_PROFILE=topology.profile(),
          REMOTE_MODEL_SIGNING_KEYS=KEYS,
          REMOTE_MODEL_DEADLINE=10)


def _engine():
    data = os.environ.get('SHOP_DATA', '.data')
    os.makedirs(data, exist_ok=True)
    engine = sa.create_engine(f'sqlite:///{data}/inventory.sqlite3',
                              connect_args={'check_same_thread': False, 'timeout': 15})
    metadata.create_all(engine)
    with engine.begin() as connection:
        if connection.execute(sa.select(sa.func.count()).select_from(stock)).scalar_one() == 0:
            connection.execute(sa.insert(stock), seed.STOCK)
    return engine


engine = _engine()
store = SQLAlchemyStore(Inventory.Stock, stock, engine)


# --- the doors -----------------------------------------------------------------------

_grpc = {}


@asynccontextmanager
async def lifespan(app):
    if os.environ.get('SHOP_NO_GRPC') != '1':
        from remote_framework.grpc_server import grpc_server
        _grpc['server'] = grpc_server(
            Inventory, {'Stock': store},
            f'0.0.0.0:{topology.port("inventory", "grpc")}',
            authenticate=signed_door(keys=KEYS), actions=ACTIONS)
    yield
    if 'server' in _grpc:
        _grpc.pop('server').stop(1)


app = FastAPI(title='inventory', lifespan=lifespan)
app.include_router(
    contract_router(Inventory, {'Stock': store}, actions=ACTIONS,
                    dependencies=[Depends(signed(KEYS))]),
    prefix='/api')


@app.get('/health')
def health():
    with engine.connect() as connection:
        total = connection.execute(sa.select(sa.func.count()).select_from(stock)).scalar_one()
    return {'service': 'inventory', 'framework': 'fastapi', 'stock': total,
            'grpc': 'server' in _grpc}


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=topology.port('inventory'), log_level='warning')
