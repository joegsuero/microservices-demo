"""La versión a mano y la del framework dicen lo mismo contra los mismos servidores."""

from decimal import Decimal

import pytest

from comun import topologia
from comun.conexion import conectar
from contratos import Catalogo, Inventario
from manual import cliente_manual as a_mano
from manual import con_framework as fw


@pytest.fixture
def servicios(malla):
    if malla.transporte != 'http':
        pytest.skip('la versión a mano solo habla HTTP; basta con una malla')
    manual = {n: a_mano.Servicio(topologia.url_http(n), topologia.clave('tienda', n), 'tienda')
              for n in ('catalogo', 'inventario')}
    framework = {'catalogo': conectar(Catalogo), 'inventario': conectar(Inventario)}
    return manual, framework


def test_las_dos_versiones_leen_lo_mismo(servicios):
    manual, framework = servicios
    assert a_mano.producto(manual['catalogo'], 3) == fw.producto(
        framework['catalogo'], 3).as_dict()
    for filtros in ({}, {'nombre_contiene': 'serie'}, {'precio_max': Decimal('3')}):
        assert a_mano.productos_activos(manual['catalogo'], **filtros) == [
            p.as_dict() for p in fw.productos_activos(framework['catalogo'], **filtros)]
    skus = [f'TORN-{n}' for n in range(10, 66)]
    assert a_mano.existencias(manual['inventario'], skus) == [
        e.as_dict() for e in fw.existencias(framework['inventario'], skus)]


def test_las_dos_versiones_reservan_y_fallan_igual(servicios):
    manual, framework = servicios
    antes = fw.existencias(framework['inventario'], ['TORN-30'])[0].reservada
    a_mano.reservar(manual['inventario'], 'TORN-30', 2)
    fw.reservar(framework['inventario'], 'TORN-30', 3)
    assert fw.existencias(framework['inventario'], ['TORN-30'])[0].reservada == antes + 5
    a_mano.liberar(manual['inventario'], 'TORN-30', 5)
    with pytest.raises(a_mano.Invalido) as error:
        a_mano.reservar(manual['inventario'], 'TORN-30', 10_000)
    assert 'cantidad' in error.value.datos
