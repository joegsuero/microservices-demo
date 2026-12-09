# Resultados de `bench/medir.py`

Una ejecución, n = 300 por fila (la compra completa, 60), todo en loopback en la misma máquina. Python 3.13.18.

| Operación | Cliente | p50 (ms) | p95 (ms) |
|:--|:--|--:|--:|
| get Producto (Django) | a mano (requests) | 2.96 | 4.07 |
| list 50 Existencias (FastAPI) | a mano (requests) | 3.33 | 4.54 |
| acción reservar+liberar (FastAPI) | a mano (requests) | 9.91 | 16.78 |
| get Producto (Django) | framework, http | 3.31 | 5.67 |
| list 50 Existencias (FastAPI) | framework, http | 3.96 | 7.30 |
| acción reservar+liberar (FastAPI) | framework, http | 12.33 | 18.53 |
| get Producto (Django) | framework, grpc | 2.14 | 4.65 |
| list 50 Existencias (FastAPI) | framework, grpc | 3.42 | 4.55 |
| acción reservar+liberar (FastAPI) | framework, grpc | 8.02 | 12.51 |
| compra completa (4 servicios) | malla http | 23.65 | 28.73 |
| compra completa (4 servicios) | malla grpc | 18.38 | 25.59 |

La compra completa es ahora un pedido de una línea por el camino de varias
(consulta `id__in` al catálogo, detalle cobrado en JSON). Comparada el mismo
día con la demo y el framework anteriores, ver HALLAZGOS.md §0: la máquina
estaba más lenta que cuando se registraron 16,7 y 12,6 ms.
