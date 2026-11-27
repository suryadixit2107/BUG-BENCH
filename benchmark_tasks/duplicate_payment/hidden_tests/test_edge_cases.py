"""Edge cases: transient failures, declines, unusual keys and request sequences."""

from __future__ import annotations


def test_transient_failure_is_retryable_without_orphans(app, pay, charges, payments):
    app.state.gateway.fail_next(1)
    assert pay("edge-transient").status_code == 502
    retry = pay("edge-transient")
    assert retry.status_code == 201
    assert charges() == 1
    stored = payments()
    assert len(stored) == 1
    assert stored[0]["status"] == "succeeded"


def test_decline_is_replayed_without_recharging(app, pay, body, payments):
    declined = dict(body, customer_id="cust_declined")
    first = pay("edge-decline", declined)
    second = pay("edge-decline", declined)
    assert first.status_code == second.status_code == 402
    assert first.json()["payment_id"] == second.json()["payment_id"]
    assert len(payments("cust_declined")) == 1


def test_blank_key_rejected(pay, charges):
    assert pay("   ").status_code == 400
    assert charges() == 0


def test_key_length_limits(pay, charges):
    assert pay("k" * 255).status_code == 201
    assert pay("k" * 256).status_code == 400
    assert charges() == 1


def test_keys_are_case_sensitive(pay, charges):
    assert pay("Edge-Case").status_code == 201
    assert pay("edge-case").status_code == 201
    assert charges() == 2


def test_rejected_conflict_does_not_poison_original(pay, body):
    original = pay("edge-poison").json()
    assert pay("edge-poison", dict(body, amount_cents=1)).status_code == 422
    replay = pay("edge-poison")
    assert replay.status_code == 200
    assert replay.json()["id"] == original["id"]
