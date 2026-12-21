"""Seed data, shared so that catalog and inventory talk about the same SKUs."""

from decimal import Decimal

CATEGORIES = [
    {'id': 1, 'name': 'tools'},
    {'id': 2, 'name': 'fasteners'},
    {'id': 3, 'name': 'garden'},
]

PRODUCTS = [
    {'id': 1, 'sku': 'HAMM-01', 'name': 'Claw hammer', 'price': Decimal('12.50'),
     'category': 1, 'active': True, 'tags': ['steel', 'basic']},
    {'id': 2, 'sku': 'SCRD-02', 'name': 'Flat screwdriver', 'price': Decimal('4.99'),
     'category': 1, 'active': True, 'tags': ['basic']},
    {'id': 3, 'sku': 'DRIL-03', 'name': 'Impact drill', 'price': Decimal('89.00'),
     'category': 1, 'active': True, 'tags': ['electric']},
    {'id': 4, 'sku': 'SCRW-04', 'name': 'Box of screws 4x40', 'price': Decimal('3.20'),
     'category': 2, 'active': True, 'tags': []},
    {'id': 5, 'sku': 'PLUG-05', 'name': 'Nylon wall plugs 8mm', 'price': Decimal('2.10'),
     'category': 2, 'active': True, 'tags': []},
    {'id': 6, 'sku': 'HOSE-06', 'name': 'Garden hose 15m', 'price': Decimal('24.90'),
     'category': 3, 'active': True, 'tags': ['outdoor']},
    {'id': 7, 'sku': 'SHRS-07', 'name': 'Pruning shears', 'price': Decimal('15.75'),
     'category': 3, 'active': False, 'tags': ['outdoor', 'discontinued']},
]

# More products, so pagination has pages to follow (page_size=20).
for _n in range(8, 66):
    PRODUCTS.append({'id': _n, 'sku': f'SCRW-{_n:02d}', 'name': f'Screw series {_n}',
                     'price': Decimal(f'0.{_n:02d}'), 'category': 2, 'active': True,
                     'tags': []})

STOCK = [
    {'sku': p['sku'], 'quantity': 10 if p['id'] <= 7 else 100, 'warehouse': 'central'}
    for p in PRODUCTS
]
STOCK[2]['quantity'] = 2            # DRIL-03: almost sold out
STOCK[5]['warehouse'] = 'north'     # HOSE-06
