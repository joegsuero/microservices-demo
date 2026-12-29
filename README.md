# microservices-demo

Python microservices that talk to each other over **HTTP or gRPC** through
[remote-framework](https://github.com/joegsuero/remote-framework)
(package `remote-framework`, imported as `remote_framework`). There are two
ways in, depending on what you want to see:

| | [The shop](#the-shop-a-quick-start) | [The marketplace](production/) |
|:--|:--|:--|
| What it is | 4 services in Django, Flask and FastAPI | 7 services set up as for production |
| What it shows | one contract shared by three frameworks, HTTP or gRPC per target | Postgres, Redis, signed calls per pair of services, deadlines, circuit breakers, an outbox, traces, JSON logs, secrets in files |
| How it runs | `python shop.py`, no Docker | `docker compose up` |
| Tests | 79, about 10 seconds | 37 system tests against the running stack, in CI on every push |

Both also serve as the framework's test bench: what they found while
putting remote-framework to the test is kept as [the story at the end](#how-the-framework-was-tested).

## The shop: a quick start

![Architecture: a client calls the shop (FastAPI async, port 8000), which calls catalog (Django), orders (Flask) and inventory (FastAPI). Orders calls catalog for prices and inventory to reserve stock; catalog calls inventory for its low-stock report.](docs/diagrams/architecture.png)

Buying works like this: the shop asks **orders** to create an order with one or
more lines; orders reads the prices from the **catalog** in a single query,
reserves every line in the **inventory** in one request (an action of the
contract, with `batch=`) and saves the order with what was charged. If a line
can't be reserved, none is. Cancelling releases them all, in one request too.

### How it's built

- **`contracts/`**: one `@service` per service, with its constraints
  (`Field(ge=0)`, `pattern=`), initial values, references and messages (an
  order's lines are `list[Line]`), and next to each one its protobuf *lock*.
  This is the only thing the services share: the HTTP and gRPC servers, the
  client, the fakes, the OpenAPI schema and the protobuf all come from it.
- **`services/`**: each service serves its contract with the framework piece
  that fits it (`serve()` in Django, `contract_router` in FastAPI, `wsgi_app`
  in Flask) **and also** over gRPC with `grpc_server`, on the same data.
  Calls between services use the generated client
  (`catalog.Product.objects.filter(...)`), signed with HMAC and a different
  key for each pair of services; the `url` of each target (`http://` or
  `grpc://`) picks the transport. Creating an order is a hook with
  compensation, and the reservation carries an idempotency key. If a line
  doesn't fit, nothing is reserved and the inventory's `OutOfStock`, an error
  the contract declares with its code and its values, reaches the buyer
  through orders. In Django, the inventory's stock is a `RemoteModel` declared
  from the contract (`class Stock(RemoteModel, contract=Inventory.Stock)`),
  which goes through the same transport as the generated client.
- **`common/`**: who is who (ports, keys, transport) and the seed data.
- **`manual/`** and **`bench/`**: the same calls written by hand, and what the
  framework saves in lines and costs in latency (`bench/RESULTS.md`).

### Running it

Python 3.10 or later.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"        # installs the framework from GitHub, see pyproject.toml

python shop.py                            # services call each other over HTTP
python shop.py --transport grpc           # ... over gRPC
python shop.py --transport inventory=grpc # mixed, per target
```

Then:

```bash
curl localhost:8000/health
curl "localhost:8000/storefront?search=hammer"
curl -X POST localhost:8000/buy -H 'content-type: application/json' \
     -d '{"customer": "ana", "lines": [{"product": 3, "quantity": 2}, {"product": 5}]}'
curl "localhost:8000/orders?customer=ana"
curl -X POST localhost:8000/orders/1/cancel -H 'content-type: application/json' -d '{}'
curl "localhost:8001/reports/low-stock/?threshold=5"     # Django calling the inventory
```

Data goes to `.data/` (SQLite) and is seeded the first time.
`SHOP_PROFILE` picks the framework's security profile (`dev` by default,
which allows loopback). Under `internal` the services have to call each other
by private IP (`SHOP_HOST_<SERVICE>`).

### Tests

```bash
pytest -q          # 79 tests, about 10 seconds
```

| File | What it checks |
|:--|:--|
| `tests/test_shop_e2e.py` | The whole mesh started **twice**: services calling each other over HTTP and over gRPC. Buying several lines, cancelling, nothing reserved when a line can't be, business errors with their code, validation errors per field and per line, a price the catalog cannot store, the Django report with the contract's `RemoteModel`, concurrent purchases without overselling, mandatory signatures, the inventory going down and coming back, and that HTTP and gRPC return the same records |
| `tests/test_grpc_conformance.py` | The framework's gRPC door answers the same as its HTTP fake in 13 queries, creates, PATCHes and errors; what the contract drops comes out of neither; and it applies the security profile |
| `tests/test_race.py` | 30 reservations at once against 10 units: exactly 10 confirmed with the framework's store as is (H-09); a store that can't write conditionally doesn't start |
| `tests/test_marketplace_order.py` | On fakes, an order of the marketplace: its lines reserved, released and confirmed in one request each, nothing left behind when a line or the charge is refused, and an event written with each change |
| `tests/test_manual.py` | The hand-written version and the framework version give the same result |
| `tests/test_fixed_findings.py` | Pins the fix of every finding that can be checked |

### Measuring

```bash
python bench/lines.py       # logical lines per piece
python bench/measure.py     # latencies: by hand, framework over HTTP, framework over gRPC
```

## The marketplace: a production system

[`production/`](production/) is a shop behind a public API: a gateway with
JWT for end users, and accounts, catalog, inventory, payments, orders and
notifications behind it, each on the framework adapter that suits it
(Django, FastAPI, Flask, gRPC, a worker). Orders runs a saga with
undos that outlive the process and an outbox; every call between services is signed for its
pair and carries a deadline; secrets come from files.

```bash
cd production
python scripts/make_secrets.py
docker compose up -d --build
pytest tests/system -q        # after: pip install -r requirements.txt pytest pytest-timeout requests
```

Its [README](production/README.md) explains the pieces, how to rotate a key
and how to inject faults.

## How the framework was tested

The repo started as a way to break remote-framework. What each system
found, how it was checked and what became of it in the framework is in two
dated reports:

- [docs/findings/FINDINGS.md](docs/findings/FINDINGS.md): the shop, against
  the framework's first versions (H-01 to H-24).
- [docs/findings/PRODUCTION_FINDINGS.md](docs/findings/PRODUCTION_FINDINGS.md):
  the marketplace, the first time it ran as a production system (P-01 to P-25).

`manual/` and `bench/` belong to that story: the same calls written by hand
with `requests`, and the lines of code and latencies of both versions.

## The diagram

The architecture image is drawn with
[sketchslides](https://github.com/joegsuero/sketchslides). Its source is in
`docs/diagrams/`: `architecture.spec.json` is the spec it was built from and
`architecture.sketchslides.json` is the editable project (open it in the
sketchslides editor). To rebuild the PNG from the spec:

```bash
node <sketchslides>/cli/sketchslides.mjs build docs/diagrams/architecture.spec.json -o /tmp/arch
cp /tmp/arch/architecture-01.png docs/diagrams/architecture.png
```
