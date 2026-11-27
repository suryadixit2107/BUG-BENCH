"""Request/response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PaymentCreate(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    amount_paise: int = Field(gt=0, le=100_000_000)
    currency: str = Field(min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=255)

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        if not value.isalpha():
            raise ValueError("currency must be a 3-letter ISO code")
        return value.upper()


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: str
    amount_paise: int
    currency: str
    description: str | None
    status: str
    gateway_charge_id: str | None
    created_at: datetime
