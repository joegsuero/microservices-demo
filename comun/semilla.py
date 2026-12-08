"""Datos iniciales, compartidos para que catálogo e inventario hablen de los mismos SKU."""

from decimal import Decimal

CATEGORIAS = [
    {'id': 1, 'nombre': 'herramientas'},
    {'id': 2, 'nombre': 'tornilleria'},
    {'id': 3, 'nombre': 'jardin'},
]

PRODUCTOS = [
    {'id': 1, 'sku': 'MART-01', 'nombre': 'Martillo de carpintero', 'precio': Decimal('12.50'),
     'categoria': 1, 'activo': True, 'etiquetas': ['acero', 'basico']},
    {'id': 2, 'sku': 'DEST-02', 'nombre': 'Destornillador plano', 'precio': Decimal('4.99'),
     'categoria': 1, 'activo': True, 'etiquetas': ['basico']},
    {'id': 3, 'sku': 'TALA-03', 'nombre': 'Taladro percutor', 'precio': Decimal('89.00'),
     'categoria': 1, 'activo': True, 'etiquetas': ['electrico']},
    {'id': 4, 'sku': 'TORN-04', 'nombre': 'Caja de tornillos 4x40', 'precio': Decimal('3.20'),
     'categoria': 2, 'activo': True, 'etiquetas': []},
    {'id': 5, 'sku': 'TACO-05', 'nombre': 'Tacos de nylon 8mm', 'precio': Decimal('2.10'),
     'categoria': 2, 'activo': True, 'etiquetas': []},
    {'id': 6, 'sku': 'MANG-06', 'nombre': 'Manguera de jardin 15m', 'precio': Decimal('24.90'),
     'categoria': 3, 'activo': True, 'etiquetas': ['exterior']},
    {'id': 7, 'sku': 'TIJE-07', 'nombre': 'Tijeras de podar', 'precio': Decimal('15.75'),
     'categoria': 3, 'activo': False, 'etiquetas': ['exterior', 'descatalogado']},
]

# Más productos, para que la paginación tenga páginas que seguir (page_size=20).
for _n in range(8, 66):
    PRODUCTOS.append({'id': _n, 'sku': f'TORN-{_n:02d}', 'nombre': f'Tornillo serie {_n}',
                      'precio': Decimal(f'0.{_n:02d}'), 'categoria': 2, 'activo': True,
                      'etiquetas': []})

EXISTENCIAS = [
    {'sku': p['sku'], 'cantidad': 10 if p['id'] <= 7 else 100, 'almacen': 'central'}
    for p in PRODUCTOS
]
EXISTENCIAS[2]['cantidad'] = 2          # TALA-03: casi agotado
EXISTENCIAS[5]['almacen'] = 'norte'     # MANG-06
