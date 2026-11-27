# Merchant Payments Service — payment service

A small FastAPI service that accepts payment requests, charges the customer
through the card-network gateway, and stores the resulting payment.

## Layout

| Path | Purpose |
|---|---|
| `payment_service/main.py` | HTTP API (`create_app(settings)` factory) |
| `payment_service/service.py` | Payment business logic |
| `payment_service/models.py` | SQLAlchemy models (`payments`, `gateway_charges`) |
| `payment_service/gateway.py` | Simulated card-network gateway (records every real charge) |
| `payment_service/schemas.py` | Request / response models |
| `tests/` | Public test suite |

## API

- `POST /payments` — header `Idempotency-Key`, JSON body
  `{"customer_id": str, "amount_paise": int, "currency": "INR", "description": str | null}`.
  Returns `201` with the payment; `402` if the card is declined; `502` if the gateway is unavailable.
- `GET /payments/{id}` — fetch a payment.
- `GET /payments?customer_id=...` — list payments.
- `GET /health`

## Running

```bash
pip install -r requirements.txt
uvicorn --factory payment_service.main:get_app --reload
python -m pytest tests -q
```
