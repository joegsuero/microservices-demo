# Resultados de `bench/medir.py`

Una ejecución, n = 300 por fila (la compra completa, 60), todo en loopback en la misma máquina. Python 3.13.18.

| Operación | Cliente | p50 (ms) | p95 (ms) |
|:--|:--|--:|--:|
| get Producto (Django) | a mano (requests) | 2.74 | 4.00 |
| list 50 Existencias (FastAPI) | a mano (requests) | 2.76 | 4.82 |
| acción reservar+liberar (FastAPI) | a mano (requests) | 9.10 | 12.95 |
| get Producto (Django) | framework, http | 3.05 | 4.74 |
| list 50 Existencias (FastAPI) | framework, http | 3.35 | 5.36 |
| acción reservar+liberar (FastAPI) | framework, http | 10.23 | 14.79 |
| get Producto (Django) | framework, grpc | 1.72 | 2.84 |
| list 50 Existencias (FastAPI) | framework, grpc | 2.57 | 4.06 |
| acción reservar+liberar (FastAPI) | framework, grpc | 7.78 | 11.08 |
| compra completa (4 servicios) | malla http | 15.15 | 18.39 |
| compra completa (4 servicios) | malla grpc | 11.79 | 15.23 |
