"""HTTP API for the payment service."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from payment_service import service
from payment_service.config import Settings, load_settings
from payment_service.db import Base, build_engine, build_session_factory
from payment_service.gateway import GatewayUnavailableError, PaymentGateway
from payment_service.schemas import PaymentCreate, PaymentOut


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    engine = build_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = build_session_factory(engine)

    app = FastAPI(title="Merchant Payments Service", version="1.5.0")
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.gateway = PaymentGateway(session_factory, settings.gateway_latency_seconds)

    def get_session(request: Request) -> Iterator[Session]:
        with request.app.state.session_factory() as session:
            yield session

    def get_gateway(request: Request) -> PaymentGateway:
        return request.app.state.gateway

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/payments", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
    def create_payment(
        payload: PaymentCreate,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        session: Session = Depends(get_session),
        gateway: PaymentGateway = Depends(get_gateway),
    ):
        try:
            payment, created = service.create_payment(session, gateway, payload, idempotency_key)
        except service.InvalidIdempotencyKey as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        except service.IdempotencyConflict:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Idempotency-Key was already used with a different request body",
            )
        except service.RequestInProgress:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="a request with this Idempotency-Key is still being processed; retry later",
            )
        except service.PaymentDeclined as exc:
            return JSONResponse(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                content={"detail": "card declined", "payment_id": exc.payment.id},
            )
        except GatewayUnavailableError:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="payment gateway unavailable")
        if not created:
            response.status_code = status.HTTP_200_OK
            response.headers["Idempotent-Replayed"] = "true"
        return payment

    @app.get("/payments/{payment_id}", response_model=PaymentOut)
    def get_payment(payment_id: int, session: Session = Depends(get_session)):
        payment = service.get_payment(session, payment_id)
        if payment is None:
            raise HTTPException(status_code=404, detail="payment not found")
        return payment

    @app.get("/payments", response_model=list[PaymentOut])
    def list_payments(customer_id: str | None = None, session: Session = Depends(get_session)):
        return service.list_payments(session, customer_id)

    return app


def get_app() -> FastAPI:
    """Factory for ``uvicorn --factory payment_service.main:get_app``."""
    return create_app()
