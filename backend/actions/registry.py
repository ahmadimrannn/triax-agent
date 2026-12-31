"""Typed action inputs and deterministic customer-safe descriptions."""

from dataclasses import dataclass
from typing import Callable
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RefundInputs(Inputs):
    order_id: str = Field(min_length=1, max_length=128)
    payment_id: str = Field(min_length=1, max_length=128)
    amount_cents: int = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class CancelInputs(Inputs):
    order_id: str = Field(min_length=1, max_length=128)


class AddressInputs(Inputs):
    order_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=120)
    address1: str = Field(min_length=1, max_length=200)
    address2: str = Field(default="", max_length=200)
    city: str = Field(min_length=1, max_length=120)
    province: str = Field(default="", max_length=120)
    postal_code: str = Field(min_length=1, max_length=32)
    country_code: str = Field(pattern=r"^[A-Z]{2}$")

    @field_validator("name", "address1", "address2", "city", "province", "postal_code")
    @classmethod
    def printable(cls, value: str) -> str:
        if any(ord(c) < 32 for c in value):
            raise ValueError("Control characters are not allowed")
        return value.strip()


class InvoiceInputs(Inputs):
    invoice_id: str = Field(min_length=1, max_length=128)


@dataclass(frozen=True)
class ActionDefinition:
    connector: str
    inputs: type[Inputs]
    render: Callable[[Inputs], str]


REGISTRY = {
    "refund_order": ActionDefinition("stripe", RefundInputs,
        lambda p: f"Refund {p.currency} {p.amount_cents // 100}.{p.amount_cents % 100:02d} for order {p.order_id}."),
    "cancel_order": ActionDefinition("shopify", CancelInputs, lambda p: f"Cancel order {p.order_id}."),
    "update_shipping_address": ActionDefinition("shopify", AddressInputs,
        lambda p: f"Update the shipping address for order {p.order_id} to {p.address1}, {p.city}, {p.postal_code}, {p.country_code}."),
    "resend_invoice": ActionDefinition("stripe", InvoiceInputs, lambda p: f"Resend invoice {p.invoice_id}."),
}
