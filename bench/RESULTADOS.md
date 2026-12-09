# Resultados de `bench/medir.py`

Una ejecución, n = 300 por fila (la compra completa, 60), todo en loopback en la misma máquina. Python 3.13.18.

| Operación | Cliente | p50 (ms) | p95 (ms) |
|:--|:--|--:|--:|
| get Producto (Django) | a mano (requests) | 2.85 | 4.70 |
| list 50 Existencias (FastAPI) | a mano (requests) | 3.37 | 5.14 |
| acción reservar+liberar (FastAPI) | a mano (requests) | 9.04 | 13.44 |
| get Producto (Django) | framework, http | 2.94 | 3.59 |
| list 50 Existencias (FastAPI) | framework, http | 3.81 | 5.97 |
| acción reservar+liberar (FastAPI) | framework, http | 9.70 | 13.96 |
| get Producto (Django) | framework, grpc | 1.91 | 2.88 |
| list 50 Existencias (FastAPI) | framework, grpc | 3.15 | 4.08 |
| acción reservar+liberar (FastAPI) | framework, grpc | 7.28 | 11.45 |
| compra completa (4 servicios) | malla http | 16.69 | 22.00 |
| compra completa (4 servicios) | malla grpc | 12.64 | 19.61 |
