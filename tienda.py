"""Arranca (y para) la tienda entera en esta máquina.

    python tienda.py                       # HTTP entre servicios
    python tienda.py --transporte grpc     # gRPC entre servicios
    python tienda.py --transporte inventario=grpc   # mezclado, por destino

Cada servicio sirve siempre por las dos vías (HTTP en 800x, gRPC en 900x);
`--transporte` decide cómo se llaman *entre ellos*. Ctrl-C para todo.
También lo usan las pruebas (`Malla`).
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

RAIZ = os.path.dirname(os.path.abspath(__file__))

SERVICIOS = {
    # nombre: (módulo, puerto HTTP)
    'inventario': ('services.inventario_fastapi.app', 8002),
    'catalogo': ('services.catalogo_django.servidor', 8001),
    'pedidos': ('services.pedidos_flask.app', 8003),
    'tienda': ('services.tienda_bff.app', 8000),
}


class Malla:
    """Los cuatro procesos, con un entorno común."""

    def __init__(self, transporte='http', datos=None, registros=None, entorno=None):
        self.datos = datos or tempfile.mkdtemp(prefix='tienda-')
        self.registros = registros or self.datos
        self.entorno = dict(os.environ, TIENDA_DATOS=self.datos, PYTHONUNBUFFERED='1',
                            **(entorno or {}))
        self.entorno.pop('TIENDA_TRANSPORTE', None)
        for parte in transporte.split(','):
            if '=' in parte:
                destino, valor = parte.split('=')
                self.entorno[f'TIENDA_TRANSPORTE_{destino.upper()}'] = valor
            else:
                self.entorno['TIENDA_TRANSPORTE'] = parte
        self.procesos = {}

    def arrancar(self, nombre, esperar=True):
        modulo, puerto = SERVICIOS[nombre]
        salida = open(os.path.join(self.registros, f'{nombre}.log'), 'ab')
        self.procesos[nombre] = subprocess.Popen(
            [sys.executable, '-m', modulo], cwd=RAIZ, env=self.entorno,
            stdout=salida, stderr=subprocess.STDOUT)
        if esperar:
            self.esperar(nombre, puerto)

    def esperar(self, nombre, puerto, plazo=30):
        limite = time.monotonic() + plazo
        while time.monotonic() < limite:
            if self.procesos[nombre].poll() is not None:
                raise RuntimeError(f'{nombre} terminó al arrancar; ver '
                                   f'{self.registros}/{nombre}.log')
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{puerto}/salud', timeout=1):
                    return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError(f'{nombre} no respondió en {plazo}s')

    def parar(self, nombre):
        proceso = self.procesos.pop(nombre, None)
        if proceso is not None and proceso.poll() is None:
            proceso.terminate()
            try:
                proceso.wait(5)
            except subprocess.TimeoutExpired:
                proceso.kill()

    def __enter__(self):
        try:
            for nombre in SERVICIOS:
                self.arrancar(nombre)
        except Exception:
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc):
        for nombre in reversed(list(self.procesos)):
            self.parar(nombre)


def main():
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument('--transporte', default='http')
    argumentos.add_argument('--datos', default=os.path.join(RAIZ, '.datos'))
    opciones = argumentos.parse_args()
    os.makedirs(opciones.datos, exist_ok=True)
    with Malla(opciones.transporte, datos=opciones.datos) as malla:
        with urllib.request.urlopen('http://127.0.0.1:8000/salud') as respuesta:
            print(json.dumps(json.load(respuesta), indent=2, ensure_ascii=False))
        print(f'Tienda en http://127.0.0.1:8000  (registros en {malla.registros}).')
        print('Ctrl-C para parar.')
        try:
            while all(p.poll() is None for p in malla.procesos.values()):
                time.sleep(1)
            print('Un servicio terminó; se para todo.')
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
