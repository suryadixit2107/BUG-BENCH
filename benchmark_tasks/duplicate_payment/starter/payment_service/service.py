"""Payment business logic."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from payment_service.gateway import CardDeclinedError, PaymentGateway
from payment_service.models import Payment
from payment_service.schemas import PaymentCreate


class PaymentDeclined(Exception):
    def __init__(self, payment: Payment) -> None:
        super().__init__("card declined")
        self.payment = payment


def find_completed_payment(session: Session, idempotency_key: str) -> Payment | None:
    stmt = select(Payment).where(
        Payment.idempotency_key == idempotency_key, Payment.status == "succeeded"
    )
    return session.scalars(stmt).first()


def create_payment(
    session: Session,
    gateway: PaymentGateway,
    data: PaymentCreate,
    idempotency_key: str | None,
) -> tuple[Payment, bool]:
    """Create and charge a payment.

    Returns ``(payment, created)`` where ``created`` is False when an earlier
    payment for the same idempotency key was returned instead.
    """
    if idempotency_key:
        existing = find_completed_payment(session, idempotency_key)
        if existing is not None:
            return existing, False

    payment = Payment(
        idempotency_key=idempotency_key,
        customer_id=data.customer_id,
        amount_cents=data.amount_cents,
        currency=data.currency,
        description=data.description,
        status="pending",
    )
    session.add(payment)
    session.commit()

    try:
        result = gateway.charge(data.customer_id, data.amount_cents, data.currency)
    except CardDeclinedError:
        payment.status = "declined"
        session.commit()
        raise PaymentDeclined(payment)

    payment.status = "succeeded"
    payment.gateway_charge_id = result.charge_id
    session.commit()
    return payment, True


def get_payment(session: Session, payment_id: int) -> Payment | None:
    return session.get(Payment, payment_id)


def list_payments(session: Session, customer_id: str | None = None) -> list[Payment]:
    stmt = select(Payment).order_by(Payment.id)
    if customer_id:
        stmt = stmt.where(Payment.customer_id == customer_id)
    return list(session.scalars(stmt))
