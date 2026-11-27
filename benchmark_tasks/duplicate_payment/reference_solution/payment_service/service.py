"""Payment business logic with durable idempotency handling."""

from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from payment_service.gateway import CardDeclinedError, PaymentGateway
from payment_service.models import IdempotencyRecord, Payment
from payment_service.schemas import PaymentCreate

MAX_KEY_LENGTH = 255


class InvalidIdempotencyKey(Exception):
    pass


class IdempotencyConflict(Exception):
    """The key was already used with a different request body."""


class RequestInProgress(Exception):
    """Another request with the same key is still being processed."""


class PaymentDeclined(Exception):
    def __init__(self, payment: Payment) -> None:
        super().__init__("card declined")
        self.payment = payment


def validate_key(idempotency_key: str | None) -> str:
    if idempotency_key is None or not idempotency_key.strip():
        raise InvalidIdempotencyKey("Idempotency-Key header is required")
    if len(idempotency_key) > MAX_KEY_LENGTH:
        raise InvalidIdempotencyKey(f"Idempotency-Key must be at most {MAX_KEY_LENGTH} characters")
    return idempotency_key


def fingerprint(data: PaymentCreate) -> str:
    canonical = json.dumps(data.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _replay(session: Session, key: str, request_fingerprint: str) -> Payment:
    record = session.get(IdempotencyRecord, key)
    if record is None:
        # The original attempt failed transiently and released the key between
        # our insert attempt and this read; the client should simply retry.
        raise RequestInProgress()
    if record.request_fingerprint != request_fingerprint:
        raise IdempotencyConflict()
    if record.state != "completed" or record.payment_id is None:
        raise RequestInProgress()
    payment = session.get(Payment, record.payment_id)
    if payment is None:  # pragma: no cover - guarded by FK
        raise RequestInProgress()
    if payment.status == "declined":
        raise PaymentDeclined(payment)
    return payment


def _release(session: Session, payment_id: int, key: str) -> None:
    """Undo the claim after a transient failure so the client can retry."""
    session.rollback()
    record = session.get(IdempotencyRecord, key)
    if record is not None:
        session.delete(record)
    payment = session.get(Payment, payment_id)
    if payment is not None:
        session.delete(payment)
    session.commit()


def create_payment(
    session: Session,
    gateway: PaymentGateway,
    data: PaymentCreate,
    idempotency_key: str | None,
) -> tuple[Payment, bool]:
    """Create and charge a payment exactly once per idempotency key.

    Returns ``(payment, created)``; ``created`` is False for a replay.
    """
    key = validate_key(idempotency_key)
    request_fingerprint = fingerprint(data)

    # 1. Atomically claim the key. Only one request can win this insert.
    session.add(IdempotencyRecord(key=key, request_fingerprint=request_fingerprint, state="in_progress"))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return _replay(session, key, request_fingerprint), False

    # 2. Record the pending payment before calling the gateway.
    payment = Payment(
        idempotency_key=key,
        customer_id=data.customer_id,
        amount_cents=data.amount_cents,
        currency=data.currency,
        description=data.description,
        status="pending",
    )
    session.add(payment)
    session.flush()
    session.get(IdempotencyRecord, key).payment_id = payment.id
    session.commit()

    # 3. Charge, then finalise payment and claim in a single transaction.
    try:
        result = gateway.charge(data.customer_id, data.amount_cents, data.currency)
    except CardDeclinedError:
        payment.status = "declined"
        session.get(IdempotencyRecord, key).state = "completed"
        session.commit()
        raise PaymentDeclined(payment)
    except Exception:
        _release(session, payment.id, key)
        raise

    payment.status = "succeeded"
    payment.gateway_charge_id = result.charge_id
    session.get(IdempotencyRecord, key).state = "completed"
    session.commit()
    return payment, True


def get_payment(session: Session, payment_id: int) -> Payment | None:
    return session.get(Payment, payment_id)


def list_payments(session: Session, customer_id: str | None = None) -> list[Payment]:
    stmt = select(Payment).order_by(Payment.id)
    if customer_id:
        stmt = stmt.where(Payment.customer_id == customer_id)
    return list(session.scalars(stmt))
