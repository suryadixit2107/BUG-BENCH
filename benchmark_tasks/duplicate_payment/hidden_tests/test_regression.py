"""Existing behaviour that must keep working after the fix."""

from __future__ import annotations


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_list_filters_by_customer(pay, body, payments):
    pay("reg-1")
    pay("reg-2", dict(body, customer_id="cust_b"))
    pay("reg-3", dict(body, customer_id="cust_b", amount_paise=10))
    assert [p["customer_id"] for p in payments("cust_b")] == ["cust_b", "cust_b"]
    assert len(payments()) == 3


def test_list_is_ordered_by_creation(pay, payments):
    ids = [pay(f"order-{i}").json()["id"] for i in range(3)]
    assert [p["id"] for p in payments()] == ids


def test_decline_returns_402_with_payment_id(client, pay, body, charges):
    response = pay("reg-decline", dict(body, customer_id="cust_declined"))
    assert response.status_code == 402
    payment_id = response.json()["payment_id"]
    assert client.get(f"/payments/{payment_id}").json()["status"] == "declined"
    assert charges() == 0


def test_description_is_optional(pay, body):
    body.pop("description")
    response = pay("reg-nodesc", body)
    assert response.status_code == 201
    assert response.json()["description"] is None


def test_amount_upper_bound_still_enforced(pay, body):
    assert pay("reg-big", dict(body, amount_paise=100_000_001)).status_code == 422
