"""Lo mismo que hacen pedidos y la tienda con otros servicios, escrito a mano con `requests`.

Es la línea base honesta: lo que un equipo escribiría sin el framework para
hablar con estos mismos servidores, con las garantías *mínimas* razonables
(firma, timeout, reintento de lecturas, paginación, errores por campo, tipos).
Lo que deliberadamente NO tiene, y el framework sí, está al final del fichero.
Se compara en `tests/test_manual.py` (mismo resultado) y en `bench/`
(líneas y latencia).
"""

import base64
import hashlib
import hmac
import os
import random
import time
import uuid
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode, urlsplit

import requests


class ErrorRemoto(Exception):
    def __init__(self, estado, datos):
        super().__init__(f'{estado}: {datos}')
        self.estado, self.datos = estado, datos


class NoEncontrado(ErrorRemoto):
    pass


class Invalido(ErrorRemoto):
    pass


class NoDisponible(ErrorRemoto):
    pass


class Servicio:
    """Un servicio remoto: URL base, clave de firma y una sesión."""

    def __init__(self, url, clave, key_id, timeout=5, reintentos=2):
        self.url = url.rstrip('/')
        self.clave, self.key_id = clave.encode(), key_id
        self.timeout, self.reintentos = timeout, reintentos
        self.sesion = requests.Session()
        self.sesion.trust_env = False

    def _firma(self, metodo, ruta, cuerpo):
        # Reimplementación de remote_framework.signing.canonical_request: si el
        # servidor cambia el formato, esto se rompe sin que nada lo avise.
        marca, nonce = int(time.time()), base64.urlsafe_b64encode(os.urandom(16)).rstrip(
            b'=').decode()
        canonico = '\n'.join(('remote-framework-v1', metodo, ruta, str(marca), nonce,
                              hashlib.sha256(cuerpo).hexdigest())).encode()
        return {'X-Signature': 'v1=' + hmac.new(self.clave, canonico, hashlib.sha256).hexdigest(),
                'X-Signature-Timestamp': str(marca), 'X-Signature-Nonce': nonce,
                'X-Signature-Key-Id': self.key_id}

    def llamar(self, metodo, ruta, params=None, json=None, correlacion=None):
        url = self.url + ruta
        if params:
            url += '?' + urlencode(params)
        cuerpo = b'' if json is None else requests.models.complexjson.dumps(json).encode()
        idempotente = metodo in ('GET', 'PUT', 'DELETE')
        for intento in range(self.reintentos + 1):
            ruta_firmada = urlsplit(url).path + ('?' + urlsplit(url).query if params else '')
            cabeceras = self._firma(metodo, ruta_firmada, cuerpo)
            cabeceras['X-Correlation-Id'] = correlacion or uuid.uuid4().hex
            if json is not None:
                cabeceras['Content-Type'] = 'application/json'
            try:
                r = self.sesion.request(metodo, url, data=cuerpo or None, headers=cabeceras,
                                        timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as error:
                if idempotente and intento < self.reintentos:
                    time.sleep(random.uniform(0, 0.05 * 2 ** intento))
                    continue
                raise NoDisponible(None, str(error))
            if r.status_code >= 500 and idempotente and intento < self.reintentos:
                time.sleep(random.uniform(0, 0.05 * 2 ** intento))
                continue
            break
        datos = r.json() if r.content else None
        if r.status_code == 404:
            raise NoEncontrado(404, datos)
        if r.status_code == 400:
            raise Invalido(400, datos)
        if r.status_code >= 500:
            raise NoDisponible(r.status_code, datos)
        if r.status_code >= 400:
            raise ErrorRemoto(r.status_code, datos)
        return datos

    def listar(self, ruta, params, tam_pagina=None):
        """Todas las páginas: offset creciente hasta `count`."""
        resultados, offset = [], 0
        while True:
            pagina = dict(params, offset=offset)
            if tam_pagina:
                pagina['limit'] = tam_pagina
            datos = self.llamar('GET', ruta, pagina)
            resultados += datos['results']
            offset += len(datos['results'])
            if not datos['results'] or offset >= datos['count']:
                return resultados


def _fecha(texto):
    return None if texto is None else datetime.fromisoformat(texto.replace('Z', '+00:00'))


# --- catálogo ---------------------------------------------------------------------

def producto(catalogo, producto_id):
    p = catalogo.llamar('GET', f'/v1/productos/{producto_id}/')
    p['precio'] = Decimal(p['precio'])
    return p


def productos_activos(catalogo, nombre_contiene=None, precio_max=None):
    params = {'activo': 'true', 'ordering': 'nombre'}
    if nombre_contiene:
        params['nombre__icontains'] = nombre_contiene
    if precio_max is not None:
        params['precio__lte'] = str(precio_max)
    lista = catalogo.listar('/v1/productos/', params)
    for p in lista:
        p['precio'] = Decimal(p['precio'])
    return lista


# --- inventario -------------------------------------------------------------------

def existencias(inventario, skus):
    if not skus:
        return []
    # Una coma en un SKU rompería esto; el framework tampoco lo resuelve (H-17).
    lista = inventario.listar('/v1/existencias/', {'sku__in': ','.join(skus)})
    for e in lista:
        e['actualizado'] = _fecha(e['actualizado'])
    return lista


def reservar(inventario, sku, cantidad):
    # POST no idempotente: un timeout aquí deja la duda de si se reservó.
    e = inventario.llamar('POST', f'/v1/existencias/{sku}/reservar/', json={'cantidad': cantidad})
    e['actualizado'] = _fecha(e['actualizado'])
    return e


def liberar(inventario, sku, cantidad):
    e = inventario.llamar('POST', f'/v1/existencias/{sku}/liberar/', json={'cantidad': cantidad})
    e['actualizado'] = _fecha(e['actualizado'])
    return e


# Lo que esta versión NO hace y el framework sí, sin una línea más del usuario:
# - validar contra el contrato antes de enviar (un filtro mal escrito es un 400
#   en producción, no un error en el sitio que lo escribió);
# - cortacircuitos, deadline propagado, traza (traceparent), contexto de tenant;
# - comprobar el destino (SSRF), fijar la IP resuelta, mTLS/SPIFFE;
# - rotar la clave de firma sin reiniciar; leer secretos de Vault/AWS;
# - registros tipados (aquí son dicts) y los tipos de *todos* los campos;
# - un fake para las pruebas: probar esto exige un servidor o mocks de HTTP;
# - gRPC: cambiar de transporte es reescribir este fichero entero.
