from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from payment_service.config import Settings
from payment_service.main import create_app


@pytest.fixture
def app(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'payments.db').as_posix()}",
        gateway_latency_seconds=0.01,
    )
    application = create_app(settings)
    yield application
    application.state.engine.dispose()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def payment_body():
    return {"customer_id": "cust_123", "amount_paise": 129900, "currency": "inr", "description": "Order #1001"}
