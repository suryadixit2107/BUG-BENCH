"""Concurrent duplicate submissions (double-taps, aggressive client retries)."""

from __future__ import annotations

ACCEPTED = {200, 201, 409}


def _assert_single_outcome(responses):
    codes = [r.status_code for r in responses]
    assert set(codes) <= ACCEPTED, codes
    assert codes.count(201) == 1, codes
    ids = {r.json()["id"] for r in responses if r.status_code in (200, 201)}
    assert len(ids) == 1, ids
    return ids.pop()


def test_concurrent_same_key_charges_once(pay, charges, payments, concurrently):
    responses = concurrently([lambda: pay("race-1")] * 12)
    _assert_single_outcome(responses)
    assert charges() == 1
    assert len(payments()) == 1


def test_retry_after_concurrent_burst_returns_same_payment(pay, charges, concurrently):
    responses = concurrently([lambda: pay("race-2")] * 8)
    payment_id = _assert_single_outcome(responses)
    replay = pay("race-2")
    assert replay.status_code == 200
    assert replay.json()["id"] == payment_id
    assert charges() == 1


def test_concurrent_distinct_keys_all_succeed(pay, charges, payments, concurrently):
    calls = [lambda i=i: pay(f"distinct-{i}") for i in range(10)]
    responses = concurrently(calls)
    assert [r.status_code for r in responses] == [201] * 10
    assert len({r.json()["id"] for r in responses}) == 10
    assert charges() == 10
    assert len(payments()) == 10


def test_concurrent_mixed_keys(pay, charges, payments, concurrently):
    calls = [lambda k=k: pay(f"mixed-{k}") for k in ("a", "b", "c") for _ in range(5)]
    responses = concurrently(calls)
    assert {r.status_code for r in responses} <= ACCEPTED
    assert charges() == 3
    assert len(payments()) == 3


def test_concurrent_conflicting_bodies_charge_once(pay, body, charges, concurrently):
    other = dict(body, amount_paise=body["amount_paise"] * 2)
    calls = [lambda: pay("race-conflict")] * 5 + [lambda: pay("race-conflict", other)] * 5
    responses = concurrently(calls)
    assert {r.status_code for r in responses} <= ACCEPTED | {422}
    assert charges() == 1
