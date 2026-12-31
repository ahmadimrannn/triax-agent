"""Pure calculations used by procedures instead of language model arithmetic."""

from datetime import date, datetime, timezone


def days_since(value: date, today: date) -> int:
    return (today - value).days


def minutes_since(value: datetime, now: datetime) -> int:
    if value.tzinfo is None or now.tzinfo is None:
        raise ValueError("Timestamps must have a timezone")
    return int((now.astimezone(timezone.utc) - value.astimezone(timezone.utc)).total_seconds() // 60)


def cents_to_display(cents: int, currency: str) -> str:
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise ValueError("Amount must be integer cents")
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        raise ValueError("Currency must be a three-letter code")
    sign = "-" if cents < 0 else ""
    return f"{sign}{currency.upper()} {abs(cents) // 100}.{abs(cents) % 100:02d}"


DERIVED_FUNCTIONS = {"days_since": days_since, "minutes_since": minutes_since, "cents_to_display": cents_to_display}
