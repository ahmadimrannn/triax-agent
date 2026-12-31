"""Typed action inputs and deterministic customer-safe descriptions."""

from dataclasses import dataclass
from functools import partial
from typing import Callable
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @model_validator(mode="after")
    def no_control_characters(self):
        if any(isinstance(value, str) and any(ord(char) < 32 or ord(char) == 127 for char in value)
               for value in self.__dict__.values()):
            raise ValueError("Control characters are not allowed")
        return self


class RefundInputs(Inputs):
    order_id: str = Field(min_length=1, max_length=128)
    payment_id: str = Field(min_length=1, max_length=128)
    amount_cents: int = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")

    @field_validator("currency")
    @classmethod
    def supported_currency(cls, value: str) -> str:
        if value not in {"USD", "EUR", "GBP", "CAD", "AUD", "NZD", "CHF"}:
            raise ValueError("Currency is not supported for cent-based refunds")
        return value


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
    def printable(cls, value: str, info: ValidationInfo) -> str:
        if any(ord(c) < 32 for c in value):
            raise ValueError("Control characters are not allowed")
        value = value.strip()
        if not value and info.field_name not in {"address2", "province"}:
            raise ValueError("Value is required")
        return value


class InvoiceInputs(Inputs):
    invoice_id: str = Field(min_length=1, max_length=128)


@dataclass(frozen=True)
class ActionDefinition:
    action_type: str
    connector: str
    inputs: type[Inputs]
    render: Callable[[Inputs], str]
    idempotency: str

    @property
    def executor(self):
        from actions.providers import execute_action
        return partial(execute_action, self.action_type)

    @property
    def verifier(self):
        from actions.providers import verify_action
        return partial(verify_action, self.action_type)

    @property
    def cap_rules(self) -> tuple[str, ...]:
        return (("hard_ceiling", "reviewer_cap", "paid_minus_refunded", "customer_daily")
                if self.action_type == "refund_order" else ("customer_daily",))

    def required_role(self, params: Inputs, reviewer_cap_cents: int, hard_ceiling_cents: int) -> str:
        if reviewer_cap_cents < 0 or hard_ceiling_cents < 0:
            raise ValueError("Invalid action cap")
        amount = getattr(params, "amount_cents", 0)
        if amount > hard_ceiling_cents:
            raise ValueError("Action exceeds the hard ceiling")
        return "admin" if amount > reviewer_cap_cents else "reviewer"


def _render_address(p: AddressInputs) -> str:
    address = ", ".join(value for value in (p.name, p.address1, p.address2, p.city,
                                            p.province, p.postal_code, p.country_code) if value)
    return f"Update the shipping address for order {p.order_id} to {address}."


REGISTRY = {
    "refund_order": ActionDefinition("refund_order", "stripe", RefundInputs,
        lambda p: f"Refund {p.currency} {p.amount_cents // 100}.{p.amount_cents % 100:02d} for order {p.order_id} (payment {p.payment_id}).",
        "provider_idempotency_key"),
    "cancel_order": ActionDefinition("cancel_order", "shopify", CancelInputs,
                                     lambda p: f"Cancel order {p.order_id} without an automatic refund; payment authorizations may be voided.",
                                     "claim_and_verify_before_retry"),
    "update_shipping_address": ActionDefinition("update_shipping_address", "shopify", AddressInputs, _render_address,
                                                  "claim_and_verify_before_retry"),
    "resend_invoice": ActionDefinition("resend_invoice", "stripe", InvoiceInputs, lambda p: f"Resend invoice {p.invoice_id}.",
                                       "provider_idempotency_key"),
}
