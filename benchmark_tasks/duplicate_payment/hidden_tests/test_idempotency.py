"""Sequential idempotency semantics."""

from __future__ import annotations


def test_replay_returns_original_payment(pay):
    first = pay("idem-1")
    second = pay("idem-1")
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json() == first.json()


def test_many_retries_charge_once(pay, charges, payments):
    ids = {pay("idem-2").json()["id"] for _ in range(5)}
    assert len(ids) == 1
    assert charges() == 1
    assert len(payments()) == 1


def test_missing_key_rejected_without_charge(pay, charges, payments):
    assert pay(None).status_code == 400
    assert charges() == 0
    assert payments() == []


def test_key_reuse_with_different_amount_is_conflict(pay, body, charges):
    assert pay("idem-3").status_code == 201
    body["amount_cents"] += 1
    assert pay("idem-3", body).status_code == 422
    assert charges() == 1


def test_key_reuse_with_different_customer_is_conflict(pay, body, charges, payments):
    assert pay("idem-4").status_code == 201
    body["customer_id"] = "cust_other"
    assert pay("idem-4", body).status_code == 422
    assert charges() == 1
    assert payments("cust_other") == []


def test_distinct_keys_create_distinct_payments(pay, charges):
    a = pay("idem-5a").json()
    b = pay("idem-5b").json()
    assert a["id"] != b["id"]
    assert charges() == 2
