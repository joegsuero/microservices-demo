"""Hallazgos del framework comprobados en código, sin arrancar nada.

Cada prueba fija el comportamiento *actual* de la rama del framework que usa
esta demo. Cuando el framework lo corrija, la prueba fallará: es la señal
para quitar el rodeo correspondiente de la demo y esta prueba.
"""

import asyncio
from decimal import Decimal

import pytest
from remote_framework.exceptions import InvalidFilter, RemoteConnectionError
from remote_framework.testing import fake

from comun import semilla
from contratos import Catalogo, Inventario
from services.inventario_fastapi.dominio import liberar, reservar

SEMILLA_CATALOGO = {'Categoria': semilla.CATEGORIAS, 'Producto': semilla.PRODUCTOS}


def test_h10_una_accion_con_el_cliente_async_no_usa_el_transporte_async():
    # Con el cliente async de un fake, la acción no va al fake: sale por el
    # transporte síncrono de `requests` a la red real (y falla). En producción
    # con AsyncHttpBackend, la misma llamada bloquea el event loop.
    seed = {'Existencia': [{'sku': 'A', 'cantidad': 5, 'reservada': 0,
                            'almacen': 'central', 'actualizado': None}]}
    with fake(Inventario, seed=seed, generate={'Existencia': {'reservada': lambda: 0}},
              actions={'Existencia': {'reservar': reservar, 'liberar': liberar}}) as f:
        asincrono = f.async_client()
        with pytest.raises(RemoteConnectionError):
            asincrono.Existencia.reservar('A', cantidad=1)
        assert not any(hasattr(asincrono.Existencia, n) for n in ('aact', 'aupdate', 'adelete'))
        # El cliente síncrono del mismo fake sí funciona.
        assert f.client().Existencia.reservar('A', cantidad=1).reservada == 1


def test_h16_un_campo_buscable_no_se_puede_buscar_desde_el_cliente_generado():
    with fake(Catalogo, seed=SEMILLA_CATALOGO) as f:
        cliente = f.client()
        with pytest.raises(InvalidFilter, match='search'):
            list(cliente.Producto.objects.filter(search='martillo'))
        assert not hasattr(cliente.Producto.objects, 'search')


def test_h17_un_valor_con_coma_no_se_puede_pedir_con_in():
    # Se niega en voz alta (bien), pero no hay forma de pedirlo.
    with fake(Catalogo, seed=SEMILLA_CATALOGO) as f:
        with pytest.raises(InvalidFilter, match='contains'):
            list(f.client().Producto.objects.filter(sku__in=['A,B']))


def test_h01_remotesettings_ignora_en_silencio_un_ajuste_mal_escrito():
    from remote_framework.config import RemoteSettings
    ajustes = RemoteSettings(REMOTE_MODEL_SIGNNG_KEY='secreto')     # falta una I
    assert ajustes.get_value('REMOTE_MODEL_SIGNING_KEY') is None


def test_h02_client_ignora_la_clave_backend_de_remote_services(monkeypatch):
    from remote_framework import config
    from remote_framework.backends.http import HttpBackend
    from remote_framework.client import client
    monkeypatch.setattr(config, 'SETTINGS', config.RemoteSettings(REMOTE_SERVICES={
        'catalogo': {'url': 'http://catalogo.invalid/api', 'profile': 'dev',
                     'backend': 'grpc_puente.cliente.GrpcBackend'}}))
    # La sección pide otro backend y es válida; client() la ignora.
    assert isinstance(client(Catalogo).backend, HttpBackend)


def test_h20_una_referencia_a_otro_servicio_no_se_puede_declarar():
    from remote_framework import Field, Resource, service
    from remote_framework.exceptions import ContractError
    # Ni con el nombre cualificado: `ref=` solo admite un recurso del mismo servicio.
    with pytest.raises(ContractError, match='not an ASCII identifier'):
        @service(name='pedidos2', version='v1')
        class _Pedidos:
            class Pedido(Resource):
                id: int = Field(pk=True)
                producto: int = Field(ref='catalogo.Producto')


def test_los_tipos_llegan_bien_por_el_fake():
    # Control: lo que sí funciona, para que las pruebas de arriba no sean
    # fallos del montaje.
    with fake(Catalogo, seed=SEMILLA_CATALOGO) as f:
        assert f.client().Producto.get(1).precio == Decimal('12.50')
    assert asyncio.iscoroutinefunction(f.async_client().Producto.aget)


def test_h21_bajo_internal_la_firma_no_cuenta_como_identidad():
    # Firma HMAC con key id, nonce y cuerpo: identifica al llamante mejor que
    # un token al portador, pero el backend HTTP solo acepta auth_method o un
    # certificado cliente. Con la línea que falta (`if self.signer: return`)
    # la malla entera funciona bajo `internal` por HTTP y por gRPC.
    from remote_framework.backends.http import HttpBackend
    from remote_framework.config import RemoteSettings
    from remote_framework.exceptions import SecurityError
    config = RemoteSettings(REMOTE_MODEL_SECURITY_PROFILE='internal',
                            REMOTE_MODEL_BASE_URL='http://10.0.0.7/api',
                            REMOTE_MODEL_SIGNING_KEY='k', REMOTE_MODEL_SIGNING_KEY_ID='tienda')
    with pytest.raises(SecurityError, match='requires an authenticated identity'):
        HttpBackend(config=config)
