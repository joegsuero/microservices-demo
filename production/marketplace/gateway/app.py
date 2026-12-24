"""The gateway: Marketplace's public API (FastAPI, async).

    uvicorn marketplace.gateway.app:app --workers 4

It has no database: it composes calls to accounts, catalog, inventory and
orders with the framework's async clients.
"""

from __future__ import annotations

import functools
import logging
import math
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from remote_framework.asgi import RemoteDeadlineMiddleware
from remote_framework.exceptions import ObjectDoesNotExist, RemoteRateLimited
from remote_framework.fastapi import close_clients, install_error_handlers, remote_client

from marketplace.common.config import configure_service
from marketplace.contracts import Accounts, Catalog, Inventory, Orders
from marketplace.contracts.inventory import OutOfStock
from marketplace.contracts.orders import OrderClosed
from marketplace.contracts.payments import CardDeclined

from . import security

configure_service('gateway')
logger = logging.getLogger('gateway')

accounts = remote_client(Accounts)
catalog = remote_client(Catalog)
inventory = remote_client(Inventory)
orders = remote_client(Orders)


@asynccontextmanager
async def lifespan(app):
    yield
    await close_clients()


app = FastAPI(title='Marketplace', version='1.0', lifespan=lifespan, docs_url='/docs')
install_error_handlers(app)
# The last one added is the outermost: the deadline wraps the context.
app.add_middleware(security.UserContext)
app.add_middleware(RemoteDeadlineMiddleware)


@app.exception_handler(OutOfStock)
@app.exception_handler(CardDeclined)
@app.exception_handler(OrderClosed)
async def refused(request, error):
    """What a customer can act on, with its code, whichever service refused it.

    Chosen one by one: without this, `install_error_handlers` answers the status
    alone, so an internal code never becomes part of the public API by accident.
    """
    return JSONResponse({'detail': error.message, 'code': error.code, 'data': error.as_dict()},
                        error.status_code)


@app.exception_handler(RemoteRateLimited)
async def busy(request, error):
    """A service takes no more from the gateway for now. The customer did nothing wrong,
    so it is a 503 that says when to come back, and not their 429."""
    return JSONResponse({'detail': 'Too busy right now. Try again.'}, 503,
                        {'Retry-After': str(max(1, math.ceil(error.retry_after or 1)))})


# --- accounts ----------------------------------------------------------------------

class SignUp(BaseModel):
    email: str
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=128)


class Credentials(BaseModel):
    email: str
    password: str


@app.post('/v1/signup', status_code=201)
async def sign_up(data: SignUp, a=Depends(accounts)):
    customer = await a.Customer.acreate(email=data.email.lower(), name=data.name,
                                        password=data.password)
    return {'id': customer.id, 'email': customer.email}


@app.post('/v1/sessions')
async def sign_in(data: Credentials, a=Depends(accounts)):
    try:
        customer = await a.Customer.objects.filter(email=data.email.lower()).aget()
    except ObjectDoesNotExist:
        raise HTTPException(401, 'invalid credentials')
    session = await a.Customer.aauthenticate(customer.id, password=data.password)
    if not session.valid:
        raise HTTPException(401, 'invalid credentials')
    return {'token': security.issue(customer.id), 'type': 'Bearer'}


@app.get('/v1/me')
async def me(user: int = Depends(security.user), a=Depends(accounts)):
    customer = await a.Customer.aget(user)
    return {'id': customer.id, 'email': customer.email, 'name': customer.name}


# --- catalog -----------------------------------------------------------------------

@app.get('/v1/products')
async def products(q: str | None = None,
                   category: Literal['tools', 'garden', 'kitchen', 'electrical'] | None = None,
                   page: int = Query(1, ge=1, le=100),
                   cat=Depends(catalog), inv=Depends(inventory)):
    query = cat.Product.objects.filter(active=True)
    if category:
        query = query.filter(category=category)
    if q:
        query = query.search(q)
    start = (page - 1) * 24
    found = [p async for p in query.order_by('name')[start:start + 24]]
    skus = [p.sku for p in found]
    stock = ({s.sku: s async for s in inv.Stock.objects.filter(sku__in=skus)}
             if skus else {})
    return [{'id': p.id, 'sku': p.sku, 'name': p.name, 'price': str(p.price),
             'currency': p.currency, 'category': p.category,
             'available': _free(stock.get(p.sku))} for p in found]


def _free(stock) -> int:
    return 0 if stock is None else stock.quantity - stock.reserved


@app.get('/v1/products/{product_id}')
async def product(product_id: int, cat=Depends(catalog), inv=Depends(inventory)):
    p = await cat.Product.aget(product_id)
    try:
        s = await inv.Stock.aget(p.sku)
    except Exception:       # no stock row: shown as sold out
        s = None
    return {'id': p.id, 'sku': p.sku, 'name': p.name, 'description': p.description,
            'price': str(p.price), 'currency': p.currency, 'available': _free(s)}


# --- orders ------------------------------------------------------------------------

class OrderLine(BaseModel):
    product: int
    quantity: int = Field(ge=1, le=50)


class NewOrder(BaseModel):
    lines: list[OrderLine] = Field(min_length=1, max_length=20)


def _order(o) -> dict:
    return {'id': o.id, 'status': o.status, 'total': str(o.total), 'currency': o.currency,
            'lines': [i.as_dict() if hasattr(i, 'as_dict') else i for i in o.items],
            'created': o.created.isoformat() if o.created else None,
            'cancel_reason': o.cancel_reason or None}


@app.post('/v1/orders', status_code=201)
async def create_order(data: NewOrder,
                       idempotency_key: str = Header(pattern=r'^[A-Za-z0-9_-]{8,64}$'),
                       user: int = Depends(security.user), o=Depends(orders)):
    # The end client's key is the order's reference and the call's idempotency
    # key: a retry from the mobile app doesn't charge twice.
    order = await o.Order.acreate(
        idempotency_key=f'{user}-{idempotency_key}', reference=f'{user}-{idempotency_key}'[:64],
        customer=user, lines=[line.model_dump() for line in data.lines])
    return _order(order)


@app.get('/v1/orders')
async def my_orders(user: int = Depends(security.user), o=Depends(orders)):
    return [_order(x) async for x in
            o.Order.objects.filter(customer=user).order_by('-created')[:50]]


async def _mine(o, order_id: int, user: int):
    order = await o.Order.aget(order_id)
    if order.customer != user:
        raise HTTPException(404, 'not found')
    return order


@app.get('/v1/orders/{order_id}')
async def one_order(order_id: int, user: int = Depends(security.user),
                    o=Depends(orders)):
    return _order(await _mine(o, order_id, user))


class Cancellation(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


@app.post('/v1/orders/{order_id}/cancel')
async def cancel(order_id: int, data: Cancellation,
                 user: int = Depends(security.user), o=Depends(orders)):
    await _mine(o, order_id, user)
    return _order(await o.Order.acancel(order_id, reason=data.reason))


# --- health ------------------------------------------------------------------------

@app.get('/health/live')
async def live():
    return {'live': True}


@functools.cache
def _idempotency():
    """The gateway's key store, the same Redis client on every probe."""
    from remote_framework.config import instance_from_setting
    return instance_from_setting('REMOTE_MODEL_IDEMPOTENCY_STORE')


@app.get('/health/ready')
def ready():
    """Ready for traffic: its Redis (nonces and idempotency keys) answers.

    Only its own dependencies. It used to ask the four services, and if one
    went down the load balancer also took the gateway out, though it could
    still serve the rest. Whatever another service lacks is already answered
    with a 503 and `X-Remote-Dependency: failed` on the route that needs it.
    """
    try:
        is_ready = _idempotency().ready()
    except Exception as error:
        raise HTTPException(503, {'ready': False, 'reason': type(error).__name__})
    if not is_ready:
        raise HTTPException(503, {'ready': False})
    return {'ready': True}
