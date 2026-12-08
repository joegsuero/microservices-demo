"""Cuenta líneas de código lógicas: sin comentarios, sin docstrings, sin líneas vacías.

    python bench/lineas.py

Se normaliza con `ast.unparse`, así que el estilo de cada fichero no cuenta.
"""

import ast
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lineas(ruta):
    arbol = ast.parse(open(ruta, encoding='utf-8').read())
    for nodo in ast.walk(arbol):
        cuerpo = getattr(nodo, 'body', None)
        if (isinstance(cuerpo, list) and cuerpo and isinstance(cuerpo[0], ast.Expr)
                and isinstance(cuerpo[0].value, ast.Constant)
                and isinstance(cuerpo[0].value.value, str)):
            nodo.body = cuerpo[1:] or [ast.Pass()]
    return sum(1 for linea in ast.unparse(arbol).splitlines() if linea.strip())


def de(*rutas):
    total = 0
    for ruta in rutas:
        ruta = os.path.join(RAIZ, ruta)
        if os.path.isdir(ruta):
            for base, _, ficheros in os.walk(ruta):
                total += sum(lineas(os.path.join(base, f)) for f in ficheros
                             if f.endswith('.py'))
        else:
            total += lineas(ruta)
    return total


GRUPOS = [
    ('Cliente: las 5 operaciones a mano (requests)', ['manual/cliente_manual.py']),
    ('Cliente: las 5 operaciones con el framework', ['manual/con_framework.py']),
    ('Contratos (los tres servicios)', ['contratos']),
    ('Servicio catálogo (Django, HTTP+gRPC)', ['services/catalogo_django']),
    ('Servicio inventario (FastAPI+SQLAlchemy, HTTP+gRPC)', ['services/inventario_fastapi']),
    ('Servicio pedidos (Flask+SQLAlchemy, HTTP+gRPC)', ['services/pedidos_flask']),
    ('BFF tienda (FastAPI async)', ['services/tienda_bff']),
    ('Pegamento que falta en el framework (comun/)', ['comun/ajustes.py', 'comun/conexion.py',
                                                      'comun/firma_fastapi.py']),
    ('Prototipo gRPC (grpc_puente/), una vez para todos', ['grpc_puente']),
]


def main():
    filas = [(nombre, de(*rutas)) for nombre, rutas in GRUPOS]
    ancho = max(len(n) for n, _ in filas)
    for nombre, n in filas:
        print(f'{nombre:<{ancho}}  {n:>5}')
    return filas


if __name__ == '__main__':
    sys.exit(main() and 0)
