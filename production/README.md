# marketplace: a production system on remote-framework

Seven Python services that talk to each other through
[remote-framework](https://github.com/joegsuero/remote-framework), set up
the way they would be in production: the `internal` profile, one signing key
per pair of services, a Postgres database per service, a shared Redis for
nonces and idempotency, deadlines and circuit breakers, secrets in files,
traces and JSON logs. It exists to find what the framework is missing; what
it found is in [`docs/findings/PRODUCTION_FINDINGS.md`](../docs/findings/PRODUCTION_FINDINGS.md).

```
 user ──JWT──▶ gateway (FastAPI async) :8080
                  │  accounts · catalog · inventory · orders
                  ▼
   accounts (Django)   catalog (FastAPI)   inventory (gRPC + ASGI)
                               ▲                ▲
                  orders (Flask) ── saga ───────┤── payments (Flask)
                     │  outbox
                     ▼
               remote relay ──▶ Redis ──▶ notifications ──▶ email (Mailpit)
```

| Directory | What's in it |
|:--|:--|
| `marketplace/contracts/` | the five contracts and their `*.lock.json` |
| `marketplace/<service>/` | each service; `common/` holds configuration, logs, traces, database and injectable faults |
| `config/<service>.toml` | each service's framework settings |
| `scripts/` | `make_secrets.py` (generates and rotates secrets), `compose.py` (generates `docker-compose.yml`), `wheels.sh` (offline image) |
| `tests/system/` | 37 tests against the running stack: flow, concurrency, the outbox, resilience, security, limits and cache |

## What the framework provides

Things that used to be written by hand here and now come from
`remote-framework`:

| What | Where | Before |
|:--|:--|:--|
| The user's JWT | `gateway/security.py`: `bearer(secret=..., issuer=..., audience=...)`, with `aud` in the tokens it issues | our own check with PyJWT |
| The tables | `table_for(Contract.Resource, metadata)` in each `domain.py`, with the digits and the unique columns in `types=` and `unique=` | four `sa.Table` that repeated every field |
| Ready for traffic | `/api/_ready` (inventory: `/_ready`), which checks the table and Redis; the gateway only checks its own Redis | a `select 1` per service, and the gateway asking the other four |
| Refusals with a code | `OutOfStock`, `CardDeclined` and `OrderClosed` in the contracts, raised by the service that refuses and caught as the same class two services away; the gateway chooses which ones the public sees | a 400 whose reason was only in its text |
| The event with the order | `outbox.add(...)` in `orders/domain.py`: the event goes in the order's own transaction | a copy of the store's `create` and `update`, and later a table of our own |
| The events to the queue | `remote relay` as the `relay` container; ours is the function that puts one in Redis, in `orders/events.py` | a loop of our own that confirmed a batch whole or not at all: a failure partway sent again what had already gone |
| All the lines or none | `batch=50` in the actions of the `Stock` contract, and `bulk_reserve`, `bulk_release` and `bulk_confirm` in `orders/domain.py`: one request per order, in one transaction | a request per line, and a line refused halfway left the ones before it to undo |
| Undoing a create | `undo_later` and `@undo_step`: each step's undo is recorded in Redis before the step, and the reconciler (`orders/reconcile.py`) runs what a dead process left | a `try`/`except` in memory; a crash halfway left stock reserved for good |
| The password | `Field(write_only=True)`: it goes in the create, and never in an answer | a second call, which could fail and leave an account without a password |
| A share for each caller | `REMOTE_MODEL_RATE_LIMITS` in each `config/<service>.toml`, counted in Redis by all the workers together; the notifications worker waits when it is told to | nothing: one caller in a loop took a service from the others |
| A service that is too busy | `install_error_handlers`: a 503 that says when to come back | a handler of our own in the gateway |
| A catalog that is not asked twice | `cache=30` in the `Product` contract; orders asks with `fresh()`, because what it reads is what it charges | one request per page and user, always |
| JSON logs | `common/logs.py`: `ContextFilter` and `JsonFormatter`, with `extra={'data': ...}` | our own formatter |

## Running it

You need Docker with Compose.

```sh
cd production
python scripts/make_secrets.py            # creates secrets/ (not committed)
docker compose build                      # with network: installs from PyPI and the framework's pinned commit
MARKETPLACE_CHAOS=1 docker compose up -d  # MARKETPLACE_CHAOS=1 lets the tests inject faults
```

Without network access in the containers, build the wheels first:

```sh
scripts/wheels.sh /path/to/remote-framework
docker compose build --build-arg PIP_ARGS="--no-index --find-links /wheels"
```

With the stack up:

- API: <http://127.0.0.1:8080/docs>
- Traces: <http://127.0.0.1:16686> (Jaeger)
- Emails: <http://127.0.0.1:8025> (Mailpit)

## Testing it

```sh
pip install -r requirements.txt pytest pytest-timeout requests   # the security tests import the services
pytest tests/system -q
```

The resilience tests stop and start containers (payments, Redis, the
relay) and take a little over a minute in total. Without
`MARKETPLACE_CHAOS=1`, the ones that inject faults are skipped.

## The events of an order

Orders writes each event in its own database, in the transaction of the order, and the
`relay` container takes it to a list in Redis. From there it is the notifications
worker's.

- **An event can arrive twice, always with the same id.** A relay that dies after
  sending and before committing sends again. The worker keeps the ids it has handled for
  seven days and drops the repeated one.
- **It can arrive late, or after a later one.** One that could not be sent waits while the
  others go on. The worker reads the order as it is now: if it is already cancelled, the
  confirmation is not emailed.
- **None is given up on this side.** `docker compose logs relay` has a line for each
  attempt that failed, and this is how many are waiting:

```sh
docker compose exec postgres psql -U admin -d orders -c 'select count(*) from outbox_events'
```

### Upgrading a stack from before `remote relay`

The outbox table has other columns now. `migrate-orders` replaces it when the stack
starts, and moves the events that were still waiting, with their ids. It deletes the
ones already sent, which the old relay kept.

Stop what writes to it and what reads it first, because the old code does not work on
the new table: an order placed in between would be refused.

```sh
docker compose stop gateway orders relay
docker compose up -d --build
```

What used to be one container is two: `relay` sends the events, and `reconciler` runs the
undos and refunds left halfway.

## Changing who calls whom

`CALLS` in `scripts/make_secrets.py` is the only list. After changing it:

```sh
python scripts/make_secrets.py && python scripts/compose.py
```

and add the target to `REMOTE_SERVICES` in `config/<service>.toml`. To change
only where a target lives, set `REMOTE_SERVICES__<TARGET>__URL` in the
environment.

## Rotating a signing key

```sh
python scripts/make_secrets.py --rotate signing-orders-payments
```

Both services read the file again within a few seconds, with no restart.
Across separate machines there would be a window of 401s (P-20 in the
findings).
