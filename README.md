# microservices-demo

A shop made of four microservices written with three Python web frameworks,
which talk to each other over **HTTP or gRPC** through
[remote-framework](https://github.com/joegsuero/remote-framework)
(package `remote-framework`, imported as `remote_framework`). It has two jobs:
showing how a system is built with the framework and, above all, putting the
framework to the test. What it found, and what became of each finding, is in
**[FINDINGS.md](FINDINGS.md)**.

Separately, [`production/`](production/) is a seven-service system set up as it
would be for production (Postgres, Redis, a signing key per pair of services,
deadlines, traces, secrets in files) to see what the framework still lacks.
What it taught is in **[PRODUCTION_FINDINGS.md](PRODUCTION_FINDINGS.md)**.

![Architecture: a client calls the shop (FastAPI async, port 8000), which calls catalog (Django), orders (Flask) and inventory (FastAPI). Orders calls catalog for prices and inventory to reserve stock; catalog calls inventory for its low-stock report.](docs/diagrams/architecture.png)

Buying works like this: the shop asks **orders** to create an order with one or
more lines; orders reads the prices from the **catalog** in a single query,
reserves each line in the **inventory** (an action of the contract) and saves
the order with what was charged. If a line can't be reserved, the lines
already reserved are released. Cancelling releases every line.

## How it's built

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
  compensation, and the reservation carries an idempotency key. In Django,
  the inventory's stock is a `RemoteModel` declared from the contract
  (`class Stock(RemoteModel, contract=Inventory.Stock)`), which goes through
  the same transport as the generated client.
- **`common/`**: who is who (ports, keys, transport) and the seed data.
- **`manual/`**: the same calls written by hand with `requests`, for comparison.
- **`bench/`**: lines of code and latencies (`bench/RESULTS.md`).

## Running it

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

## Tests

```bash
pytest -q          # 74 tests, about 10 seconds
```

| File | What it checks |
|:--|:--|
| `tests/test_shop_e2e.py` | The whole mesh started **twice**: services calling each other over HTTP and over gRPC. Buying several lines, cancelling, compensation when a line can't be reserved, business errors per field and per line, the Django report with the contract's `RemoteModel`, concurrent purchases without overselling, mandatory signatures, the inventory going down and coming back, and that HTTP and gRPC return the same records |
| `tests/test_grpc_conformance.py` | The framework's gRPC door answers the same as its HTTP fake in 13 queries, creates, PATCHes and errors; what the contract drops comes out of neither; and it applies the security profile |
| `tests/test_race.py` | 30 reservations at once against 10 units: exactly 10 confirmed with the framework's store as is (H-09); a store that can't write conditionally doesn't start |
| `tests/test_manual.py` | The hand-written version and the framework version give the same result |
| `tests/test_fixed_findings.py` | Pins the fix of every finding that can be checked |

## Measuring

```bash
python bench/lines.py       # logical lines per piece
python bench/measure.py     # latencies: by hand, framework over HTTP, framework over gRPC
```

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
