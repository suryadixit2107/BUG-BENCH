"""Simulated card-network gateway.

Every successful call to :meth:`PaymentGateway.charge` moves real money in
production, so each call is recorded in the ``gateway_charges`` ledger.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import sessionmaker

from payment_service.models import Charge

# Customers whose cards are always declined by the issuer (used by QA).
DECLINED_CUSTOMERS = frozenset({"cust_declined"})


class GatewayUnavailableError(Exception):
    """Transient failure: the gateway did not process the charge. Safe to retry."""


class CardDeclinedError(Exception):
    """Permanent failure: the issuer declined the card. No charge was made."""


@dataclass
class ChargeResult:
    charge_id: str


class PaymentGateway:
    def __init__(self, session_factory: sessionmaker, latency_seconds: float = 0.05) -> None:
        self._session_factory = session_factory
        self._latency = latency_seconds
        self._lock = threading.Lock()
        self._fail_next = 0

    def fail_next(self, count: int = 1) -> None:
        """Make the next ``count`` charges fail with a transient error (fault injection)."""
        with self._lock:
            self._fail_next += count

    def charge(self, customer_id: str, amount_paise: int, currency: str) -> ChargeResult:
        # Simulate the network round-trip to the card network.
        time.sleep(self._latency)
        with self._lock:
            if self._fail_next > 0:
                self._fail_next -= 1
                raise GatewayUnavailableError("gateway timeout")
        if customer_id in DECLINED_CUSTOMERS:
            raise CardDeclinedError("card declined by issuer")
        charge_id = f"ch_{uuid.uuid4().hex[:24]}"
        with self._session_factory() as session:
            session.add(
                Charge(id=charge_id, customer_id=customer_id, amount_paise=amount_paise, currency=currency)
            )
            session.commit()
        return ChargeResult(charge_id=charge_id)

    def charge_count(self) -> int:
        with self._session_factory() as session:
            return session.query(Charge).count()
