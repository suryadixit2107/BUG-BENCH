# PAY-2187: Customers charged more than once when payment requests are retried

**Priority:** P1 · **Component:** payment-service · **Reporter:** Payments On-call

## Problem

Our Android app and mobile web checkout retry `POST /payments` when a request
times out or the network drops (very common on patchy 4G), and some users
double-submit when they tap "Pay ₹" twice. Every request carries an
`Idempotency-Key` header that is unique per checkout. Amounts are in paise
(₹1 = 100 paise) and almost all payments are in INR.

The reconciliation team has found customers with two or more gateway charges for
a single order, and refunds are taking 5–7 working days to reach them. Support
tickets show three patterns:

1. A request is retried while the first attempt is still being processed
   (or the user double-taps): the customer is charged twice.
2. A request fails with a gateway error (`502`), the client retries with the same
   key, and we end up with stray records for the same checkout.
3. A retry after a declined card hits the card network again.

We also found a client bug that reused one key for two *different* checkouts,
and the service silently returned the wrong payment.

## Expected behaviour

- One `Idempotency-Key` must result in **at most one charge**, no matter how many
  times or how concurrently the request is sent.
- Retrying a completed request must return the original outcome (same payment,
  same status code family: the original `201` is replayed as `200`, a decline
  is replayed as `402` with the same `payment_id`) without contacting the gateway again.
- A request that failed transiently (`502`, nothing was charged) must be safely
  retryable with the same key and must not leave orphaned records behind.
- Reusing a key with a **different request body** must be rejected with `422`
  and must never charge.
- While a request for a key is still in flight, concurrent duplicates must not
  charge again; responding `409 Conflict` to them is acceptable.
- `Idempotency-Key` is now **mandatory** (1–255 characters, not blank).
  Missing/invalid keys must be rejected with `400` before anything is charged.

## Constraints

- Keep the public API (paths, request/response fields, existing status codes) backwards compatible.
- Keep `create_app(settings)`, `Settings`, and the `PaymentGateway` interface
  (`charge`, `charge_count`, `fail_next`) — other services and our tests rely on them.
- The service may run with several worker threads against one database; an
  in-memory lock inside one process is not an acceptable fix on its own.
- Do not add new third-party dependencies, and do not modify the existing tests.

## Acceptance criteria

- [ ] No duplicate charges for sequential or concurrent retries with the same key.
- [ ] Conflicting reuse of a key is rejected with `422`.
- [ ] Missing / blank / over-long keys are rejected with `400`.
- [ ] Declines and successes are replayed; transient gateway failures are retryable.
- [ ] Existing behaviour (validation, listing, `GET`, decline handling) is unchanged.
- [ ] Public tests pass: `python -m pytest tests -q`.

## Running locally

```bash
pip install -r requirements.txt
uvicorn --factory payment_service.main:get_app --reload   # http://127.0.0.1:8000/docs
python -m pytest tests -q
```

Your change will additionally be evaluated against a private acceptance suite.
