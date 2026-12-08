# microservices-demo

Una tienda de cuatro microservicios en tres frameworks de Python que se hablan
por **HTTP o por gRPC** con
[remote_framework](https://github.com/joegsuero/django-remote-framework)
(antes django-remote-framework). Sirve para dos cosas: enseñar cómo se monta
y, sobre todo, poner el framework a prueba. Lo que se encontró está en
**[HALLAZGOS.md](HALLAZGOS.md)**.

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

Comprar es: la tienda pide el alta a **pedidos**, que lee el precio del
**catálogo**, reserva unidades en el **inventario** (una acción del contrato)
y guarda el pedido. Cancelar libera la reserva.

## Cómo está hecho

- **`contratos/`** — un `@service` por servicio. Es lo único compartido: de
  ahí salen el servidor, el cliente, los fakes, el OpenAPI y el esquema
  protobuf.
- **`services/`** — cada servicio sirve su contrato con la pieza del framework
  que le toca (`serve()` en Django, `contract_router` en FastAPI, `wsgi_app`
  en Flask) **y además** por gRPC con el prototipo de `grpc_puente/`, sobre
  los mismos datos. Las llamadas entre servicios usan el cliente generado
  (`catalogo.Producto.objects.filter(...)`), firmadas con HMAC y una clave
  distinta por cada par de servicios.
- **`grpc_puente/`** — prototipo de la etapa 6 del plan del framework:
  contrato → protobuf en memoria (sin `protoc`), una puerta gRPC sobre el
  `ResourceHandler` del framework y un backend gRPC para el cliente generado.
- **`comun/`** — lo que el framework aún no ofrece y cada servicio necesita
  (configurar fuera de Django, elegir transporte, firma en FastAPI). Cada
  pieza apunta a su hallazgo.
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
     -d '{"cliente": "ana", "producto": 3, "cantidad": 1}'
curl "localhost:8000/pedidos?cliente=ana"
curl -X POST localhost:8000/pedidos/1/cancelar -H 'content-type: application/json' -d '{}'
curl "localhost:8001/reportes/stock-bajo/?umbral=5"      # Django llamando al inventario
```

Los datos van a `.datos/` (SQLite); se siembran solos la primera vez.
`TIENDA_PERFIL` elige el perfil de seguridad del framework (`dev` por
defecto, que permite loopback). Bajo `internal` los servicios se tienen que
llamar por IP privada (`TIENDA_HOST_<SERVICIO>`), y hoy además hace falta el
arreglo de H-21 en el framework.

## Pruebas

```bash
pytest -q          # 64 pruebas, unos 10 segundos
```

| Fichero | Qué comprueba |
|:--|:--|
| `tests/test_tienda_e2e.py` | La malla entera arrancada, **dos veces**: servicios llamándose por HTTP y por gRPC. Compra, cancelación, errores de negocio campo a campo, compras simultáneas sin sobreventa, firma obligatoria, caída y recuperación del inventario, y que HTTP y gRPC devuelven los mismos registros |
| `tests/test_grpc_conformidad.py` | El puente gRPC contesta lo mismo que el fake HTTP del framework en 13 consultas, altas, PATCH y errores; y aplica el perfil de seguridad |
| `tests/test_carrera.py` | Las acciones del framework venden de más bajo concurrencia (H-09), y el update condicional de la demo lo evita |
| `tests/test_manual.py` | La versión a mano y la del framework dan el mismo resultado |
| `tests/test_hallazgos_framework.py` | Fija el comportamiento actual de cada hallazgo comprobable; fallará cuando el framework lo corrija |

## Medir

```bash
python bench/lineas.py      # líneas lógicas por pieza
python bench/medir.py       # latencias: a mano, framework HTTP, framework gRPC
```
