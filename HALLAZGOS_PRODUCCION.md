# Hallazgos de producción: remote-framework en un sistema de verdad

Segunda pasada sobre el framework, esta vez con un proyecto pensado para
producción en `produccion/` (el «mercado»), no con la tienda de pruebas.
Fecha: 2026-12-16.

- **Framework probado:** `remote-framework` master `073aed8` (PRs #4 a #9
  fusionados). Los PRs abiertos #11 (CI por framework), #12 (los cinco
  defectos de mypy) y #13 (suite de conformidad) no cambian ningún hallazgo
  de aquí; dónde encajan está en la sección 4.
- **Entorno:** Python 3.13 en la imagen, Postgres 16, Redis 7, Jaeger,
  Mailpit, todo en Docker Compose. Python 3.9 no se probó.
- **Resultado:** 25 pruebas de sistema contra la pila levantada, 25 pasan
  (74 s). La suite original de la demo sigue igual (72 pasan, 2 saltadas).

Cada hallazgo tiene un número `P-NN` que también aparece en los comentarios
del código donde se nota. El orden de la sección 3 es el de la sección 5:
lo primero es lo que hoy cuesta dinero o datos.

> **Estado (2026-12-17).** Los 26 hallazgos están arreglados en
> `remote-framework` master `45d051b` (PRs #14 a #21, más #11 a #13 y #22).
> `produccion/requirements.txt` fija ese commit, y
> `test_pagos_lento_agota_el_plazo_sin_dejar_dinero_cobrado` comprueba ahora
> el comportamiento arreglado de P-10: un 201 y ningún cobro sin pedido.

---

## 1. Qué se construyó

Siete servicios, cinco puertas distintas del framework, todos detrás de una
pasarela que es lo único expuesto.

| Servicio | Puerta del framework | Datos | Qué hace |
|:--|:--|:--|:--|
| `pasarela` | FastAPI async, `remote_client`, `RemoteContextMiddleware` | ninguno | JWT del usuario final, API pública `/v1/...`, une catálogo y existencias con `gather` |
| `cuentas` | Django, `serve()` + `RemoteSignatureMiddleware` | Postgres | clientes, clave con hash fuera del contrato, acción `autenticar` |
| `catalogo` | FastAPI, `contract_router` + `signed()` | Postgres | productos |
| `inventario` | gRPC (`grpc_server`) y ASGI (`asgi_app`) a la vez | Postgres | existencias; `reservar`, `liberar`, `confirmar` con escritura condicional |
| `pagos` | Flask, `contract_blueprint` + `RemoteFramework` | Postgres | cobros; fallos y lentitud inyectables desde Redis |
| `pedidos` | Flask, hook de alta con compensación | Postgres | la saga: reservar → cobrar → confirmar, y cancelar con reembolso |
| `notificaciones` | `RemoteModel` del núcleo, `capture`/`restore` | Redis | trabajador que manda correos desde una cola con reintentos y cola de muertos |
| `relevo` | (proceso de `pedidos`) | Postgres | publica la *outbox* en Redis y concilia cobros huérfanos |

Lo de producción que se puso a propósito: perfil `internal`, una clave de
firma por pareja llamante→destino, `callers=` en cada recurso, nonces e
idempotencia en Redis compartido, plazos (`DEADLINE`) en toda la cadena,
reintentos y cortacircuitos por destino, secretos por fichero (`{file=...}`)
montados como *compose secrets*, contrato con `lock` versionado, trazas
OpenTelemetry, registro JSON, `/salud/vivo` y `/salud/listo`, usuario sin
privilegios en la imagen, imagen construible sin red.

Cómo levantarlo: `produccion/README.md`.

## 2. Lo que el framework hace bien

Comprobado con pruebas que fallarían si dejara de hacerlo.

- **Cinco puertas, un solo contrato.** La saga cruza Django, FastAPI, Flask,
  ASGI y gRPC y funcionó a la primera. El cliente no sabe qué hay detrás:
  cambiar inventario de HTTP a gRPC es cambiar la URL.
- **Idempotencia de verdad bajo carrera.** 8 altas a la vez con la misma
  clave dan un pedido y un cobro; 6 cancelaciones a la vez, un reembolso.
  Misma clave con otro cuerpo da 422 (`KeyReused`).
  (`test_concurrencia.py`)
- **Sin venta de más.** 20 pedidos a la vez (y ráfagas manuales de hasta
  60) sobre la misma existencia: nunca se reserva más de lo que hay. La escritura condicional
  de las acciones (ADR-024) aguanta con el `SQLAlchemyStore` tal cual.
- **Seguridad entre servicios.** Repetir una petición firmada da 401;
  la clave de otra pareja, 401; `callers=` impide que notificaciones cree
  pedidos aunque tenga una clave válida. (`test_seguridad.py`)
- **Falla cerrado.** Con Redis caído, toda escritura da 503
  (`SharedStoreUnavailable`), nunca una doble ejecución. (`test_resiliencia.py`)
- **Rotación de secretos en caliente.** Reescribir un fichero de firma con
  la pila sirviendo: 320 peticiones en 20 s, cero errores (ambos lados leen
  el mismo fichero y lo releen cada 5 s).
- **Contexto que sobrevive a una cola.** `capture()` en pedidos y
  `restore()` en el trabajador mantienen el id de correlación en los
  registros del correo.
- **`remote contract lock --check`** protege los cinco contratos en CI.
- **Mensajes de validación** por campo y por línea (`element 1: cantidad`)
  llegan bien hasta el usuario.

## 3. Lo que falla o falta

### P-10 · Un reintento tras un *timeout* choca con su propia clave y deja un cobro huérfano (crítico)

**Qué pasa.** Pasarela llama a pedidos con plazo de 3 s y 2 reintentos.
Pagos va lento; pedidos tarda más de 3 s. El cliente corta y reintenta con la
**misma** `Idempotency-Key`. Pedidos todavía está sirviendo la primera, así
que el handler responde `KeyInUse` (409, `handler.py:739`). El cliente no lo
trata como reintentable ni espera, y el 409 llega al usuario. Mientras tanto
la primera petición termina: el cobro queda **autorizado** y el pedido no
existe para el usuario. Visto en la pila: un cobro de 2100 DOP sin pedido.

**Cómo se reproduce.** `test_resiliencia.py::test_pagos_lento_agota_el_plazo_sin_dejar_dinero_cobrado`
(`caos pagos lento 6`). Sin la conciliación de `relevo.py` el cobro queda así.

**Qué se propone.**
1. Que el handler, ante `running`, espere un tiempo corto (o hasta el plazo
   de la petición) a que la primera acabe y devuelva su respuesta, como hacen
   Stripe y otros.
2. O que el 409 lleve `Retry-After` y el cliente lo trate como reintentable
   **solo** cuando la petición llevaba clave.
3. Mientras tanto, documentar que el `timeout` de quien llama tiene que ser
   mayor que el peor caso de la cadena; `remote doctor` podría avisarlo
   comparando plazos entre servicios.

Arreglo en la app: pasarela→pedidos con 9 s y un reintento
(`config/pasarela.toml`) y conciliación de cobros autorizados sin pedido.

### P-12 · Reintentar un alta compensada la da por buena sin stock (crítico, de diseño)

**Qué pasa.** El hook de alta reserva con clave `{pedido}-reservar-{sku}`,
falla el cobro y compensa liberando. Si quien llama repite el alta con la
misma clave de pedido, la reserva repetida devuelve la respuesta guardada de
la primera (ya liberada) y el pedido sale **confirmado sin stock**.

**Por qué es del framework.** La compensación no invalida la respuesta
idempotente del paso que deshace, y nada en la guía avisa de que las claves
de los pasos tienen que cambiar en cada intento.

**Se reproduce con** `test_resiliencia.py::test_repetir_un_alta_compensada_vuelve_a_reservar`
(con la clave por pedido falla).

**Qué se propone.** Que la compensación de un paso con clave marque esa
clave como «deshecha» (y que repetirla ejecute de nuevo), o que el hook
reciba una clave de intento ya hecha (`ctx.attempt_key`). Como mínimo, una
sección en la guía.

Arreglo en la app: una clave por intento (`{ref}-{uuid}`).

### P-13 · La compensación vive en memoria; una caída a mitad deja fugas

**Qué pasa.** La compensación de un hook corre en el mismo proceso. Si el
proceso muere entre cobrar y confirmar, o si la compensación falla (Redis
caído: liberar también necesita idempotencia), la reserva o el cobro quedan
colgados y nada los recupera. Inventario no guarda qué pedido reservó qué,
así que una reserva perdida no se puede conciliar.

**Qué se propone.** Un registro durable de la saga (pasos y
compensaciones pendientes en el store o en Redis) que un proceso reanude;
o al menos un gancho para que la app persista los pasos. Hoy la app lo
suple con `conciliar_cobros()` en el relevo, que solo cubre cobros.

### P-14 · El usuario final se pierde en el primer salto

**Qué pasa.** Pasarela autentica al usuario (JWT) y llama firmando con su
clave. En pedidos, `user_id` es `'pasarela'` (el id de la clave,
`serving.py:322`), no el usuario. Para pasar el usuario hay que encender
`REMOTE_MODEL_TRUST_IDENTITY_HEADERS`, que es **global** (cualquier llamante
con clave podría decir ser cualquier usuario) y `X-User-Id` **no entra en la
firma** (`signing.canonical_request` cubre método, ruta, hora, nonce y
cuerpo). (`test_seguridad.py`)

**Qué se propone.** Confianza en cabeceras de identidad **por llamante**
(`TRUST_IDENTITY_HEADERS = ['pasarela']`) y las cabeceras de identidad
dentro de lo firmado; separar `caller` (quién firma) de `user_id` (para quién).

### P-01 · Ninguna puerta crea un *span* de servidor

**Qué pasa.** `OpenTelemetryInstrumentation` crea *spans* de cliente y
extrae el contexto entrante, pero ninguna puerta (Django, Flask, ASGI, gRPC)
abre un *span* de servidor. En Jaeger, cuentas, inventario y pagos no
aparecen; solo pasarela y catálogo, porque FastAPI tiene los suyos.

**Qué se propone.** Un *span* `SERVER` por petición en el `ambient()` común
de las puertas (`serving.py`), con recurso, operación y resultado. Es el
mismo sitio para todas.

### P-08 · Un servicio parado da 500 en vez de 503

**Qué pasa.** Con `docker stop pagos`, el nombre deja de resolver. El
validador de URL del perfil `internal` resuelve antes de enviar
(`security.py:209`) y lanza `SecurityError` («A destination that cannot be
resolved cannot be validated»), que es **no reintentable** y no cuenta para
el cortacircuitos. Pedidos registra «Unhandled error serving POST» y
responde 500; la pasarela lo muestra como 503 porque su puerta FastAPI
traduce cualquier fallo de la dependencia. Un servicio parado es el fallo
más común de un despliegue y aquí se ve como un error de programación.

**Qué se propone.** Distinguir «no resuelve» (fallo de transporte:
reintentable, cuenta para el cortacircuitos, 503 aguas arriba) de «resuelve
a una dirección prohibida» (seguridad).

### P-15 · Una fila caliente agota los reintentos optimistas (409)

**Qué pasa.** Con 20 pedidos a la vez sobre la misma existencia, alguno
agota los 4 intentos de la escritura condicional y recibe 409. Nunca se
vende de más, pero el usuario ve un error que no es suyo.

**Qué se propone.** Una opción de acción con bloqueo (`SELECT ... FOR
UPDATE` en el `SQLAlchemyStore`) o un número de reintentos con espera
configurable por acción.

### P-18 · Los errores filtran nombres internos hasta la API pública

El detalle de un fallo encadena los mensajes de cada salto
(`backends/http.py:592`): «Error in CREATE Pedido: 409 - … Error in
ReservarExistencia …». Si la app no lo reescribe, el usuario final ve la
topología. **Propuesta:** mensaje propio por servicio y la cadena solo en
el registro, con el id de correlación.

### P-07 · `remote doctor` da críticos falsos en una configuración correcta

Con `--config <servicio>.toml --env`, en los siete servicios:
- `base-url.missing` e `identity.missing` (CRITICAL) aunque todo destino está
  en `REMOTE_SERVICES` con su URL y su clave;
- `base-url.scheme` (CRITICAL) para `grpc://`, que es una URL válida;
- `resilience.retries-clipped` para servicios que no llaman a nadie, porque
  mira los valores globales por defecto.

Sin `--config`, el doctor no ve el fichero que la app carga con
`configure()` y opina sobre los valores por defecto sin decirlo. Como
`doctor` sale con 1 ante un crítico, hoy no se puede usar como puerta de
despliegue.

### P-02 y P-03 · Contraseñas: no hay campos de solo escritura, y la idempotencia guardaría el cuerpo

- **P-02.** No hay `Field(write_only=True)`. Para dar de alta un cliente
  con clave hacen falta dos llamadas no atómicas (alta y `fijar_clave`).
- **P-03.** La huella de idempotencia es SHA-256 **sin sal** del cuerpo
  (`handler.py:733`) y la respuesta completa se guarda en Redis en claro.
  Una acción `autenticar` idempotente dejaría en Redis un hash de la clave
  atacable por diccionario. La app la hizo no idempotente.

**Propuesta:** campos de solo escritura (excluidos también de la huella y
de la respuesta guardada) y huella con HMAC con un secreto del servicio.

### P-04, P-05 · Configuración

- **P-04.** `configure()` no se puede usar en Django (sus ajustes mandan);
  hay que leer el TOML con `FileSource` y volcarlo en `settings.py`. Un
  `remote_framework.django.load_settings(path, globals())` lo resolvería.
- **P-05.** `REMOTE_MODEL_REMOTE_SERVICES` desde el entorno reemplaza el
  diccionario entero; no se puede cambiar solo la URL de un destino.
  La app lo resuelve con un `Source` propio (`comun/configuracion.py`).

### P-06, P-09, P-11 · Huecos en los hooks y el contexto

- **P-06.** El hook de alta no conoce el id que asignará el store ni la
  `Idempotency-Key` de entrada; la app inventa una `referencia`.
- **P-09.** Para una *outbox* (evento en la misma transacción que la fila)
  hay que subclasear `SQLAlchemyStore`: el hook corre fuera de su transacción.
- **P-11.** `capture()` siempre lleva el plazo de la petición; un trabajo
  diferido lo hereda vencido y hay que borrarlo a mano.

### Menores

- **P-16.** `install_error_handlers()` convierte el 422 del servicio en 400 y
  anida `{"detail": {"detail": [...]}}`.
- **P-17.** `from remote_framework import client` da el módulo, no la
  función; hay que escribir `from remote_framework.client import client`.
- **P-19.** Un 503 que el destino da por **su** Redis cuenta para el
  cortacircuitos del que llama igual que una caída: tras volver Redis, 10 s
  más de 503.
- **P-20.** Una sola clave por llamante: la rotación sin errores funciona
  porque los dos lados leen el mismo fichero; entre máquinas distintas hay
  una ventana de hasta 5 s de 401. Hace falta aceptar dos claves a la vez.
- **P-21.** El prefijo de las claves de Redis no se configura; dos entornos
  en el mismo Redis chocan.
- **P-22.** `Field(min_length=)` no vale para listas; un pedido sin líneas
  se rechaza en el hook, no en el contrato.
- **P-23.** Las acciones solo ven los campos del contrato y no hay acciones
  de servicio (sin recurso).
- **P-24.** `DependencyFailed` (503) no está en la guía.
- **P-25.** `contract lock` no detecta que una acción pase de idempotente a
  no idempotente.

## 4. Los PRs abiertos

- **#13 (suite de conformidad)** es el sitio natural para P-01, P-08 y P-14:
  son comportamientos que las cinco puertas deben compartir (span de
  servidor, 503 ante destino que no resuelve, de dónde sale `user_id`).
- **#12 (defectos de mypy)** no toca nada de aquí.
- **#11 (CI por framework)** tampoco; la pila de `produccion/` no corre en CI
  (necesita Docker y GitHub Actions no corre en la cuenta).

## 5. Próximos pasos, por prioridad

1. **P-10**: que una petición con clave en curso espere o se reintente,
   en vez de dar 409. Es el que pierde dinero.
2. **P-12 y P-13**: claves de paso por intento hechas por el framework y un
   registro durable de compensaciones.
3. **P-14**: confianza de identidad por llamante y cabeceras de identidad firmadas.
4. **P-01**: span de servidor en `serving.ambient()`, probado en #13.
5. **P-08**: «no resuelve» como fallo de transporte.
6. **P-07**: el doctor leyendo `REMOTE_SERVICES` y aceptando `grpc://`.
7. **P-02 / P-03**: campos de solo escritura y huella con HMAC.
8. **P-15**: acciones con bloqueo o reintentos configurables.
9. **P-18**: errores públicos sin la cadena interna.
10. El resto (P-04, P-05, P-06, P-09, P-11, P-16 a P-25), en cualquier orden.

Lo que no se probó y convendría: Python 3.9, carga sostenida (solo ráfagas
de hasta 60 pedidos), varios procesos de cada servicio detrás de un
balanceador, y Redis en clúster.
