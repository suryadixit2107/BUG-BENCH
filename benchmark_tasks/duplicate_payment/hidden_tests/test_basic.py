"""Basic correctness of the payment API."""

from __future__ import annotations


def test_create_payment_returns_201_and_charges_once(pay, charges, body):
    response = pay("basic-1")
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "succeeded"
    assert data["customer_id"] == body["customer_id"]
    assert data["amount_paise"] == body["amount_paise"]
    assert data["gateway_charge_id"].startswith("ch_")
    assert charges() == 1


def test_get_payment_matches_created(client, pay):
    created = pay("basic-2").json()
    fetched = client.get(f"/payments/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == created


def test_unknown_payment_returns_404(client):
    assert client.get("/payments/424242").status_code == 404


def test_currency_is_normalised(pay, body):
    body["currency"] = "usd"
    assert pay("basic-3", body).json()["currency"] == "USD"


def test_invalid_payloads_rejected_with_422(pay, body, charges):
    for field, value in [("amount_paise", -5), ("amount_paise", 0), ("currency", "EU"), ("customer_id", "")]:
        payload = dict(body)
        payload[field] = value
        assert pay(f"basic-invalid-{field}-{value}", payload).status_code == 422
    assert charges() == 0
