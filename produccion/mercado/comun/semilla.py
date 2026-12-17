"""Datos iniciales: el catálogo y sus existencias, para que los dos hablen de los mismos SKU."""

from __future__ import annotations

from decimal import Decimal

PRODUCTOS = [
    {'sku': 'MART-001', 'nombre': 'Martillo de carpintero', 'categoria': 'herramientas',
     'precio': Decimal('650.00'), 'descripcion': 'Mango de fibra, cabeza de acero forjado',
     'existencias': 40},
    {'sku': 'TALA-002', 'nombre': 'Taladro percutor 750W', 'categoria': 'herramientas',
     'precio': Decimal('4890.00'), 'descripcion': 'Con maletín y juego de brocas',
     'existencias': 3},
    {'sku': 'DEST-003', 'nombre': 'Juego de destornilladores', 'categoria': 'herramientas',
     'precio': Decimal('820.00'), 'descripcion': 'Seis piezas, punta imantada',
     'existencias': 25},
    {'sku': 'MANG-004', 'nombre': 'Manguera de jardín 15 m', 'categoria': 'jardin',
     'precio': Decimal('1350.00'), 'descripcion': 'Con pistola de riego', 'existencias': 12},
    {'sku': 'TIJE-005', 'nombre': 'Tijeras de podar', 'categoria': 'jardin',
     'precio': Decimal('540.00'), 'descripcion': 'Hoja de acero inoxidable', 'existencias': 18},
    {'sku': 'SART-006', 'nombre': 'Sartén antiadherente 28 cm', 'categoria': 'cocina',
     'precio': Decimal('1490.00'), 'descripcion': 'Apta para inducción', 'existencias': 9},
    {'sku': 'CABL-007', 'nombre': 'Cable eléctrico 2x12 AWG, 30 m', 'categoria': 'electricidad',
     'precio': Decimal('2100.00'), 'descripcion': 'Cobre, uso residencial', 'existencias': 7},
    {'sku': 'FOCO-008', 'nombre': 'Bombillo LED 9W (pack de 4)', 'categoria': 'electricidad',
     'precio': Decimal('390.00'), 'descripcion': 'Luz cálida, E27', 'existencias': 200},
]
# El último, para las pruebas de carrera: pocas unidades y muchos compradores.
PRODUCTOS.append({'sku': 'ESCA-009', 'nombre': 'Escalera de aluminio 6 peldaños',
                  'categoria': 'herramientas', 'precio': Decimal('3200.00'),
                  'descripcion': 'Edición limitada', 'existencias': 5})
