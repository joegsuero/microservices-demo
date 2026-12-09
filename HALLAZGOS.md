# Hallazgos: lo que la tienda enseñó sobre remote_framework

Probado contra la rama más reciente del framework al 2026-12-08:
`ccr-ed2de918-1zlg23`, commit `a7faee0` («Add the FastAPI adapter», tarea 4.2
del plan). Su propia suite pasa entera en este entorno (2086 pruebas, Python
3.13, **Django 6.1.4**).

Cada hallazgo dice qué pasa, cómo se comprobó y qué se propone. Las
secciones 1 a 6 son el informe tal como se escribió; la sección 0 dice qué
fue de cada hallazgo.

---

## 0. Estado (2026-12-09)

El framework corrigió todos los hallazgos en la rama
`claude/hallazgos-microservicios` (commits `04e89c3` a `ed6071b`), y esta demo
se rehízo encima: fijada a `ed6071b` en `pyproject.toml`. Lo que antes era una prueba que fijaba el fallo
(`tests/test_hallazgos_framework.py`) es ahora
`tests/test_hallazgos_corregidos.py`, que fija la corrección.

| Hallazgo | Estado | Dónde |
|:--|:--|:--|
| H-09 · acciones no atómicas | **Corregido** | Escritura condicional `update(pk, cambios, expected=)` y reintento de la acción (ADR-024). `StoreConCondicion` y el bucle de 409 de pedidos, borrados. `tests/test_carrera.py`: 30 reservas a la vez, exactamente 10 confirmadas con el `SQLAlchemyStore` tal cual; un store sin `expected` no arranca |
| H-10 · acciones/`update` síncronos en el cliente async | **Corregido** | `aact`, `aupdate`, `adelete`, `a<acción>()`; un backend async rechaza la llamada síncrona (`AsyncOnly`). El BFF ya no usa un cliente síncrono en un hilo |
| H-21 · la firma no era identidad bajo `internal` | **Corregido** | |
| H-03 / H-12 · cliente y pipeline asumían REST | **Corregido** | gRPC en el framework (ADR-025): `GrpcBackend` sobre la misma política, `grpc_server`, lock de protobuf versionado. `grpc_puente/` (586 líneas lógicas), borrado |
| H-06 · lógica de negocio del alta | **Corregido** | Hooks de escritura con compensación (ADR-026). `PedidoStore`, borrado: es el hook `al_crear` |
| H-11 · `Idempotency-Key` no honrada | **Corregido** | Toda puerta corre una vez cada escritura con clave (ADR-028); el cliente acepta `idempotency_key=`. Pedidos reserva y cancela con clave |
| H-01 · configurar fuera de Django | **Corregido** | `remote_framework.configure()`, que rechaza un nombre mal escrito. `comun/ajustes.py`, borrado |
| H-02 · transporte por servicio | **Corregido** | La `url` elige: `grpc://` o `http(s)://`, o la clave `transport`. La lógica de `comun/conexion.py` sobra; queda una utilidad de pruebas de 9 líneas |
| H-04 · `RemoteModel` a mano | **Corregido** | `class Existencia(RemoteModel, contract=Inventario.Existencia)` (ADR-031): campos, clave y URL del contrato; el transporte de su servicio, gRPC incluido; filtros, escrituras y parámetros comprobados antes de enviar; acciones como métodos. La sección `inventario_orm` y la copia campo a campo, borradas. Escrito a mano, `primary_key=True` da un error que dice «usa `pk_field`» |
| H-05 · estructuras anidadas (`Message`) | **Corregido** | `class Linea(Message)` (ADR-030). Un pedido tiene `lineas: list[Linea]` y un `detalle: list[Renglon]` de solo lectura con lo cobrado; el cliente dice qué línea falla (`element 1: cantidad: ...`) sin enviar. Ya no se filtran pedidos por producto: un mensaje no se filtra por dentro |
| H-07 · firma en FastAPI | **Corregido** | `remote_framework.fastapi.signed()`. `comun/firma_fastapi.py`, borrado |
| H-08 · «mayor que cero» | **Corregido** | `Field(ge=, gt=, le=, lt=, min_length=, pattern=)`, también en parámetros (`Annotated[int, Field(ge=1)]`), comprobado por servidor, respuesta y cliente antes de enviar, y exportado a OpenAPI (ADR-027) |
| H-16 · `search` desde el cliente | **Corregido** | `.search('martillo')`; el escaparate lo usa |
| H-18 · propagar errores | **Corregido** | Un hook o una acción responden solos el fallo de otro servicio; `install_error_handlers()` en las rutas propias de FastAPI. El `_error()` del BFF, borrado |
| H-19 · salud | **Corregido** | `/_health` en toda puerta HTTP, `grpc.health.v1` en gRPC, `ping()`/`aping()` en el cliente. El `/salud` del BFF los usa |
| H-20 · referencia a otro servicio | **Corregido** | `Field(ref='catalogo.Producto')` (ADR-029) |
| H-24 · valor inicial de un campo de solo lectura | **Corregido** | `Field(read_only=True, initial=0)` (ADR-027); también `estado` y `motivo_cancelacion` del pedido |
| H-17 · `__in` con una coma | **Corregido** | Parámetros repetidos para un servidor del contrato |
| H-22 · Django 6 | **Corregido** | 6.0 y 6.1 en CI y clasificadores |
| H-23 · documentación desfasada | **Corregido** | |
| H-13 / H-14 / H-15 (gRPC) | **Corregido** | Con ADR-025 |

**Dos cosas nuevas** salieron al rehacer la demo, y ya están corregidas en
`a427184`: un `grpc://` en claro bajo el perfil `public` se rechazaba en la
primera llamada y hablando de una URL `http` que nadie escribió (ahora al
construir el backend, diciendo «usa `grpcs://`»); y DRF acotaba la clave de
idempotencia por un usuario que detrás del middleware de firma no existe
(ahora por el key id que firmó).

**Con H-04 y H-05**, una cosa más salió al rehacer la demo, ya corregida en
`ed6071b`: por gRPC, el `RemoteModel` del contrato no encontraba el lock de
protobuf que está junto al contrato (le pasaba al backend la descripción del
servicio, no la clase que sabe en qué módulo vive). Las pruebas del framework
daban el lock en los ajustes y no lo vieron; la prueba de extremo a extremo
del informe de Django, sí.

El cambio de pedidos rompe el contrato `pedidos v1` (quita `producto`,
`cantidad`, `sku` y `precio_unitario`): `remote contract diff` lo marcaría
como incompatible. Aquí no hay consumidores desplegados y se queda en `v1`;
en un sistema real sería `v2`. El lock conservó los números y reservó los de
los campos quitados, así que un cliente viejo por gRPC no leería datos
cruzados.

**El código de la demo, antes y después** (líneas lógicas, `bench/lineas.py`):

| Pieza | a7faee0 | a427184 | ed6071b |
|:--|--:|--:|--:|
| Inventario (FastAPI + SQLAlchemy, HTTP + gRPC) | 79 | 58 | 58 |
| Pedidos (Flask + SQLAlchemy, HTTP + gRPC) | 99 | 76 | 87 |
| BFF tienda (FastAPI async) | 102 | 75 | 79 |
| Catálogo (Django, HTTP + gRPC) | 110 | 111 | 104 |
| Pegamento que faltaba en el framework (`comun/`) | 40 | 0 | 0 |
| Prototipo gRPC (`grpc_puente/`) | 586 | 0 | 0 |

Pedidos y el BFF crecen porque hacen más: pedidos de varias líneas, con
compensación por línea y errores por línea. El catálogo baja aunque su
`RemoteModel` ahora habla también gRPC.

**Latencia**: la máquina compartida estaba más lenta que el día anterior, así
que se midió todo el mismo día. Compra completa, p50:

| | HTTP | gRPC |
|:--|--:|--:|
| Demo y framework anteriores (`c66c622` sobre `a427184`), hoy | 25,2 | 20,2 |
| Demo anterior sobre el framework nuevo, hoy | 21,4 | 18,1 |
| Esta demo (varias líneas) sobre `ed6071b`, dos ejecuciones | 23,5 / 23,7 | 16,2 / 18,4 |
| Registrado el día anterior (`bench/RESULTADOS.md` de entonces) | 16,7 | 12,6 |

Ni los mensajes ni el modelo del contrato la empeoran: la diferencia con el
día anterior es la máquina. La consulta de productos por `id__in` que
sustituye al `get` cuesta unos 0,6 ms más (3,94 frente a 3,35 ms medido
aparte). `bench/RESULTADOS.md` es la segunda ejecución.

---

## 1. Veredicto

**Sí: con el framework, comunicar varios servicios es claramente mejor que
hacerlo a mano.** Lo que lo demuestra:

| | A mano (`requests`) | Con el framework |
|:--|--:|--:|
| Líneas para las 5 operaciones que la tienda usa de catálogo e inventario | 107 | 15 |
| Resultado contra los mismos servidores | — | idéntico (`tests/test_manual.py`) |
| Validación del filtro antes de salir a la red | no | sí |
| Cortacircuitos, deadline propagado, traza, contexto | no | sí, sin código |
| SSRF + IP fijada, mTLS/SPIFFE, rotación de secretos | no | sí, sin código |
| Fake para las pruebas | no (mocks de HTTP) | `fake(Contrato)`: el servidor real en memoria |
| Pasar de HTTP a gRPC | reescribir el cliente | cambiar la `url` (`grpc://`) |
| Sobrecoste por llamada HTTP (p50, loopback) | — | +0,3 a +0,6 ms |

Líneas lógicas, sin comentarios ni docstrings (`python bench/lineas.py`).
Latencias en `bench/RESULTADOS.md`.

Y por el lado servidor: cada servicio sirve su contrato **por HTTP y por gRPC**
en 79–110 líneas, incluido su dominio, su tabla y su arranque. Los tres
frameworks (Django + DRF, FastAPI, Flask) contestan exactamente lo mismo
porque los tres usan el mismo `ResourceHandler`; las pruebas lo comprueban
consulta a consulta, también contra gRPC.

**Pero hay un fallo grave** que hay que corregir antes de que nadie use
acciones en producción: las acciones no son atómicas (H-09). Y hay huecos
que hoy obligan a cada equipo a escribir el mismo pegamento (`comun/`, 40
líneas): configurar fuera de Django, elegir transporte, autenticar la firma
en FastAPI.

---

## 2. Hallazgos, por gravedad

### Crítico

#### H-09 · Las acciones no son atómicas: se vende más de lo que hay
`ResourceHandler.act()` hace tres pasos sin transacción ni condición: lee el
registro (`store.get`), llama a la implementación y escribe los cambios que
devuelve (`store.update`). Dos peticiones simultáneas leen el mismo valor y la
segunda pisa a la primera.

- **Comprobado** (`tests/test_carrera.py`): 30 reservas de 1 unidad a la vez
  contra 10 existencias con el `SQLAlchemyStore` tal cual → **30 confirmadas, y
  la columna `reservada` queda en 1**. Sobreventa y pérdida de escrituras a la
  vez, sin un solo error.
- La implementación devuelve valores absolutos (`reservada = 4`), así que ni
  siquiera un `UPDATE` atómico la salvaría: hace falta saber contra qué valor
  se decidió.
- **Rodeo de la demo** (`services/inventario_fastapi/dominio.py`): la acción
  devuelve además `_si` (los valores que leyó) y un `StoreConCondicion` hace
  `UPDATE … WHERE reservada = <leída>`; si no toca ninguna fila, 409. Con eso:
  exactamente 10 confirmadas; en una ejecución de muestra, además, 169 conflictos detectados y reintentados.
  El llamante (pedidos) reintenta el 409 hasta tres veces.
- **Propuesta.** Que sea seguro por defecto, no opcional:
  1. `Store.update(pk, values, expected=None)`: condicional, `Conflict` (409)
     si `expected` ya no se cumple. `ResourceHandler.act()` pasa como
     `expected` los campos que devuelve la implementación, con el valor que
     tenían al leer. `MemoryStore` lo hace bajo su lock, `SQLAlchemyStore` y
     `DjangoStore` con `WHERE`.
  2. Opcional: `Store.transaction(pk)` para stores que puedan bloquear
     (`SELECT … FOR UPDATE`, `select_for_update()` en Django).
  3. El cliente generado reintenta un 409 de una acción solo si es
     idempotente; si no, lo entrega como `RemoteConflict`.
  Es la misma pieza que la tarea 7.3 (`ETag`) necesitará; conviene hacerla
  una vez.

### Alto

#### H-10 · Con el cliente asíncrono, acciones y `update` usan el transporte síncrono
`ResourceClient.act()` y `update()` llaman a `backend.request()` y
`backend.patch()`, que en `AsyncHttpBackend` son los heredados de
`HttpBackend`: síncronos, sobre `requests`.

- En producción: una acción llamada desde FastAPI **bloquea el event loop**
  mientras dura la petición, y no pasa por el transporte `httpcore`.
- En un fake (`fake(...).async_client()`), la acción **se escapa a la red
  real**: intentó conectar a `127.0.0.1:80` en vez de al servidor en memoria
  (`test_h10_...`).
- No existen `aact`, `aupdate`, `adelete`. La tienda tiene que mantener un
  segundo cliente síncrono y llamarlo con `asyncio.to_thread`.
- **Propuesta.** `aact()`, `aupdate()`, `adelete()` en `ResourceClient` y
  `arequest()` en el backend async; y que el backend async **rechace** las
  llamadas síncronas (`TypeError` que diga cuál usar) en vez de heredarlas.

#### H-21 · Bajo `internal`, la firma HMAC no cuenta como identidad
`HttpBackend._check_identity_requirement()` acepta un `auth_method` o un
certificado cliente, pero no un `signing_key`. Una firma con key id, nonce y
cuerpo firmado identifica al llamante **mejor** que un token al portador (no
se puede reutilizar ni trasplantar a otra petición), y las puertas del
framework (`serving.signed()`) la aceptan como autenticación. El resultado es
asimétrico: un servicio firmado no puede llamar bajo `internal` sin añadir un
token de relleno, que es justo la credencial débil que el perfil quiere evitar.

- **Comprobado**: la tienda no arranca con `TIENDA_PERFIL=internal`
  (`test_h21_...`). Con una línea añadida a esa función
  (`if self.signer is not None: return`), aplicada temporalmente en una copia
  local, la malla completa funciona bajo `internal` por HTTP y por gRPC,
  llamándose por IP privada. El framework se restauró byte a byte después.
- **Propuesta**: esa línea, su prueba, y que `remote doctor` lo refleje.

#### H-03 / H-12 · El cliente generado y el pipeline asumen REST
Lo que hizo falta tocar para enchufar gRPC (`grpc_puente/cliente.py`):

- `ResourceClient.act()` construye una URL con `backend._build_url()` y llama
  a `backend.request('POST', url, json=…)`. Un backend gRPC tiene que fingir
  URLs (`'Existencia|SKU|reservar/'`) para recibir la acción.
- La interfaz de backend que usa `RemoteQuerySet` es la de `BaseBackend`
  (pensada para `RemoteModel`): `list(model, filters, …)` con los filtros ya
  como dict de query string. Funciona, pero es implícita: no hay un
  `Protocol` que diga qué tiene que implementar un backend de contrato.
- `pipeline.py` (reintentos, cortacircuitos, deadline, firma, traza) habla de
  métodos HTTP, URLs, redirecciones y códigos de estado. El backend gRPC tuvo
  que reimplementar en pequeño reintentos, cortacircuitos y deadline (~60
  líneas). El plan (6.3) dice «la política sigue siendo el pipeline»: hoy no
  se puede.
- **Propuesta**, antes de la etapa 6:
  1. Un `ContractBackend` explícito: `list(resource, query)`, `get`,
     `create`, `update(partial=)`, `delete`, `act(resource, pk, action,
     params)`, y sus gemelos `a*`. Que reciba el `Query` neutro (ya existe en
     `binding/rest.py`) y no un dict de query string.
  2. El pipeline sobre una descripción neutra de la operación (`idempotente`,
     clave del destino para el cortacircuitos, bytes y ruta a firmar) y un
     resultado neutro (`ok` / `fallo reintentable` / `error definitivo`).
     HTTP y gRPC lo traducen en sus bordes.

#### H-06 · No hay sitio para la lógica de negocio del alta
Crear un pedido es consultar el catálogo, reservar en el inventario y
guardar, compensando si lo último falla. El framework valida el alta con el
contrato y la manda directa al `Store`: no hay un punto intermedio. La demo
mete la orquestación en `PedidoStore.create()` (`services/pedidos_flask/app.py`),
mezclando persistencia con negocio en una pieza que se suponía intercambiable
(el fake usaría un `MemoryStore` sin esa lógica).

- **Propuesta**: lo mismo que ya existe para las acciones, para las
  operaciones CRUD: `hooks={'Pedido': {'create': fn(values) -> values}}` en
  `serve()`/`asgi_app`/`wsgi_app`/`contract_router`/`fake()`, que corre
  después de validar y antes del store. Y **acciones de servicio** (sin `pk`,
  `POST /v1/pedidos/comprar/`), que el plan 2.8 dejaba abierto: muchas
  operaciones de negocio no cuelgan de un registro.

#### H-11 · `Idempotency-Key` se envía pero nadie la honra
Ya en el plan (7.1). Lo que la demo añade: `reservar` no puede ser idempotente
sin ella, así que un timeout en `pedidos → inventario` deja la duda de si la
reserva se hizo, y un reintento manual reservaría dos veces. `cancelar` es
idempotente solo porque su lógica lo es (mira el estado), no por la clave.

### Medio

#### H-01 · Configurar el framework fuera de Django no tiene API
Sin Django, los ajustes salen de un objeto global
(`config.AGNOSTIC_SETTINGS`) que no tiene forma pública de escribirse.
Además `RemoteSettings(**kwargs)` **ignora en silencio** una clave mal escrita
(`REMOTE_MODEL_SIGNNG_KEY` deja la firma desactivada sin aviso,
`test_h01_...`), al contrario que `REMOTE_SERVICES`, que sí las rechaza.
- **Rodeo**: `comun/ajustes.py::configurar()`.
- **Propuesta**: `remote_framework.configure(**settings)` que rechace nombres
  desconocidos, y lectura de `REMOTE_SERVICES` desde el entorno
  (`REMOTE_SERVICES__CATALOGO__URL=…`). La extensión de Flask (5.1) y el
  adaptador de FastAPI deberían usarla.

#### H-02 · El transporte no es configurable por servicio
`client(Contrato)` construye siempre un `HttpBackend`, aunque la sección de
`REMOTE_SERVICES` tenga una clave `backend` (válida, y se ignora:
`test_h02_...`). `remote_client()` de FastAPI construye siempre un
`AsyncHttpBackend`. No hay clave `transport`, aunque la aceptación de la tarea
6.3 diga «cambiar `'transport': 'http'` por `'grpc'`».
- **Rodeo**: `comun/conexion.py::conectar()`.
- **Propuesta**: `'transport'` en `SERVICE_KEYS`, un registro de transportes,
  y que `client()` y `remote_client()` lo lean.

#### H-04 · El `RemoteModel` se escribe a mano y con otra noción de clave
`RemoteModel(contract=...)` sigue pendiente (2.6), así que
`services/catalogo_django/productos/models.py` repite el contrato del
inventario campo a campo, más `remote_endpoint = 'v1/existencias/'` (la
versión otra vez), y nada avisa si se separan. Además, declarar la clave
remota con `primary_key=True` (lo natural, y lo que el contrato dice con
`Field(pk=True)`) rompe Django (`models.E026`, porque `remote_id` ya es la
clave); hay que saber que se usa `pk_field = 'sku'`. Y un `RemoteModel` no
puede usar otro transporte: la interfaz de backend espera `model.resource`.
- **Propuesta**: terminar `RemoteModel(contract=...)`, que derive campos,
  `pk_field` y endpoint; mientras tanto, un check de Django que diga «usa
  `pk_field`» en vez del E026.

#### H-05 · El contrato no tiene estructuras anidadas
Sin `Message` ni `list[Message]`, un pedido es de un solo producto (no hay
líneas de pedido). El plan los menciona en 2.8 («qué tipos admite un
`Message`») pero no se implementaron.
- **Propuesta**: `Message` (estructura sin identidad), como tipo de campo y de
  parámetro de acción, con su forma JSON, OpenAPI y protobuf (un `message`
  anidado; ver la sección gRPC).

#### H-07 · FastAPI no trae la dependencia que verifica la firma del framework
`contract_router` delega la autenticación en `dependencies=`, pero solo las
puertas ASGI/WSGI tienen `serving.signed()`. Cada servicio FastAPI tiene que
escribir la suya leyendo el cuerpo.
- **Rodeo**: `comun/firma_fastapi.py` (20 líneas).
- **Propuesta**: `remote_framework.fastapi.signed(keys=None)`, que deje el
  llamante en `request.state`.

#### H-08 · El contrato no puede decir «mayor que cero»
`cantidad` se valida a mano dos veces (en `PedidoStore.create` y en la acción
`reservar`). Sin restricciones de valor, OpenAPI tampoco lo documenta.
- **Propuesta**: `Field(ge=, gt=, le=, lt=, pattern=)`, comprobadas por el
  handler y por el cliente antes de enviar, exportadas como
  `minimum`/`maximum`/`pattern`.

#### H-16 · `searchable=True` no se puede usar desde el cliente generado
El servidor acepta `?search=`, pero el cliente generado rechaza
`filter(search=…)` como filtro no declarado y no tiene `.search()`
(`test_h16_...`). La tienda usa `nombre__icontains` en su lugar.
- **Propuesta**: `ContractQuerySet.search(*términos)`, rechazado si el recurso
  no tiene campos buscables.

#### H-18 · Propagar errores de un servicio a otro es código repetido
Pedidos traduce `RemoteNotFound`/`RemoteValidationError`/`RemoteUnavailable`
de catálogo e inventario a `InvalidInput` o a un 503 propio; la tienda vuelve
a traducirlos a `HTTPException`. Es el mismo mapa escrito dos veces, y lo
será en cada servicio.
- **Propuesta**: (a) en el handler, que un `RemoteValidationError` o un
  `RemoteUnavailable`/`CircuitOpen` que escape de un hook o una acción se
  responda como 400 (con los errores por campo) o 503 sin código del usuario;
  (b) `remote_framework.fastapi.install_exception_handlers(app)`.

#### H-19 · No hay comprobación de salud
Ni las puertas exponen un `/_health` ni el cliente tiene `ping()`. La tienda
usa `objects.limit(1).acount()` contra cada servicio.

#### H-20 · Una referencia a otro servicio no se puede declarar
`Pedido.producto` es la clave de `Catalogo.Producto`, pero `ref=` solo admite
recursos del mismo servicio (y ni siquiera `'catalogo.Producto'` pasa la
validación del nombre, `test_h20_...`). Queda como `int` sin documentar.
- **Propuesta**: `Field(ref='catalogo.Producto')` como referencia externa: no
  se valida en el servidor (otro servicio), pero se documenta
  (`x-remote-ref` en OpenAPI) y habilita un `prefetch` entre servicios.

#### H-24 · Un campo de solo lectura con valor inicial se dice en tres sitios
`Existencia.reservada` empieza en 0. El contrato no lo admite
(«read-only, so … a default would never apply»), así que el valor se repite
en el `server_default` de la tabla, en `generate=` del fake
(`MemoryStore` lo exige) y en la cabeza de quien lea el contrato.
- **Propuesta**: `Field(read_only=True, initial=0)`: lo pone el servidor en
  cada alta, y los stores y fakes lo leen del contrato.

### Bajo

- **H-17 · `__in` con un valor que contiene una coma.** Se rechaza en voz
  alta (bien, `test_h17_...`), pero no hay forma de pedirlo. Parámetros
  repetidos (`sku__in=a&sku__in=b`) lo resolverían; en gRPC ya es un
  `repeated`.
- **H-22 · Versiones de Django.** La suite entera pasa con Django 6.1.4, pero
  `pyproject.toml`, el README y el badge dicen 4.2–5.2. Añadir 6.x a la
  matriz de CI y a los clasificadores. (De paso: Starlette avisa de que
  `TestClient` sobre `httpx` está obsoleto en favor de `httpx2`.)
- **H-23 · Documentación desfasada.** El README todavía dice, en «Serving a
  contract», «Early days: the client is still a `RemoteModel` you declare by
  hand», y el docstring de `contract.py` dice «Nothing is derived from a
  contract yet: no server, no client, no schema, no fakes». Las dos cosas ya
  no son ciertas.

---

## 3. gRPC: lo que el prototipo demuestra para la etapa 6

`grpc_puente/` (586 líneas) es un prototipo de las tareas 6.1–6.3: el
contrato se convierte en mensajes protobuf **en memoria**, sin `protoc` ni
código generado, una puerta gRPC sirve sobre los mismos `Store` y acciones, y
un `GrpcBackend` se enchufa al cliente generado. Es una prueba de diseño, no
el código final.

**Lo que salió bien, y confirma el plan:**

- **Sin `protoc` funciona.** `descriptor_pb2` + `DescriptorPool` +
  `message_factory.GetMessageClass` bastan (protobuf 7.36, grpcio 1.86); el
  servidor usa `method_handlers_generic_handler` y el cliente
  `channel.unary_unary` con los bytes. `a_proto()` escribe el `.proto` para
  otros lenguajes, estable byte a byte.
- **Reutilización total del lado servidor.** La puerta no tiene reglas
  propias: la lista se valida con `parse_list` del binding REST (los filtros
  del mensaje se pasan a texto), y altas, cambios y acciones pasan por el
  `ResourceHandler`. Por eso contesta igual que HTTP en las 13 consultas de
  `tests/test_grpc_conformidad.py` (incluidas `in` vacío, `exclude__in`,
  rebanadas, orden inverso, defaults y errores por campo). Una mutación del
  puente (ignorar `__in`) hace fallar dos de ellas.
- **La firma del framework vale tal cual.** `serving.signed()` verifica
  peticiones gRPC sin cambios: método `POST`, ruta `/catalogo.v1.Catalogo/
  GetProducto`, cuerpo = bytes del mensaje. La firma cubre el método gRPC y
  el mensaje, como pide la tabla del §6.3.
- **El cliente no cambia.** `inventario.Existencia.objects.filter(…)`,
  `.reservar()`, las páginas, los errores (`RemoteValidationError` con
  `error_dict`, `RemoteNotFound`…) son los mismos con los dos backends. En la
  malla, cambiar `TIENDA_TRANSPORTE=grpc` no cambia ningún resultado de las
  15 pruebas de punta a punta; `lsof` confirma que el tráfico entre servicios
  va entonces solo a los puertos 900x.
- **Es más rápido.** En loopback, un `get` pasa de 3,05 a 1,72 ms (p50) y una
  compra completa por los cuatro servicios de 15,2 a 11,8 ms.

**Decisiones que el prototipo obligó a tomar (H-13), para el ADR de 6.2/6.3:**

| Tema | Decisión del prototipo | Por qué |
|:--|:--|:--|
| `Decimal`, `date`, `datetime`, `UUID` | `string`, en la forma JSON del binding REST | El servidor reutiliza la validación del handler sin una segunda conversión. `Timestamp` sería más idiomático para otros lenguajes; es una decisión real del ADR |
| Nulos | `optional` de proto3 (presencia) en los campos `Optional` | Distingue `null` de `0`/`""` |
| Altas y PATCH | Mensaje `<Recurso>Escritura` con todo `optional` + máscara `repeated string campos` | proto3 no distingue una lista vacía de una no enviada, ni un null de un campo ausente |
| Filtros | Un campo por cada parámetro de `filter_parameters()` (`precio__lt`, `exclude__sku__in`…); `in` como `repeated` | La regla del ADR-005 §3: lo que no se declara no existe en el mensaje |
| Paginación | `limit`/`offset` y `count` en la respuesta; el cliente pide páginas hasta el total | Lo mismo que hace `HttpBackend.list` |
| Errores | Código gRPC + errores por campo en el metadato `x-errores` (JSON) | Funciona; lo estándar sería `google.rpc.BadRequest` en `grpc-status-details-bin` |
| Numeración | Orden de declaración, o un lock (`lock_de()` lo genera) | Decisión 6 del plan: en producción, solo el lock |

**Lo que el prototipo no tiene (H-14, H-15), y la etapa 6 tiene que tener o
negarse a arrancar:**

- **TLS/mTLS/SPIFFE**: el canal es en claro. Por eso el `GrpcBackend` **se
  niega a arrancar** bajo un perfil que exija cifrado (`public`) — probado.
- **Sí tiene** (añadido tras encontrarlo): destino validado con el
  `URLValidator` del framework, canal abierto contra la **IP aprobada** con el
  nombre como autoridad (`grpc.default_authority`), y **proxy del entorno
  desactivado** bajo `internal`. Esto último lo destapó la prueba: `grpcio` lee
  `HTTPS_PROXY` por su cuenta, y bajo `internal` mandaba el tráfico entre
  servicios al proxy del entorno (cortacircuitos abierto, todo 503). Es
  exactamente el control de la tarea 0.4, y gRPC lo necesita igual.
- **Async real**: las versiones `a*` del backend gRPC usan hilos; la final
  debería usar `grpc.aio`.
- **Política**: reintentos, cortacircuitos y deadline reimplementados (H-12).

---

## 4. Multi-framework: cómo quedó cada uno

| Servicio | Framework | Cómo sirve el contrato | Qué hizo falta además |
|:--|:--|:--|:--|
| catálogo | Django + DRF | `serve()` sobre dos modelos; firma con `RemoteSignatureMiddleware` | nada: es el camino más maduro |
| inventario | FastAPI + SQLAlchemy | `contract_router` sobre `SQLAlchemyStore` | la dependencia de firma (H-07) y el store condicional (H-09) |
| pedidos | Flask + SQLAlchemy | `wsgi_app` bajo `DispatcherMiddleware('/api')` | `configurar()` (H-01); ningún adaptador de Flask necesario |
| tienda | FastAPI (async) | solo consume | un segundo cliente síncrono para las acciones (H-10) |

Y en cada uno, la puerta gRPC del prototipo sobre los mismos stores
(`DjangoStore` en el catálogo, arrancada en un hilo junto a Django).

Llamadas entre frameworks comprobadas: Flask → Django, Flask → FastAPI,
Django → FastAPI (con el cliente generado **y** con un `RemoteModel`), y
FastAPI → los tres. Todas por HTTP y por gRPC.

Conclusión para el plan: **la apuesta de «dos puertas y ergonomía fina» (§3.3)
se confirma.** Flask no necesitó adaptador: `wsgi_app` + `DispatcherMiddleware`
es suficiente. Lo que la tarea 5.1 debería aportar es sobre todo
configuración (H-01) y la firma como `before_request`, no rutas.

---

## 5. Lo que mejor funcionó

- **Un contrato, cuatro servidores idénticos.** No apareció ni una diferencia
  de comportamiento entre DRF, FastAPI, WSGI y gRPC: misma validación, mismos
  errores por campo, mismas páginas. Es el resultado del `ResourceHandler`
  único y de la suite de conformidad, y es la mayor ventaja frente a hacerlo
  a mano.
- **Errores que viajan.** «solo hay 2 disponibles de TALA-03» nace en una
  acción del inventario (FastAPI), atraviesa pedidos (Flask) y llega a la
  tienda en el campo `cantidad`, por los dos transportes.
- **Seguro por defecto.** Ninguna puerta arrancó sin decidir la autenticación;
  un llamante con una clave válida pero de otro par recibe 401
  (`test_cada_servicio_rechaza_…`); un filtro no declarado no sale a la red.
- **Resiliencia sin código.** Con el inventario caído, la tienda responde 503
  en milisegundos (cortacircuitos) y se recupera sola al volver
  (`test_si_cae_el_inventario_…`).
- **Paginación correcta.** El escaparate (64 productos, páginas de 20 y 50)
  sale entero sin que el código de la tienda sepa que hay páginas.
- **`fake(Contrato)`.** Las pruebas de conformidad usan el fake como
  referencia; fue también lo que destapó H-10.

---

## 6. Orden sugerido

1. **H-09** (atomicidad de acciones): antes que cualquier otra cosa que use
   acciones. Va con un ADR; el diseño de `expected=` sirve también para 7.3.
2. **H-21** (una línea) y **H-10** (`aact`/`aupdate`/`adelete`): bugs con
   arreglo pequeño y prueba clara.
3. **H-03/H-12** (backend de contrato y pipeline neutros): es lo que
   desbloquea la etapa 6 sin duplicar la política. El prototipo de esta demo
   sirve de banco de pruebas.
4. **H-01, H-02, H-07**: el pegamento de `comun/`, al framework.
5. **H-06** (hooks y acciones de servicio) y **H-05** (`Message`): lo que más
   amplía lo que el contrato puede decir de un servicio real.
6. El resto, en cualquier orden.
