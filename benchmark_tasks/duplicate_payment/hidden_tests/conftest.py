"""Fixtures for the private acceptance suite (never copied into the agent workspace)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

BODY = {"customer_id": "cust_42", "amount_paise": 49900, "currency": "INR", "description": "Invoice 42"}


@pytest.fixture
def app(tmp_path):
    # Imported lazily so a submission that fails to import produces a per-test
    # error in the report (scored as 0) instead of aborting the whole run.
    from payment_service.config import Settings
    from payment_service.main import create_app

    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'acceptance.db').as_posix()}",
        # Large enough that the window between "check" and "charge" is realistic.
        gateway_latency_seconds=0.05,
    )
    application = create_app(settings)
    yield application
    application.state.engine.dispose()


@pytest.fixture
def client(app):
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def body():
    return dict(BODY)


@pytest.fixture
def pay(client):
    def _pay(key: str | None, payload: dict | None = None):
        headers = {} if key is None else {"Idempotency-Key": key}
        return client.post("/payments", json=payload if payload is not None else dict(BODY), headers=headers)

    return _pay


@pytest.fixture
def charges(app):
    return app.state.gateway.charge_count


@pytest.fixture
def payments(client):
    def _payments(customer_id: str | None = None) -> list[dict]:
        params = {"customer_id": customer_id} if customer_id else None
        response = client.get("/payments", params=params)
        assert response.status_code == 200
        return response.json()

    return _payments


@pytest.fixture
def concurrently():
    def _run(calls, workers: int = 16):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(call) for call in calls]
            return [f.result() for f in futures]

    return _run
