"""Public tests for the payment service.

These tests are visible to the engineer working on the ticket. Passing them is
necessary but not sufficient: the service is also evaluated against a larger
private acceptance suite.
"""

from __future__ import annotations


def test_create_payment(client, app, payment_body):
    response = client.post("/payments", json=payment_body, headers={"Idempotency-Key": "order-1001"})
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "succeeded"
    assert data["amount_paise"] == 129900
    assert data["currency"] == "INR"
    assert data["gateway_charge_id"].startswith("ch_")
    assert app.state.gateway.charge_count() == 1


def test_get_payment(client, payment_body):
    created = client.post("/payments", json=payment_body, headers={"Idempotency-Key": "order-1002"}).json()
    response = client.get(f"/payments/{created['id']}")
    assert response.status_code == 200
    assert response.json() == created


def test_unknown_payment_returns_404(client):
    assert client.get("/payments/999999").status_code == 404


def test_invalid_amount_is_rejected(client, payment_body):
    payment_body["amount_paise"] = 0
    response = client.post("/payments", json=payment_body, headers={"Idempotency-Key": "order-bad"})
    assert response.status_code == 422


def test_retry_returns_original_payment(client, app, payment_body):
    headers = {"Idempotency-Key": "order-1003"}
    first = client.post("/payments", json=payment_body, headers=headers)
    second = client.post("/payments", json=payment_body, headers=headers)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert app.state.gateway.charge_count() == 1


def test_missing_idempotency_key_is_rejected(client, app, payment_body):
    response = client.post("/payments", json=payment_body)
    assert response.status_code == 400
    assert app.state.gateway.charge_count() == 0
