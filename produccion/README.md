# mercado: un sistema de producción sobre remote-framework

Siete servicios Python que se hablan con
[remote-framework](https://github.com/joegsuero/remote-framework), montados
como se montarían en producción: perfil `internal`, una clave de firma por
pareja de servicios, Postgres por servicio, Redis compartido para nonces e
idempotencia, plazos y cortacircuitos, secretos por fichero, trazas y
registro JSON. Sirve para encontrar lo que al framework le falta; lo
encontrado está en [`../HALLAZGOS_PRODUCCION.md`](../HALLAZGOS_PRODUCCION.md).

```
 usuario ──JWT──▶ pasarela (FastAPI async) :8080
                    │  cuentas · catálogo · inventario · pedidos
                    ▼
   cuentas (Django)   catálogo (FastAPI)   inventario (gRPC + ASGI)
                                  ▲               ▲
                    pedidos (Flask) ── saga ──────┤── pagos (Flask)
                       │  outbox                  
                       ▼
                    relevo ──▶ Redis ──▶ notificaciones ──▶ correo (Mailpit)
```

| Directorio | Qué hay |
|:--|:--|
| `mercado/contratos/` | los cinco contratos y sus `*.lock.json` |
| `mercado/<servicio>/` | cada servicio; `comun/` es configuración, registro, trazas, base de datos y fallos inyectables |
| `config/<servicio>.toml` | los ajustes del framework de cada servicio |
| `scripts/` | `secretos.py` (genera y rota secretos), `componer.py` (genera `docker-compose.yml`), `ruedas.sh` (imagen sin red) |
| `tests/sistema/` | 25 pruebas contra la pila levantada: flujo, concurrencia, resiliencia, seguridad |

## Lo que pone el framework

Desde la versión con los ADR-047 a ADR-053, cuatro cosas que aquí se
escribían a mano las da `remote-framework`:

| Qué | Dónde | Antes |
|:--|:--|:--|
| El JWT del usuario | `pasarela/seguridad.py`: `bearer(secret=..., issuer=..., audience=...)`, con `aud` en los tokens que emite | verificación propia con PyJWT |
| Las tablas | `table_for(Contrato.Recurso, metadata)` en cada `dominio.py`, con los dígitos y lo único en `types=` y `unique=` | cuatro `sa.Table` que repetían cada campo |
| Lista para tráfico | `/api/_ready` (inventario: `/_ready`), que pregunta a la tabla y a Redis; la pasarela, solo a su Redis | un `select 1` por servicio, y la pasarela preguntando a los otros cuatro |
| Registros JSON | `comun/registro.py`: `ContextFilter` y `JsonFormatter`, con `extra={'data': ...}` | un formateador propio |

## Levantarlo

Hace falta Docker con Compose.

```sh
cd produccion
python scripts/secretos.py          # crea secretos/ (no se sube al repo)
docker compose build                # con red: instala de PyPI y del commit fijado del framework
MERCADO_CAOS=1 docker compose up -d # MERCADO_CAOS=1 permite inyectar fallos en las pruebas
```

Sin red en los contenedores, primero las ruedas:

```sh
scripts/ruedas.sh /ruta/a/remote-framework
docker compose build --build-arg PIP_ARGS="--no-index --find-links /ruedas"
```

Con la pila arriba:

- API: <http://127.0.0.1:8080/docs>
- Trazas: <http://127.0.0.1:16686> (Jaeger)
- Correos: <http://127.0.0.1:8025> (Mailpit)

## Probarlo

```sh
pip install -r requirements.txt pytest requests   # las de seguridad importan los servicios
pytest tests/sistema -q
```

Las pruebas de resiliencia paran y arrancan contenedores (pagos, Redis, el
relevo) y tardan algo más de un minuto en total. Sin `MERCADO_CAOS=1`, las
que inyectan fallos se saltan.

## Cambiar quién llama a quién

`LLAMADAS` en `scripts/secretos.py` es la única lista. Tras cambiarla:

```sh
python scripts/secretos.py && python scripts/componer.py
```

y añadir el destino en el `REMOTE_SERVICES` del `config/<servicio>.toml`.

## Rotar una clave de firma

```sh
python scripts/secretos.py --rotar firma-pedidos-pagos
```

Los dos servicios releen el fichero en unos segundos, sin reiniciar. Entre
máquinas distintas habría una ventana de 401 (P-20 en los hallazgos).
