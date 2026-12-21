"""Initial data: the catalog and its stock, so both talk about the same SKUs."""

from __future__ import annotations

from decimal import Decimal

PRODUCTS = [
    {'sku': 'HAMM-001', 'name': 'Claw hammer', 'category': 'tools',
     'price': Decimal('650.00'), 'description': 'Fiberglass handle, forged steel head',
     'stock': 40},
    {'sku': 'DRIL-002', 'name': 'Impact drill 750W', 'category': 'tools',
     'price': Decimal('4890.00'), 'description': 'With carrying case and drill bit set',
     'stock': 3},
    {'sku': 'SCRW-003', 'name': 'Screwdriver set', 'category': 'tools',
     'price': Decimal('820.00'), 'description': 'Six pieces, magnetic tips',
     'stock': 25},
    {'sku': 'HOSE-004', 'name': 'Garden hose 15 m', 'category': 'garden',
     'price': Decimal('1350.00'), 'description': 'With spray nozzle', 'stock': 12},
    {'sku': 'PRUN-005', 'name': 'Pruning shears', 'category': 'garden',
     'price': Decimal('540.00'), 'description': 'Stainless steel blade', 'stock': 18},
    {'sku': 'SKIL-006', 'name': 'Non-stick frying pan 28 cm', 'category': 'kitchen',
     'price': Decimal('1490.00'), 'description': 'Induction compatible', 'stock': 9},
    {'sku': 'CABL-007', 'name': 'Electrical cable 2x12 AWG, 30 m', 'category': 'electrical',
     'price': Decimal('2100.00'), 'description': 'Copper, residential use', 'stock': 7},
    {'sku': 'BULB-008', 'name': 'LED bulb 9W (pack of 4)', 'category': 'electrical',
     'price': Decimal('390.00'), 'description': 'Warm light, E27', 'stock': 200},
]
# The last one, for the race tests: few units and many buyers.
PRODUCTS.append({'sku': 'LADD-009', 'name': 'Aluminum ladder, 6 steps',
                 'category': 'tools', 'price': Decimal('3200.00'),
                 'description': 'Limited edition', 'stock': 5})
