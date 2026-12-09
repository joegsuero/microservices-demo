"""Los hallazgos del framework, comprobados ya corregidos, sin arrancar nada.

Antes esta prueba fijaba el comportamiento defectuoso de la rama que usaba la
demo, para que fallara cuando se corrigiera. Se corrigió: cada prueba fija
ahora la corrección, con el número de su hallazgo en HALLAZGOS.md.
"""

import asyncio
from decimal import Decimal

import pytest
from remote_framework.exceptions import ConfigurationError, RemoteValidationError
from remote_framework.testing import fake

from comun import semilla
from contratos import Catalogo, Inventario
from services.inventario_fastapi.dominio import liberar, reservar

SEMILLA_CATALOGO = {'Categoria': semilla.CATEGORIAS, 'Producto': semilla.PRODUCTOS}
SEMILLA_INVENTARIO = {'Existencia': [{'sku': 'A', 'cantidad': 5, 'reservada': 0,
                                      'almacen': 'central', 'actualizado': None}]}
ACCIONES = {'Existencia': {'reservar': reservar, 'liberar': liberar}}


def test_h10_una_accion_se_espera_con_el_cliente_async():
    with fake(Inventario, seed=SEMILLA_INVENTARIO, actions=ACCIONES) as f:
        asincrono = f.async_client()
        assert asyncio.run(asincrono.Existencia.areservar('A', cantidad=1)).reservada == 1
        # Y el síncrono de un backend async lo dice, en vez de bloquear el bucle.
        from remote_framework.exceptions import AsyncOnly
        with pytest.raises(AsyncOnly):
            asincrono.Existencia.reservar('A', cantidad=1)


def test_h16_un_campo_buscable_se_busca_desde_el_cliente_generado():
    with fake(Catalogo, seed=SEMILLA_CATALOGO) as f:
        encontrados = f.client().Producto.objects.search('martillo')
        assert [p.sku for p in encontrados] == ['MART-01']


def test_h17_un_valor_con_coma_se_pide_con_in():
    with fake(Catalogo, seed=SEMILLA_CATALOGO) as f:
        assert list(f.client().Producto.objects.filter(sku__in=['A,B'])) == []
        assert 'sku__in=A%2CB&sku__in=A%2CB' in f.calls[-1].query


def test_h01_configure_rechaza_un_ajuste_mal_escrito():
    from remote_framework.config import RemoteSettings
    with pytest.raises(ConfigurationError, match='REMOTE_MODEL_SIGNING_KEY'):
        RemoteSettings(REMOTE_MODEL_SIGNNG_KEY='secreto')     # falta una I


def test_h02_la_url_elige_el_transporte():
    from remote_framework.backends.grpc_backend import GrpcBackend
    from remote_framework.client import backend_for
    from remote_framework.config import ServiceSettings
    config = ServiceSettings('catalogo', {'url': 'grpc://10.0.0.7:9001', 'profile': 'dev'})
    assert isinstance(backend_for(Catalogo, config=config), GrpcBackend)


def test_h20_una_referencia_a_otro_servicio_se_declara():
    from remote_framework import contract_of

    from contratos import Pedidos
    producto = contract_of(Pedidos).message('Linea').field('producto')
    assert (producto.ref, producto.ref_service) == ('catalogo.Producto', 'catalogo')


def test_h05_un_pedido_tiene_lineas_y_el_cliente_dice_cual_falla():
    from datetime import datetime, timezone

    from contratos import Pedidos
    from contratos.pedidos import Linea
    generado = {'detalle': lambda valores: [], 'total': lambda valores: Decimal(0),
                'creado': lambda valores: datetime.now(timezone.utc)}
    with fake(Pedidos, generate={'Pedido': generado},
              actions={'Pedido': {'cancelar': lambda registro, motivo='': None}}) as f:
        pedidos = f.client().Pedido
        with pytest.raises(RemoteValidationError) as error:
            pedidos.create(cliente='ana', lineas=[Linea(producto=1, cantidad=2),
                                                  Linea(producto=2, cantidad=0)])
        assert error.value.status_code is None and f.calls == []
        assert error.value.error_dict['lineas'] == [
            'element 1: cantidad: less than its minimum of 1 (ge)']


def test_h08_lo_que_el_contrato_descarta_no_sale():
    with fake(Inventario, seed=SEMILLA_INVENTARIO, actions=ACCIONES) as f:
        with pytest.raises(RemoteValidationError) as error:
            f.client().Existencia.reservar('A', cantidad=0)
        assert error.value.status_code is None and f.calls == []
        assert 'minimum of 1' in error.value.error_dict['cantidad'][0]


def test_h24_la_reservada_empieza_en_cero_sin_que_nadie_lo_repita():
    with fake(Inventario, actions=ACCIONES) as f:
        nueva = f.client().Existencia.create(sku='B', cantidad=3)
        assert nueva.reservada == 0


def test_h11_una_reserva_repetida_con_su_clave_reserva_una_vez():
    with fake(Inventario, seed=SEMILLA_INVENTARIO, actions=ACCIONES) as f:
        existencias = f.client().Existencia
        for _ in range(3):
            existencias.reservar('A', cantidad=2, idempotency_key='pedido-1')
        assert existencias.get('A').reservada == 2


def test_los_tipos_llegan_bien_por_el_fake():
    with fake(Catalogo, seed=SEMILLA_CATALOGO) as f:
        assert f.client().Producto.get(1).precio == Decimal('12.50')
    assert asyncio.iscoroutinefunction(f.async_client().Producto.aget)


def test_h21_bajo_internal_la_firma_cuenta_como_identidad():
    from remote_framework.backends.http import HttpBackend
    from remote_framework.config import RemoteSettings
    config = RemoteSettings(REMOTE_MODEL_SECURITY_PROFILE='internal',
                            REMOTE_MODEL_BASE_URL='http://10.0.0.7/api',
                            REMOTE_MODEL_SIGNING_KEY='k', REMOTE_MODEL_SIGNING_KEY_ID='tienda')
    assert HttpBackend(config=config).signer is not None
