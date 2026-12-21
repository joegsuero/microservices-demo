# Findings: what the shop taught us about remote_framework

> This is a dated record. The commit hashes and branch names in it come from the
> framework's history before it was published, so they don't exist in the public
> repository; the demo now pins a commit of its public `master`.

Tested against the framework's most recent branch as of 2026-12-08:
`ccr-ed2de918-1zlg23`, commit `a7faee0` ("Add the FastAPI adapter"). Its own
suite passes in full in this environment (2086 tests, Python 3.13,
**Django 6.1.4**).

Each finding says what happens, how it was checked and what is proposed.
Sections 1 to 6 are the report as it was written; section 0 says what became
of each finding.

---

## 0. Status (2026-12-09)

The framework fixed every finding on the branch
`claude/hallazgos-microservicios` (commits `04e89c3` to `ed6071b`), and this
demo was rebuilt on top of it: pinned to `ed6071b` in `pyproject.toml`. What
used to be a test that pinned the failure (`tests/test_framework_findings.py`)
is now `tests/test_fixed_findings.py`, which pins the fix.

| Finding | Status | Where |
|:--|:--|:--|
| H-09 · non-atomic actions | **Fixed** | Conditional write `update(pk, changes, expected=)` and retry of the action. `ConditionalStore` and the orders 409 loop, deleted. `tests/test_race.py`: 30 reservations at once, exactly 10 confirmed with a plain `SQLAlchemyStore`; a store without `expected` refuses to start |
| H-10 · sync actions/`update` in the async client | **Fixed** | `aact`, `aupdate`, `adelete`, `a<action>()`; an async backend rejects the sync call (`AsyncOnly`). The BFF no longer uses a sync client in a thread |
| H-21 · the signature was not identity under `internal` | **Fixed** | |
| H-03 / H-12 · client and pipeline assumed REST | **Fixed** | gRPC in the framework: `GrpcBackend` on the same policy, `grpc_server`, versioned protobuf lock. `grpc_bridge/` (586 logical lines), deleted |
| H-06 · business logic on create | **Fixed** | Write hooks with compensation. `OrderStore`, deleted: it is the `on_create` hook |
| H-11 · `Idempotency-Key` not honoured | **Fixed** | Every door runs each keyed write once; the client accepts `idempotency_key=`. Orders reserves and cancels with a key |
| H-01 · configuring outside Django | **Fixed** | `remote_framework.configure()`, which rejects a misspelled name. `common/settings.py`, deleted |
| H-02 · transport per service | **Fixed** | The `url` chooses: `grpc://` or `http(s)://`, or the `transport` key. The logic in `common/connection.py` is no longer needed; a 9-line test helper remains |
| H-04 · hand-written `RemoteModel` | **Fixed** | `class Stock(RemoteModel, contract=Inventory.Stock)`: fields, key and URL from the contract; its service's transport, gRPC included; filters, writes and parameters checked before sending; actions as methods. The `inventory_orm` section and the field-by-field copy, deleted. Written by hand, `primary_key=True` gives an error that says "use `pk_field`" |
| H-05 · nested structures (`Message`) | **Fixed** | `class Line(Message)`. An order has `lines: list[Line]` and a read-only `items: list[LineItem]` with what was charged; the client says which line fails (`element 1: quantity: ...`) without sending. Orders are no longer filtered by product: a message is not filtered by its contents |
| H-07 · signature in FastAPI | **Fixed** | `remote_framework.fastapi.signed()`. `common/fastapi_signing.py`, deleted |
| H-08 · "greater than zero" | **Fixed** | `Field(ge=, gt=, le=, lt=, min_length=, pattern=)`, in parameters too (`Annotated[int, Field(ge=1)]`), checked by the server, by the response and by the client before sending, and exported to OpenAPI |
| H-16 · `search` from the client | **Fixed** | `.search('hammer')`; the storefront uses it |
| H-18 · propagating errors | **Fixed** | A hook or an action answers another service's failure on its own; `install_error_handlers()` for FastAPI's own routes. The BFF's `_error()`, deleted |
| H-19 · health | **Fixed** | `/_health` on every HTTP door, `grpc.health.v1` on gRPC, `ping()`/`aping()` in the client. The BFF's `/health` uses them |
| H-20 · reference to another service | **Fixed** | `Field(ref='catalog.Product')` |
| H-24 · initial value of a read-only field | **Fixed** | `Field(read_only=True, initial=0)`; also the order's `status` and `cancel_reason` |
| H-17 · `__in` with a comma | **Fixed** | Repeated parameters for a contract server |
| H-22 · Django 6 | **Fixed** | 6.0 and 6.1 in CI and classifiers |
| H-23 · outdated documentation | **Fixed** | |
| H-13 / H-14 / H-15 (gRPC) | **Fixed** | With gRPC support in the framework |

**Two new things** came up while rebuilding the demo, and are already fixed
in `a427184`: a plaintext `grpc://` under the `public` profile was rejected on
the first call, talking about an `http` URL nobody wrote (now it is rejected
when the backend is built, saying "use `grpcs://`"); and DRF scoped the
idempotency key by a user that doesn't exist behind the signature middleware
(now by the key id that signed).

**With H-04 and H-05**, one more thing came up while rebuilding the demo,
already fixed in `ed6071b`: over gRPC, the contract's `RemoteModel` did not
find the protobuf lock next to the contract (it passed the backend the
service description, not the class that knows which module it lives in).
The framework's tests passed the lock in the settings and didn't see it; the
end-to-end test of the Django report did.

The orders change breaks the `orders v1` contract (it removes `product`,
`quantity`, `sku` and `unit_price`): `remote contract diff` would flag it as
incompatible. There are no deployed consumers here, so it stays at `v1`; in a
real system it would be `v2`. The lock kept the numbers and reserved those
of the removed fields, so an old gRPC client would not read crossed data.

**The demo's code, before and after** (logical lines, `bench/lines.py`):

| Piece | a7faee0 | a427184 | ed6071b |
|:--|--:|--:|--:|
| Inventory (FastAPI + SQLAlchemy, HTTP + gRPC) | 79 | 58 | 58 |
| Orders (Flask + SQLAlchemy, HTTP + gRPC) | 99 | 76 | 87 |
| Shop BFF (async FastAPI) | 102 | 75 | 79 |
| Catalog (Django, HTTP + gRPC) | 110 | 111 | 104 |
| Glue missing from the framework (`common/`) | 40 | 0 | 0 |
| gRPC prototype (`grpc_bridge/`) | 586 | 0 | 0 |

Orders and the BFF grow because they do more: multi-line orders, with
compensation per line and errors per line. The catalog shrinks even though
its `RemoteModel` now speaks gRPC too.

**Latency**: the shared machine was slower than the day before, so everything
was measured on the same day. Full purchase, p50 (ms):

| | HTTP | gRPC |
|:--|--:|--:|
| Previous demo and framework (`c66c622` on `a427184`), today | 25.2 | 20.2 |
| Previous demo on the new framework, today | 21.4 | 18.1 |
| This demo (multi-line) on `ed6071b`, two runs | 23.5 / 23.7 | 16.2 / 18.4 |
| Recorded the day before (`bench/RESULTS.md` at the time) | 16.7 | 12.6 |

Neither the messages nor the contract's model make it worse: the difference
from the day before is the machine. The product query by `id__in` that
replaces the `get` costs about 0.6 ms more (3.94 vs 3.35 ms, measured
separately). `bench/RESULTS.md` is the second run.

---

## 1. Verdict

**Yes: with the framework, making several services talk is clearly better
than doing it by hand.** What shows it:

| | By hand (`requests`) | With the framework |
|:--|--:|--:|
| Lines for the 5 catalog and inventory operations the shop uses | 107 | 15 |
| Result against the same servers | n/a | identical (`tests/test_manual.py`) |
| Filter validation before going to the network | no | yes |
| Circuit breaker, propagated deadline, trace, context | no | yes, no code |
| SSRF + pinned IP, mTLS/SPIFFE, secret rotation | no | yes, no code |
| Fake for tests | no (HTTP mocks) | `fake(Contract)`: the real server in memory |
| Moving from HTTP to gRPC | rewrite the client | change the `url` (`grpc://`) |
| Overhead per HTTP call (p50, loopback) | n/a | +0.3 to +0.6 ms |

Logical lines, without comments or docstrings (`python bench/lines.py`).
Latencies in `bench/RESULTS.md`.

And on the server side: each service serves its contract **over HTTP and
over gRPC** in 79 to 110 lines, including its domain, its table and its
startup. The three frameworks (Django + DRF, FastAPI, Flask) answer exactly
the same because all three use the same `ResourceHandler`; the tests check
it query by query, against gRPC too.

**But there is a serious bug** that must be fixed before anyone uses actions
in production: actions are not atomic (H-09). And there are gaps that today
force every team to write the same glue (`common/`, 40 lines): configuring
outside Django, choosing the transport, authenticating the signature in
FastAPI.

---

## 2. Findings, by severity

### Critical

#### H-09 · Actions are not atomic: more is sold than there is
`ResourceHandler.act()` does three steps with no transaction and no
condition: it reads the record (`store.get`), calls the implementation and
writes the changes it returns (`store.update`). Two simultaneous requests
read the same value and the second overwrites the first.

- **Checked** (`tests/test_race.py`): 30 reservations of 1 unit at once
  against 10 in stock with a plain `SQLAlchemyStore` → **30 confirmed, and
  the `reserved` column ends at 1**. Overselling and lost writes at the same
  time, without a single error.
- The implementation returns absolute values (`reserved = 4`), so not even an
  atomic `UPDATE` would save it: you need to know which value the decision
  was made against.
- **The demo's workaround** (`services/inventory_fastapi/domain.py`): the
  action also returns `_if` (the values it read) and a `ConditionalStore` does
  `UPDATE … WHERE reserved = <read>`; if it touches no row, 409. With that:
  exactly 10 confirmed; in one sample run, also 169 conflicts detected and
  retried. The caller (orders) retries the 409 up to three times.
- **Proposal.** Make it safe by default, not optional:
  1. `Store.update(pk, values, expected=None)`: conditional, `Conflict` (409)
     if `expected` no longer holds. `ResourceHandler.act()` passes as
     `expected` the fields the implementation returns, with the value they
     had when read. `MemoryStore` does it under its lock, `SQLAlchemyStore` and
     `DjangoStore` with `WHERE`.
  2. Optional: `Store.transaction(pk)` for stores that can lock
     (`SELECT … FOR UPDATE`, `select_for_update()` in Django).
  3. The generated client retries a 409 from an action only if it is
     idempotent; otherwise it hands it over as `RemoteConflict`.
  It is the same piece the planned `ETag` support will need; better to build
  it once.

### High

#### H-10 · With the async client, actions and `update` use the sync transport
`ResourceClient.act()` and `update()` call `backend.request()` and
`backend.patch()`, which in `AsyncHttpBackend` are the ones inherited from
`HttpBackend`: synchronous, on `requests`.

- In production: an action called from FastAPI **blocks the event loop**
  while the request lasts, and doesn't go through the `httpcore` transport.
- In a fake (`fake(...).async_client()`), the action **escapes to the real
  network**: it tried to connect to `127.0.0.1:80` instead of the in-memory
  server (`test_h10_...`).
- There is no `aact`, `aupdate`, `adelete`. The shop has to keep a second,
  sync client and call it with `asyncio.to_thread`.
- **Proposal.** `aact()`, `aupdate()`, `adelete()` on `ResourceClient` and
  `arequest()` on the async backend; and that the async backend **rejects**
  sync calls (a `TypeError` that says which one to use) instead of
  inheriting them.

#### H-21 · Under `internal`, the HMAC signature does not count as identity
`HttpBackend._check_identity_requirement()` accepts an `auth_method` or a
client certificate, but not a `signing_key`. A signature with key id, nonce
and signed body identifies the caller **better** than a bearer token (it
can't be reused or transplanted to another request), and the framework's
doors (`serving.signed()`) accept it as authentication. The result is
asymmetric: a signed service can't call under `internal` without adding a
filler token, which is exactly the weak credential the profile wants to
avoid.

- **Checked**: the shop does not start with `SHOP_PROFILE=internal`
  (`test_h21_...`). With one line added to that function
  (`if self.signer is not None: return`), applied temporarily to a local
  copy, the whole mesh works under `internal` over HTTP and over gRPC,
  calling each other by private IP. The framework was restored byte for
  byte afterwards.
- **Proposal**: that line, its test, and have `remote doctor` reflect it.

#### H-03 / H-12 · The generated client and the pipeline assume REST
What had to be touched to plug in gRPC (`grpc_bridge/client.py`):

- `ResourceClient.act()` builds a URL with `backend._build_url()` and calls
  `backend.request('POST', url, json=…)`. A gRPC backend has to fake URLs
  (`'Stock|SKU|reserve/'`) to receive the action.
- The backend interface `RemoteQuerySet` uses is `BaseBackend`'s (designed
  for `RemoteModel`): `list(model, filters, …)` with the filters already as a
  query-string dict. It works, but it is implicit: there is no `Protocol`
  saying what a contract backend has to implement.
- `pipeline.py` (retries, circuit breaker, deadline, signature, trace) talks
  about HTTP methods, URLs, redirects and status codes. The gRPC backend had
  to reimplement retries, circuit breaker and deadline in miniature (~60
  lines). The gRPC plan says "the policy is still the pipeline": today it
  can't be.
- **Proposal**, before the gRPC work:
  1. An explicit `ContractBackend`: `list(resource, query)`, `get`,
     `create`, `update(partial=)`, `delete`, `act(resource, pk, action,
     params)`, and their `a*` twins. It should receive the neutral `Query`
     (it already exists in `binding/rest.py`), not a query-string dict.
  2. The pipeline on a neutral description of the operation (`idempotent`,
     the target key for the circuit breaker, bytes and path to sign) and a
     neutral result (`ok` / `retryable failure` / `final error`). HTTP and
     gRPC translate it at their edges.

#### H-06 · There is no place for business logic on create
Creating an order means querying the catalog, reserving in the inventory and
saving, compensating if the last step fails. The framework validates the
create against the contract and sends it straight to the `Store`: there is
no step in between. The demo puts the orchestration in `OrderStore.create()`
(`services/orders_flask/app.py`), mixing persistence with business logic in a
piece that was supposed to be swappable (the fake would use a `MemoryStore`
without that logic).

- **Proposal**: what already exists for actions, for the CRUD operations:
  `hooks={'Order': {'create': fn(values) -> values}}` in
  `serve()`/`asgi_app`/`wsgi_app`/`contract_router`/`fake()`, which runs
  after validation and before the store. And **service actions** (no `pk`,
  `POST /v1/orders/buy/`), which the framework's roadmap had left open: many
  business operations don't hang off a record.

#### H-11 · `Idempotency-Key` is sent but nobody honours it
Already on the framework's roadmap. What the demo adds: `reserve` can't be
idempotent without it, so a timeout on `orders → inventory` leaves you unsure
whether the reservation happened, and a manual retry would reserve twice.
`cancel` is idempotent only because its logic is (it looks at the status),
not because of the key.

### Medium

#### H-01 · Configuring the framework outside Django has no API
Without Django, settings come from a global object
(`config.AGNOSTIC_SETTINGS`) with no public way to write to it. Also,
`RemoteSettings(**kwargs)` **silently ignores** a misspelled key
(`REMOTE_MODEL_SIGNNG_KEY` leaves signing disabled without a warning,
`test_h01_...`), unlike `REMOTE_SERVICES`, which does reject them.
- **Workaround**: `common/settings.py::configure_settings()`.
- **Proposal**: `remote_framework.configure(**settings)` that rejects
  unknown names, and reading `REMOTE_SERVICES` from the environment
  (`REMOTE_SERVICES__CATALOG__URL=…`). The planned Flask extension and the
  FastAPI adapter should use it.

#### H-02 · The transport is not configurable per service
`client(Contract)` always builds an `HttpBackend`, even if the
`REMOTE_SERVICES` section has a `backend` key (valid, and ignored:
`test_h02_...`). FastAPI's `remote_client()` always builds an
`AsyncHttpBackend`. There is no `transport` key, even though the planned gRPC
work's acceptance criteria say "change `'transport': 'http'` to `'grpc'`".
- **Workaround**: `common/connection.py::connect()`.
- **Proposal**: `'transport'` in `SERVICE_KEYS`, a transport registry, and
  have `client()` and `remote_client()` read it.

#### H-04 · The `RemoteModel` is written by hand and with another notion of key
`RemoteModel(contract=...)` is still pending, so
`services/catalog_django/products/models.py` repeats the inventory's
contract field by field, plus `remote_endpoint = 'v1/stocks/'` (the version
again), and nothing warns if they drift apart. Also, declaring the remote
key with `primary_key=True` (the natural thing, and what the contract says
with `Field(pk=True)`) breaks Django (`models.E026`, because `remote_id` is
already the key); you have to know to use `pk_field = 'sku'`. And a
`RemoteModel` can't use another transport: the backend interface expects
`model.resource`.
- **Proposal**: finish `RemoteModel(contract=...)`, deriving fields,
  `pk_field` and endpoint; meanwhile, a Django check that says "use
  `pk_field`" instead of E026.

#### H-05 · The contract has no nested structures
Without `Message` or `list[Message]`, an order is for a single product (no
order lines). The roadmap mentions them ("which types a `Message` admits")
but they were not implemented.
- **Proposal**: `Message` (a structure without identity), as a field type and
  an action parameter type, with its JSON, OpenAPI and protobuf shape (a
  nested `message`; see the gRPC section).

#### H-07 · FastAPI doesn't ship the dependency that verifies the framework's signature
`contract_router` delegates authentication to `dependencies=`, but only the
ASGI/WSGI doors have `serving.signed()`. Every FastAPI service has to write
its own, reading the body.
- **Workaround**: `common/fastapi_signing.py` (20 lines).
- **Proposal**: `remote_framework.fastapi.signed(keys=None)`, leaving the
  caller in `request.state`.

#### H-08 · The contract can't say "greater than zero"
`quantity` is validated by hand twice (in `OrderStore.create` and in the
`reserve` action). Without value constraints, OpenAPI doesn't document it
either.
- **Proposal**: `Field(ge=, gt=, le=, lt=, pattern=)`, checked by the handler
  and by the client before sending, exported as
  `minimum`/`maximum`/`pattern`.

#### H-16 · `searchable=True` can't be used from the generated client
The server accepts `?search=`, but the generated client rejects
`filter(search=…)` as an undeclared filter and has no `.search()`
(`test_h16_...`). The shop uses `name__icontains` instead.
- **Proposal**: `ContractQuerySet.search(*terms)`, rejected if the resource
  has no searchable fields.

#### H-18 · Propagating errors from one service to another is repeated code
Orders translates `RemoteNotFound`/`RemoteValidationError`/`RemoteUnavailable`
from catalog and inventory into `InvalidInput` or its own 503; the shop
translates them again into `HTTPException`. It is the same map written
twice, and it will be in every service.
- **Proposal**: (a) in the handler, a `RemoteValidationError` or a
  `RemoteUnavailable`/`CircuitOpen` escaping a hook or an action is answered
  as 400 (with the per-field errors) or 503 with no user code;
  (b) `remote_framework.fastapi.install_exception_handlers(app)`.

#### H-19 · There is no health check
The doors don't expose a `/_health` and the client has no `ping()`. The shop
uses `objects.limit(1).acount()` against each service.

#### H-20 · A reference to another service can't be declared
`Order.product` is the key of `Catalog.Product`, but `ref=` only accepts
resources of the same service (and not even `'catalog.Product'` passes the
name validation, `test_h20_...`). It stays an undocumented `int`.
- **Proposal**: `Field(ref='catalog.Product')` as an external reference: not
  validated on the server (another service), but documented
  (`x-remote-ref` in OpenAPI), and it enables a cross-service `prefetch`.

#### H-24 · A read-only field with an initial value is stated in three places
`Stock.reserved` starts at 0. The contract doesn't allow it ("read-only,
so … a default would never apply"), so the value is repeated in the table's
`server_default`, in the fake's `generate=` (`MemoryStore` requires it) and
in the head of whoever reads the contract.
- **Proposal**: `Field(read_only=True, initial=0)`: the server sets it on
  every create, and stores and fakes read it from the contract.

### Low

- **H-17 · `__in` with a value that contains a comma.** It is rejected loudly
  (good, `test_h17_...`), but there is no way to ask for it. Repeated
  parameters (`sku__in=a&sku__in=b`) would solve it; in gRPC it is already a
  `repeated`.
- **H-22 · Django versions.** The whole suite passes with Django 6.1.4, but
  `pyproject.toml`, the README and the badge say 4.2 to 5.2. Add 6.x to the
  CI matrix and the classifiers. (While at it: Starlette warns that
  `TestClient` on `httpx` is deprecated in favour of `httpx2`.)
- **H-23 · Outdated documentation.** The README still says, in "Serving a
  contract", "Early days: the client is still a `RemoteModel` you declare by
  hand", and the `contract.py` docstring says "Nothing is derived from a
  contract yet: no server, no client, no schema, no fakes". Neither is true
  any more.

---

## 3. gRPC: what the prototype shows for the gRPC work

`grpc_bridge/` (586 lines) is a prototype of the planned gRPC tasks: the
contract becomes protobuf messages **in memory**, without `protoc` or
generated code, a gRPC door serves on the same `Store`s and actions, and a
`GrpcBackend` plugs into the generated client. It is a design test, not the
final code.

**What went well, and confirms the plan:**

- **It works without `protoc`.** `descriptor_pb2` + `DescriptorPool` +
  `message_factory.GetMessageClass` are enough (protobuf 7.36, grpcio 1.86);
  the server uses `method_handlers_generic_handler` and the client
  `channel.unary_unary` with the bytes. `to_proto()` writes the `.proto` for
  other languages, stable byte for byte.
- **Full reuse on the server side.** The door has no rules of its own: the
  list is validated with the REST binding's `parse_list` (the message's
  filters are turned into text), and creates, changes and actions go through
  the `ResourceHandler`. That is why it answers the same as HTTP in the 13
  queries of `tests/test_grpc_conformance.py` (including empty `in`,
  `exclude__in`, slices, reverse order, defaults and per-field errors). A
  mutation of the bridge (ignoring `__in`) makes two of them fail.
- **The framework's signature works as is.** `serving.signed()` verifies gRPC
  requests without changes: method `POST`, path `/catalog.v1.Catalog/
  GetProduct`, body = the message's bytes. The signature covers the gRPC
  method and the message, as the gRPC plan requires.
- **The client doesn't change.** `inventory.Stock.objects.filter(…)`,
  `.reserve()`, the pages, the errors (`RemoteValidationError` with
  `error_dict`, `RemoteNotFound`…) are the same with both backends. In the
  mesh, setting `SHOP_TRANSPORT=grpc` changes no result of the 15 end-to-end
  tests; `lsof` confirms that the traffic between services then goes only to
  ports 900x.
- **It is faster.** On loopback, a `get` goes from 3.05 to 1.72 ms (p50) and
  a full purchase through the four services from 15.2 to 11.8 ms.

**Decisions the prototype forced (H-13), for the framework's gRPC design:**

| Topic | The prototype's decision | Why |
|:--|:--|:--|
| `Decimal`, `date`, `datetime`, `UUID` | `string`, in the REST binding's JSON form | The server reuses the handler's validation without a second conversion. `Timestamp` would be more idiomatic for other languages; it is a real design decision |
| Nulls | proto3 `optional` (presence) on `Optional` fields | Tells `null` apart from `0`/`""` |
| Creates and PATCH | A `<Resource>Write` message with everything `optional` + a `repeated string fields` mask | proto3 can't tell an empty list from one not sent, nor a null from an absent field |
| Filters | One field per parameter of `filter_parameters()` (`price__lt`, `exclude__sku__in`…); `in` as `repeated` | The framework's rule: what isn't declared doesn't exist in the message |
| Pagination | `limit`/`offset` and `count` in the response; the client asks for pages up to the total | The same as `HttpBackend.list` does |
| Errors | gRPC code + per-field errors in the `x-errors` metadata (JSON) | It works; the standard would be `google.rpc.BadRequest` in `grpc-status-details-bin` |
| Numbering | Declaration order, or a lock (`lock_for()` generates it) | The plan's decision: in production, only the lock |

**What the prototype doesn't have (H-14, H-15), and the gRPC work must have
or refuse to start without:**

- **TLS/mTLS/SPIFFE**: the channel is plaintext. That is why the
  `GrpcBackend` **refuses to start** under a profile that requires encryption
  (`public`), which is tested.
- **It does have** (added after finding it): the target validated with the
  framework's `URLValidator`, the channel opened against the **approved IP**
  with the name as authority (`grpc.default_authority`), and the
  **environment proxy disabled** under `internal`. The test uncovered that
  last one: `grpcio` reads `HTTPS_PROXY` on its own, and under `internal` it
  sent the traffic between services to the environment's proxy (circuit
  breaker open, everything 503). It is exactly the control the framework's
  plan already called for over HTTP, and gRPC needs it just the same.
- **Real async**: the gRPC backend's `a*` versions use threads; the final one
  should use `grpc.aio`.
- **Policy**: retries, circuit breaker and deadline reimplemented (H-12).

---

## 4. Multi-framework: how each one turned out

| Service | Framework | How it serves the contract | What else it needed |
|:--|:--|:--|:--|
| catalog | Django + DRF | `serve()` on two models; signature with `RemoteSignatureMiddleware` | nothing: it is the most mature path |
| inventory | FastAPI + SQLAlchemy | `contract_router` on `SQLAlchemyStore` | the signature dependency (H-07) and the conditional store (H-09) |
| orders | Flask + SQLAlchemy | `wsgi_app` under `DispatcherMiddleware('/api')` | `configure_settings()` (H-01); no Flask adapter needed |
| shop | FastAPI (async) | consumes only | a second, sync client for the actions (H-10) |

And in each one, the prototype's gRPC door on the same stores
(`DjangoStore` in the catalog, started in a thread next to Django).

Calls between frameworks checked: Flask → Django, Flask → FastAPI,
Django → FastAPI (with the generated client **and** with a `RemoteModel`),
and FastAPI → all three. All of them over HTTP and over gRPC.

Conclusion for the plan: **the bet on "two doors and fine ergonomics" is
confirmed.** Flask needed no adapter: `wsgi_app` + `DispatcherMiddleware`
is enough. What the planned Flask support should bring is mostly
configuration (H-01) and the signature as a `before_request`, not routes.

---

## 5. What worked best

- **One contract, four identical servers.** Not a single behavioural
  difference showed up between DRF, FastAPI, WSGI and gRPC: same validation,
  same per-field errors, same pages. It is the result of the single
  `ResourceHandler` and of the conformance suite, and it is the biggest
  advantage over doing it by hand.
- **Errors that travel.** "only 2 available of DRIL-03" is born in an
  inventory action (FastAPI), crosses orders (Flask) and reaches the shop in
  the `quantity` field, over both transports.
- **Secure by default.** No door started without deciding on authentication;
  a caller with a valid key but for another pair gets 401
  (`test_each_service_rejects_…`); an undeclared filter never reaches the
  network.
- **Resilience without code.** With the inventory down, the shop answers 503
  in milliseconds (circuit breaker) and recovers on its own when it comes
  back (`test_if_the_inventory_goes_down_…`).
- **Correct pagination.** The storefront (64 products, pages of 20 and 50)
  comes out whole without the shop's code knowing there are pages.
- **`fake(Contract)`.** The conformance tests use the fake as the reference;
  it was also what uncovered H-10.

---

## 6. Suggested order

1. **H-09** (atomic actions): before anything else that uses actions. It
   needs a design decision; the `expected=` design also serves the planned
   `ETag` support.
2. **H-21** (one line) and **H-10** (`aact`/`aupdate`/`adelete`): bugs with a
   small fix and a clear test.
3. **H-03/H-12** (neutral contract backend and pipeline): it is what unblocks
   the gRPC work without duplicating the policy. This demo's prototype serves
   as a test bench.
4. **H-01, H-02, H-07**: the glue in `common/`, into the framework.
5. **H-06** (hooks and service actions) and **H-05** (`Message`): what most
   widens what the contract can say about a real service.
6. The rest, in any order.
