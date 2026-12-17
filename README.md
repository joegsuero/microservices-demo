# microservices-demo

Una tienda de cuatro microservicios en tres frameworks de Python que se hablan
por **HTTP o por gRPC** con
[remote-framework](https://github.com/joegsuero/remote-framework)
(paquete `remote-framework`, se importa como `remote_framework`; antes se llamaba
django-remote-framework). Sirve para dos cosas: enseñar cómo se monta
y, sobre todo, poner el framework a prueba. Lo que se encontró, y qué fue de
cada cosa, está en **[HALLAZGOS.md](HALLAZGOS.md)**.

Aparte, [`produccion/`](produccion/) es un sistema de siete servicios montado
como para producción (Postgres, Redis, firmas por pareja, plazos, trazas,
secretos por fichero) para ver qué le falta todavía al framework. Lo que
enseñó está en **[HALLAZGOS_PRODUCCION.md](HALLAZGOS_PRODUCCION.md)**.

```
                       ┌──────────────────────────┐
     cliente ────────▶ │ tienda  · FastAPI async  │  :8000   (solo consume)
                       └────┬─────────┬─────────┬─┘
                            │         │         │
          ┌─────────────────▼──┐  ┌───▼───────────────────┐  ┌▼──────────────────────┐
          │ catálogo · Django  │  │ pedidos · Flask       │  │ inventario · FastAPI  │
          │ DRF + ORM          │◀─│ WSGI + SQLAlchemy     │─▶│ + SQLAlchemy          │
          │ :8001  gRPC :9001  │  │ :8003  gRPC :9003     │  │ :8002  gRPC :9002     │
          └─────────┬──────────┘  └───────────────────────┘  └──────────▲────────────┘
                    └───────────── informe de stock bajo ────────────────┘
```

Comprar es: la tienda pide el alta a **pedidos**, con una o varias líneas;
pedidos lee los precios del **catálogo** en una consulta, reserva cada línea
en el **inventario** (una acción del contrato) y guarda el pedido con lo
cobrado. Si una línea no se puede reservar, las ya reservadas se devuelven.
Cancelar libera cada línea.

## Cómo está hecho

- **`contratos/`** — un `@service` por servicio, con sus restricciones
  (`Field(ge=0)`, `pattern=`), sus valores iniciales, sus referencias y sus
  mensajes (las líneas de un pedido son `list[Linea]`), y al lado el *lock*
  de protobuf de cada uno. Es lo único compartido: de ahí salen
  el servidor HTTP y gRPC, el cliente, los fakes, el OpenAPI y el protobuf.
- **`services/`** — cada servicio sirve su contrato con la pieza del framework
  que le toca (`serve()` en Django, `contract_router` en FastAPI, `wsgi_app`
  en Flask) **y además** por gRPC con `grpc_server`, sobre los mismos datos.
  Las llamadas entre servicios usan el cliente generado
  (`catalogo.Producto.objects.filter(...)`), firmadas con HMAC y una clave
  distinta por cada par de servicios; la `url` de cada destino (`http://` o
  `grpc://`) elige el transporte. El alta de un pedido es un *hook* con
  compensación, y la reserva lleva clave de idempotencia. En Django, la
  existencia del inventario es un `RemoteModel` declarado desde el contrato
  (`class Existencia(RemoteModel, contract=Inventario.Existencia)`), que va
  por el mismo transporte que el cliente generado.
- **`comun/`** — quién es quién (puertos, claves, transporte) y los datos
  iniciales. Lo que antes suplía al framework se borró.
- **`manual/`** — las mismas llamadas escritas a mano con `requests`, para
  comparar.
- **`bench/`** — líneas de código y latencias (`bench/RESULTADOS.md`).

## Arrancarlo

Python 3.10 o posterior.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"        # instala el framework desde su rama, ver pyproject.toml

python tienda.py                          # los servicios se llaman por HTTP
python tienda.py --transporte grpc        # ... por gRPC
python tienda.py --transporte inventario=grpc   # mezclado, por destino
```

Y después:

```bash
curl localhost:8000/salud
curl "localhost:8000/escaparate?buscar=martillo"
curl -X POST localhost:8000/comprar -H 'content-type: application/json' \
     -d '{"cliente": "ana", "lineas": [{"producto": 3, "cantidad": 2}, {"producto": 5}]}'
curl "localhost:8000/pedidos?cliente=ana"
curl -X POST localhost:8000/pedidos/1/cancelar -H 'content-type: application/json' -d '{}'
curl "localhost:8001/reportes/stock-bajo/?umbral=5"      # Django llamando al inventario
```

Los datos van a `.datos/` (SQLite); se siembran solos la primera vez. Si
vienes de la versión con pedidos de un solo producto, borra
`.datos/pedidos.sqlite3`: la tabla cambió y nada la migra.
`TIENDA_PERFIL` elige el perfil de seguridad del framework (`dev` por
defecto, que permite loopback). Bajo `internal` los servicios se tienen que
llamar por IP privada (`TIENDA_HOST_<SERVICIO>`).

## Pruebas

```bash
pytest -q          # 74 pruebas, unos 12 segundos
```

| Fichero | Qué comprueba |
|:--|:--|
| `tests/test_tienda_e2e.py` | La malla entera arrancada, **dos veces**: servicios llamándose por HTTP y por gRPC. Compra de varias líneas, cancelación, compensación cuando una línea no se reserva, errores de negocio campo a campo y por línea, el informe de Django con el `RemoteModel` del contrato, compras simultáneas sin sobreventa, firma obligatoria, caída y recuperación del inventario, y que HTTP y gRPC devuelven los mismos registros |
| `tests/test_grpc_conformidad.py` | La puerta gRPC del framework contesta lo mismo que su fake HTTP en 13 consultas, altas, PATCH y errores; lo que el contrato descarta no sale por ninguno; y aplica el perfil de seguridad |
| `tests/test_carrera.py` | 30 reservas a la vez contra 10 unidades: exactamente 10 confirmadas con el store del framework tal cual (H-09); un store que no sabe escribir con condición no arranca |
| `tests/test_manual.py` | La versión a mano y la del framework dan el mismo resultado |
| `tests/test_hallazgos_corregidos.py` | Fija la corrección de cada hallazgo comprobable |

## Medir

```bash
python bench/lineas.py      # líneas lógicas por pieza
python bench/medir.py       # latencias: a mano, framework HTTP, framework gRPC
```
