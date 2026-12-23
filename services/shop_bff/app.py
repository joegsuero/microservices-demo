"""The shop: an async FastAPI BFF in front of the three services.

    python -m services.shop_bff.app

It is the public face: it serves no contract, it only consumes them, all with
the async client and in parallel (`asyncio.gather`), actions included
(`acancel`, H-10). The services' errors are answered on their own
(`install_error_handlers`, H-18): their 400 field by field, 404, 503 if they
don't answer.
"""

import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from remote_framework import configure
from remote_framework.client import client
from remote_framework.fastapi import install_error_handlers

from common import topology
from contracts import Catalog, Inventory, Orders
from contracts.inventory import OutOfStock
from contracts.orders import Line

configure(REMOTE_MODEL_SECURITY_PROFILE=topology.profile(),
          REMOTE_MODEL_DEADLINE=8,
          REMOTE_SERVICES=topology.remote_services(
              'shop', ['catalog', 'inventory', 'orders']))

C = {}


@asynccontextmanager
async def lifespan(app):
    C['catalog'] = client(Catalog, asynchronous=True)
    C['inventory'] = client(Inventory, asynchronous=True)
    C['orders'] = client(Orders, asynchronous=True)
    yield
    for _name, c in C.items():
        close = getattr(c.backend, 'aclose', None)
        if close is not None:
            await close()


app = install_error_handlers(FastAPI(title='shop', lifespan=lifespan))


@app.exception_handler(OutOfStock)
async def out_of_stock(request, error):
    """The one refusal a buyer can do something about, so the shop makes it its own.

    Any other service's business error is a plain 409 here: what a service
    answers inside is not a promise to the public until somebody decides so.
    """
    return JSONResponse({'detail': error.message, 'code': error.code, 'data': error.as_dict()},
                        error.status_code)


# --- reads ----------------------------------------------------------------------------

@app.get('/storefront')
async def storefront(search: str | None = None, max_price: Decimal | None = None,
                     category: int | None = None):
    """Active products with what is left of each: catalog + inventory."""
    products = C['catalog'].Product.objects.filter(active=True).order_by('name')
    if search:
        products = products.search(search)
    if max_price is not None:
        products = products.filter(price__lte=max_price)
    if category is not None:
        products = products.filter(category=category)
    listing, categories = await asyncio.gather(
        _all(products), _all(C['catalog'].Category.objects.all()))
    skus = [p.sku for p in listing]
    stock = {s.sku: s async for s in
             C['inventory'].Stock.objects.filter(sku__in=skus)} if skus else {}
    names = {c.id: c.name for c in categories}
    return [{
        'id': p.id, 'sku': p.sku, 'name': p.name, 'price': str(p.price),
        'category': names.get(p.category),
        'available': (stock[p.sku].quantity - stock[p.sku].reserved
                      if p.sku in stock else 0),
    } for p in listing]


async def _all(queryset):
    return [record async for record in queryset]


@app.get('/products/{product_id}')
async def product(product_id: int):
    p = await C['catalog'].Product.aget(product_id)
    s, category = await asyncio.gather(
        C['inventory'].Stock.aget(p.sku), C['catalog'].Category.aget(p.category))
    return {'id': p.id, 'sku': p.sku, 'name': p.name, 'price': str(p.price),
            'category': category.name, 'tags': p.tags,
            'available': s.quantity - s.reserved, 'warehouse': s.warehouse}


@app.get('/orders')
async def orders_of(customer: str = Query(...)):
    listing = await _all(C['orders'].Order.objects.filter(customer=customer)
                         .order_by('-created'))
    return [_order(o) for o in listing]


def _order(o):
    # `o.items` are instances of `LineItem`, the contract's message (H-05).
    return {'id': o.id, 'customer': o.customer, 'total': str(o.total), 'status': o.status,
            'created': o.created.isoformat(),
            'lines': [{'product': i.product, 'sku': i.sku, 'quantity': i.quantity,
                       'unit_price': str(i.unit_price),
                       'subtotal': str(i.subtotal)} for i in o.items]}


# --- writes ---------------------------------------------------------------------------

class PurchaseLine(BaseModel):
    product: int
    quantity: int = 1


class Purchase(BaseModel):
    customer: str = Field(max_length=80)
    lines: list[PurchaseLine]


@app.post('/buy', status_code=201)
async def buy(purchase: Purchase):
    # The lines go as the contract's `Line`: the generated client judges them
    # before sending and names the one that fails (H-05).
    lines = [Line(**line.model_dump()) for line in purchase.lines]
    return _order(await C['orders'].Order.acreate(customer=purchase.customer, lines=lines))


class Cancellation(BaseModel):
    reason: str = ''


@app.post('/orders/{order_id}/cancel')
async def cancel(order_id: int, cancellation: Cancellation):
    return _order(await C['orders'].Order.acancel(order_id, reason=cancellation.reason))


@app.get('/health')
async def health():
    """Each service, asked in parallel for its health (`/_health` or
    `grpc.health.v1`, depending on the transport; H-19)."""
    async def one(name):
        try:
            await C[name].aping()
            return name, 'ok'
        except Exception as error:
            return name, type(error).__name__
    status = dict(await asyncio.gather(one('catalog'), one('inventory'), one('orders')))
    return {'service': 'shop', 'dependencies': status,
            'transport': {n: topology.transport(n) for n in status}}


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=topology.port('shop'), log_level='warning')
