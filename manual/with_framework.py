"""The same functions as `manual_client.py`, with the contract's generated client.

For comparing line by line (`bench/lines.py`) and result by result
(`tests/test_manual.py`). The configuration (URL, key, timeout, retries) is
in `REMOTE_SERVICES`, once per process.
"""


def product(catalog, product_id):
    return catalog.Product.get(product_id)


def active_products(catalog, name_contains=None, max_price=None):
    query = catalog.Product.objects.filter(active=True).order_by('name')
    if name_contains:
        query = query.filter(name__icontains=name_contains)
    if max_price is not None:
        query = query.filter(price__lte=max_price)
    return list(query)


def stock(inventory, skus):
    return list(inventory.Stock.objects.filter(sku__in=skus))


def reserve(inventory, sku, quantity):
    return inventory.Stock.reserve(sku, quantity=quantity)


def release(inventory, sku, quantity):
    return inventory.Stock.release(sku, quantity=quantity)
