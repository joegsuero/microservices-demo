# Production findings: remote-framework in a real system

> This is a dated record. The commit hashes and branch names in it come from the
> framework's history before it was published, so they don't exist in the public
> repository; the demo now pins a commit of its public `master`.

Second pass over the framework, this time with a project built for
production in `production/` (the "marketplace"), not with the test shop
(whose findings are in [FINDINGS.md](FINDINGS.md)).
Date: 2026-12-16.

- **Framework tested:** `remote-framework` master `073aed8` (PRs #4 to #9
  merged). The open PRs #11 (CI per framework), #12 (the five mypy
  defects) and #13 (conformance suite) change none of the findings here;
  where they fit is in section 4.
- **Environment:** Python 3.13 in the image, Postgres 16, Redis 7, Jaeger,
  Mailpit, all in Docker Compose. Python 3.9 was not tested.
- **Result:** 25 system tests against the running stack, 25 pass
  (74 s). The demo's original suite is unchanged (72 pass, 2 skipped).

Each finding has a `P-NN` number that also appears in the code comments
where it shows. Section 3 follows the order of section 5: first comes what
costs money or data today.

> **Status (2026-12-17).** All 26 findings are fixed in
> `remote-framework` master `45d051b` (PRs #14 to #21, plus #11 to #13 and #22).
> `production/requirements.txt` pins that commit, and
> `test_slow_payments_runs_out_the_deadline_without_leaving_money_charged` now
> checks the fixed behaviour of P-10: a 201 and no charge without an order.

> **Status (2026-12-21).** The stack now runs in CI on every push
> (`.github/workflows/production.yml`), and its 25 system tests pass there.
> Bringing it up against the published framework took three fixes in the
> demo itself: `SQLAlchemyStore` only accepts a real `Engine`, so
> `common/db.py` now builds one and drops the inherited pool after a fork;
> the slim image has no git, so it installs the framework from a source
> archive; and the order hook's undo now runs under the framework's
> `compensating()`. Without that last one, when payments was down its
> retries spent the request's deadline, and the release that undoes the
> reservation was refused before it was sent: one unit stayed reserved.

> **Status (2026-12-25).** `relay.py`, named below, is gone. The framework's
> `remote relay` publishes the outbox, and `orders/reconcile.py`, a process of its
> own, reconciles the orphan charges.

---

## 1. What was built

Seven services, five different framework adapters, all behind a gateway
that is the only thing exposed.

| Service | Framework adapter | Data | What it does |
|:--|:--|:--|:--|
| `gateway` | FastAPI async, `remote_client`, `RemoteContextMiddleware` | none | end-user JWT, public API `/v1/...`, joins catalog and stock with `gather` |
| `accounts` | Django, `serve()` + `RemoteSignatureMiddleware` | Postgres | customers, password hash outside the contract, `authenticate` action |
| `catalog` | FastAPI, `contract_router` + `signed()` | Postgres | products |
| `inventory` | gRPC (`grpc_server`) and ASGI (`asgi_app`) at once | Postgres | stock; `reserve`, `release`, `confirm` with conditional writes |
| `payments` | Flask, `contract_blueprint` + `RemoteFramework` | Postgres | charges; faults and latency injectable from Redis |
| `orders` | Flask, create hook with compensation | Postgres | the saga: reserve → charge → confirm, and cancel with a refund |
| `notifications` | the core `RemoteModel`, `capture`/`restore` | Redis | worker that sends emails from a queue with retries and a dead-letter queue |
| `relay` | (an `orders` process) | Postgres | publishes the *outbox* to Redis and reconciles orphan charges |

The production choices made on purpose: the `internal` profile, one signing
key per caller→target pair, `callers=` on every resource, nonces and
idempotency in a shared Redis, deadlines (`DEADLINE`) along the whole chain,
retries and circuit breakers per target, secrets in files (`{file=...}`)
mounted as *compose secrets*, contracts with a versioned `lock`,
OpenTelemetry traces, JSON logs, `/health/live` and `/health/ready`, an
unprivileged user in the image, an image that builds offline.

How to run it: `production/README.md`.

## 2. What the framework does well

Checked with tests that would fail if it stopped doing it.

- **Five adapters, one contract.** The saga crosses Django, FastAPI, Flask,
  ASGI and gRPC and worked the first time. The client doesn't know what is
  behind it: moving inventory from HTTP to gRPC is changing the URL.
- **Real idempotency under races.** 8 creates at once with the same key
  give one order and one charge; 6 cancellations at once, one refund. The
  same key with another body gives 422 (`KeyReused`).
  (`test_concurrency.py`)
- **No overselling.** 20 orders at once (and manual bursts of up to 60) on
  the same stock row: it never reserves more than there is. The actions'
  conditional write holds up with `SQLAlchemyStore` as it is.
- **Security between services.** Replaying a signed request gives 401;
  another pair's key, 401; `callers=` stops notifications from creating
  orders even with a valid key. (`test_security.py`)
- **Fails closed.** With Redis down, every write gives 503
  (`SharedStoreUnavailable`), never a double execution. (`test_resilience.py`)
- **Secret rotation on the fly.** Rewriting a signing file while the stack
  serves: 320 requests in 20 s, zero errors (both sides read the same file
  and read it again every 5 s).
- **Context that survives a queue.** `capture()` in orders and `restore()`
  in the worker keep the correlation id in the email's logs.
- **`remote contract lock --check`** protects the five contracts in CI.
- **Validation messages** per field and per line (`element 1: quantity`)
  reach the user intact.

## 3. What fails or is missing

### P-10 · A retry after a *timeout* collides with its own key and leaves an orphan charge (critical)

**What happens.** The gateway calls orders with a 3 s timeout and 2 retries.
Payments is slow; orders takes more than 3 s. The client gives up and
retries with the **same** `Idempotency-Key`. Orders is still serving the
first one, so the handler answers `KeyInUse` (409, `handler.py:739`). The
client neither treats it as retryable nor waits, and the 409 reaches the
user. Meanwhile the first request finishes: the charge is left
**authorized** and the order doesn't exist for the user. Seen in the stack:
a 2100 DOP charge with no order.

**How to reproduce it.** `test_resilience.py::test_slow_payments_runs_out_the_deadline_without_leaving_money_charged`,
which slows payments down through its fault hook: with the stack started with
`MARKETPLACE_CHAOS=1`, it sets the Redis key `marketplace:chaos:payments` to
`{"latency_ms": 4000}`. Without the reconciliation in `relay.py` the charge
stays like that.

**What we propose.**
1. That the handler, on `running`, wait a short time (or until the
   request's deadline) for the first one to finish and return its
   response, as Stripe and others do.
2. Or that the 409 carry `Retry-After` and the client treat it as retryable
   **only** when the request carried a key.
3. Meanwhile, document that the caller's `timeout` must be larger than the
   chain's worst case; `remote doctor` could warn about it by comparing
   deadlines across services.

Fix in the app: gateway→orders with 9 s and one retry
(`config/gateway.toml`) and reconciliation of authorized charges with no order.

### P-12 · Retrying a compensated create accepts it with no stock (critical, by design)

**What happens.** The create hook reserves with the key `{order}-reserve-{sku}`,
the charge fails and it compensates by releasing. If the caller repeats the
create with the same order key, the repeated reservation returns the saved
response of the first one (already released) and the order comes out
**confirmed with no stock**.

**Why it belongs to the framework.** Compensation doesn't invalidate the
idempotent response of the step it undoes, and nothing in the guide warns
that the steps' keys have to change on every attempt.

**Reproduced with** `test_resilience.py::test_repeating_a_compensated_create_reserves_again`
(it fails with the per-order key).

**What we propose.** That compensating a step with a key mark that key as
"undone" (and that repeating it run again), or that the hook receive a
ready-made attempt key (`ctx.attempt_key`). At the very least, a section in
the guide.

Fix in the app: one key per attempt (`{ref}-{uuid}`).

### P-13 · Compensation lives in memory; a crash halfway leaves leaks

**What happens.** A hook's compensation runs in the same process. If the
process dies between charging and confirming, or if the compensation fails
(Redis down: releasing also needs idempotency), the reservation or the
charge are left hanging and nothing recovers them. Inventory doesn't record
which order reserved what, so a lost reservation can't be reconciled.

**What we propose.** A durable saga log (pending steps and compensations in
the store or in Redis) that a process resumes; or at least a hook for the
app to persist the steps. Today the app makes up for it with
`reconcile_charges()` in the relay, which only covers charges.

### P-14 · The end user is lost at the first hop

**What happens.** The gateway authenticates the user (JWT) and calls signing
with its key. In orders, `user_id` is `'gateway'` (the key's id,
`serving.py:322`), not the user. To pass the user you have to turn on
`REMOTE_MODEL_TRUST_IDENTITY_HEADERS`, which is **global** (any caller
with a key could claim to be any user), and `X-User-Id` is **not part of the
signature** (`signing.canonical_request` covers method, path, time, nonce and
body). (`test_security.py`)

**What we propose.** Trust in identity headers **per caller**
(`TRUST_IDENTITY_HEADERS = ['gateway']`) and the identity headers inside
what is signed; separate `caller` (who signs) from `user_id` (on whose behalf).

### P-01 · No adapter creates a server *span*

**What happens.** `OpenTelemetryInstrumentation` creates client *spans* and
extracts the incoming context, but no adapter (Django, Flask, ASGI, gRPC)
opens a server *span*. In Jaeger, accounts, inventory and payments don't
show up; only gateway and catalog do, because FastAPI has its own.

**What we propose.** A `SERVER` *span* per request in the adapters' shared
`ambient()` (`serving.py`), with resource, operation and outcome. It is the
same place for all of them.

### P-08 · A stopped service gives 500 instead of 503

**What happens.** With `docker compose stop payments`, the name stops resolving.
The URL validator of the `internal` profile resolves before sending
(`security.py:209`) and raises `SecurityError` ("A destination that cannot be
resolved cannot be validated"), which is **not retryable** and doesn't count
for the circuit breaker. Orders logs "Unhandled error serving POST" and
answers 500; the gateway shows it as 503 because its FastAPI adapter
translates any dependency failure. A stopped service is the most common
failure in a deployment, and here it looks like a programming error.

**What we propose.** Tell "doesn't resolve" (a transport failure:
retryable, counts for the circuit breaker, 503 upstream) apart from
"resolves to a forbidden address" (security).

### P-15 · A hot row exhausts the optimistic retries (409)

**What happens.** With 20 orders at once on the same stock row, some
exhaust the conditional write's 4 attempts and get a 409. It never
oversells, but the user sees an error that isn't theirs.

**What we propose.** An action option with locking (`SELECT ... FOR
UPDATE` in `SQLAlchemyStore`) or a number of retries with backoff,
configurable per action.

### P-18 · Errors leak internal names all the way to the public API

A failure's detail chains the messages of every hop
(`backends/http.py:592`): «Error in CREATE Order: 409 - … Error in
ReserveStock …». If the app doesn't rewrite it, the end user sees the
topology. **Proposal:** a message of its own per service, and the chain only
in the log, with the correlation id.

### P-07 · `remote doctor` gives false criticals on a correct configuration

With `--config <service>.toml --env`, on all seven services:
- `base-url.missing` and `identity.missing` (CRITICAL) even though every
  target is in `REMOTE_SERVICES` with its URL and its key;
- `base-url.scheme` (CRITICAL) for `grpc://`, which is a valid URL;
- `resilience.retries-clipped` for services that call nobody, because it
  looks at the global defaults.

Without `--config`, the doctor doesn't see the file the app loads with
`configure()` and comments on the defaults without saying so. Since
`doctor` exits with 1 on a critical, today it can't be used as a deployment
gate.

### P-02 and P-03 · Passwords: there are no write-only fields, and idempotency would store the body

- **P-02.** There is no `Field(write_only=True)`. Creating a customer with
  a password takes two non-atomic calls (create and `set_password`).
- **P-03.** The idempotency fingerprint is an **unsalted** SHA-256 of the
  body (`handler.py:733`) and the full response is stored in Redis in
  clear. An idempotent `authenticate` action would leave in Redis a hash of
  the password open to a dictionary attack. The app made it non-idempotent.

**Proposal:** write-only fields (also left out of the fingerprint and of the
stored response) and a fingerprint with an HMAC keyed by a service secret.

### P-04, P-05 · Configuration

- **P-04.** `configure()` can't be used in Django (its settings rule); you
  have to read the TOML with `FileSource` and dump it into `settings.py`. A
  `remote_framework.django.load_settings(path, globals())` would solve it.
- **P-05.** `REMOTE_MODEL_REMOTE_SERVICES` from the environment replaces the
  whole dictionary; you can't change just one target's URL. The app solves
  it with its own `Source` (`common/config.py`).

### P-06, P-09, P-11 · Gaps in hooks and context

- **P-06.** The create hook knows neither the id the store will assign nor
  the incoming `Idempotency-Key`; the app makes up a `reference`.
- **P-09.** For an *outbox* (the event in the same transaction as the row)
  you have to subclass `SQLAlchemyStore`: the hook runs outside its transaction.
- **P-11.** `capture()` always carries the request's deadline; a deferred
  job inherits it already expired and it has to be removed by hand.

### Minor

- **P-16.** `install_error_handlers()` turns the service's 422 into a 400 and
  nests `{"detail": {"detail": [...]}}`.
- **P-17.** `from remote_framework import client` gives the module, not the
  function; you have to write `from remote_framework.client import client`.
- **P-19.** A 503 that the target gives because of **its** Redis counts for
  the caller's circuit breaker the same as an outage: after Redis is back,
  10 s more of 503.
- **P-20.** A single key per caller: rotation without errors works because
  both sides read the same file; across separate machines there is a window
  of up to 5 s of 401s. It needs to accept two keys at once.
- **P-21.** The Redis key prefix can't be configured; two environments on
  the same Redis collide.
- **P-22.** `Field(min_length=)` doesn't work for lists; an order with no
  lines is rejected in the hook, not in the contract.
- **P-23.** Actions only see the contract's fields and there are no service
  actions (without a resource).
- **P-24.** `DependencyFailed` (503) isn't in the guide.
- **P-25.** `contract lock` doesn't detect an action going from idempotent
  to non-idempotent.

## 4. The open PRs

- **#13 (conformance suite)** is the natural place for P-01, P-08 and P-14:
  they are behaviours all five adapters should share (server span, 503 when
  a target doesn't resolve, where `user_id` comes from).
- **#12 (mypy defects)** touches nothing here.
- **#11 (CI per framework)** doesn't either; the `production/` stack doesn't
  run in CI (it needs Docker, and GitHub Actions doesn't run on the account).

## 5. Next steps, by priority

1. **P-10**: a request whose key is in flight should wait or be retried,
   instead of giving 409. It is the one that loses money.
2. **P-12 and P-13**: per-attempt step keys made by the framework and a
   durable compensation log.
3. **P-14**: identity trust per caller and signed identity headers.
4. **P-01**: server span in `serving.ambient()`, tested in #13.
5. **P-08**: "doesn't resolve" as a transport failure.
6. **P-07**: the doctor reading `REMOTE_SERVICES` and accepting `grpc://`.
7. **P-02 / P-03**: write-only fields and an HMAC fingerprint.
8. **P-15**: actions with locking or configurable retries.
9. **P-18**: public errors without the internal chain.
10. The rest (P-04, P-05, P-06, P-09, P-11, P-16 to P-25), in any order.

What wasn't tested and would be worth it: Python 3.9, sustained load (only
bursts of up to 60 orders), several processes of each service behind a load
balancer, and Redis in cluster mode.
