"""Latencias: a mano vs framework por HTTP vs framework por gRPC, y la compra entera.

    python bench/medir.py [--n 300]

Arranca la malla (todo en esta máquina, loopback), mide desde este proceso y
escribe `bench/RESULTADOS.md`. Son números de una máquina y una ejecución: sirven
para comparar entre sí, no como cifras absolutas.
"""

import argparse
import os
import statistics
import sys
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import requests  # noqa: E402
from remote_framework import configure  # noqa: E402

from comun import topologia  # noqa: E402

configure(REMOTE_MODEL_SECURITY_PROFILE='dev',
          REMOTE_SERVICES=topologia.servicios_remotos('tienda', ['catalogo', 'inventario']))

from comun.conexion import conectar  # noqa: E402
from contratos import Catalogo, Inventario  # noqa: E402
from manual import cliente_manual as a_mano  # noqa: E402
from tienda import Malla  # noqa: E402


def medir(funcion, n, calentamiento=20):
    for _ in range(calentamiento):
        funcion()
    tiempos = []
    for _ in range(n):
        inicio = time.perf_counter()
        funcion()
        tiempos.append((time.perf_counter() - inicio) * 1000)
    tiempos.sort()
    return statistics.median(tiempos), tiempos[int(len(tiempos) * 0.95) - 1]


def clientes():
    manual = {n: a_mano.Servicio(topologia.url_http(n), topologia.clave('tienda', n), 'tienda')
              for n in ('catalogo', 'inventario')}
    salida = {'a mano (requests)': manual}
    for transporte in ('http', 'grpc'):
        os.environ['TIENDA_TRANSPORTE'] = transporte
        salida[f'framework, {transporte}'] = {'catalogo': conectar(Catalogo),
                                              'inventario': conectar(Inventario)}
    os.environ.pop('TIENDA_TRANSPORTE')
    return salida


def operaciones(nombre, c):
    if nombre.startswith('a mano'):
        return {
            'get Producto (Django)': lambda: a_mano.producto(c['catalogo'], 3),
            'list 50 Existencias (FastAPI)': lambda: c['inventario'].llamar(
                'GET', '/v1/existencias/', {'cantidad__gte': 0, 'limit': 50}),
            'acción reservar+liberar (FastAPI)': lambda: (
                a_mano.reservar(c['inventario'], 'TORN-40', 1),
                a_mano.liberar(c['inventario'], 'TORN-40', 1)),
        }
    return {
        'get Producto (Django)': lambda: c['catalogo'].Producto.get(3),
        'list 50 Existencias (FastAPI)': lambda: list(
            c['inventario'].Existencia.objects.filter(cantidad__gte=0)[:50]),
        'acción reservar+liberar (FastAPI)': lambda: (
            c['inventario'].Existencia.reservar('TORN-40', cantidad=1),
            c['inventario'].Existencia.liberar('TORN-40', cantidad=1)),
    }


def compra_completa(n):
    """POST /comprar en la tienda: tienda -> pedidos -> catálogo + inventario."""
    sesion = requests.Session()
    sesion.trust_env = False
    producto = iter(range(8, 66))
    actual = [next(producto), 0]

    def una():
        if actual[1] >= 90:
            actual[:] = [next(producto), 0]
        actual[1] += 1
        r = sesion.post('http://127.0.0.1:8000/comprar', timeout=10,
                        json={'cliente': 'bench', 'producto': actual[0], 'cantidad': 1})
        assert r.status_code == 201, r.text
    return medir(una, n, calentamiento=5)


def main():
    argumentos = argparse.ArgumentParser()
    argumentos.add_argument('--n', type=int, default=300)
    n = argumentos.parse_args().n
    filas = []
    with Malla('http') as _:
        for nombre, c in clientes().items():
            for operacion, funcion in operaciones(nombre, c).items():
                p50, p95 = medir(funcion, n)
                filas.append((operacion, nombre, p50, p95))
                print(f'{operacion:<36} {nombre:<18} p50 {p50:6.2f} ms  p95 {p95:6.2f} ms')
        p50, p95 = compra_completa(max(30, n // 5))
        filas.append(('compra completa (4 servicios)', 'malla http', p50, p95))
        print(f'compra completa, malla http: p50 {p50:.2f} ms  p95 {p95:.2f} ms')
    with Malla('grpc') as _:
        p50, p95 = compra_completa(max(30, n // 5))
        filas.append(('compra completa (4 servicios)', 'malla grpc', p50, p95))
        print(f'compra completa, malla grpc: p50 {p50:.2f} ms  p95 {p95:.2f} ms')

    with open(os.path.join(RAIZ, 'bench', 'RESULTADOS.md'), 'w', encoding='utf-8') as salida:
        salida.write('# Resultados de `bench/medir.py`\n\n')
        salida.write(f'Una ejecución, n = {n} por fila (la compra completa, '
                     f'{max(30, n // 5)}), todo en loopback en la misma máquina. '
                     f'Python {sys.version.split()[0]}.\n\n')
        salida.write('| Operación | Cliente | p50 (ms) | p95 (ms) |\n|:--|:--|--:|--:|\n')
        for operacion, nombre, p50, p95 in filas:
            salida.write(f'| {operacion} | {nombre} | {p50:.2f} | {p95:.2f} |\n')


if __name__ == '__main__':
    main()
