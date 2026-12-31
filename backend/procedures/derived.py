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


def apply_derived_fields(data: dict, definitions: dict, now: datetime) -> dict:
    """Calculate named fields only from already-filtered connector data."""
    if now.tzinfo is None:
        raise ValueError("Current timestamp must have a timezone")
    output = dict(data)

    def lookup(path):
        value = data
        for part in path.split("."):
            if not isinstance(value, dict) or part not in value:
                raise ValueError("Derived input is missing")
            value = value[part]
        return value

    for name, spec in definitions.items():
        if not name.isidentifier() or name in output:
            raise ValueError("Invalid derived output name")
        value = lookup(spec.source)
        if spec.function == "days_since":
            if not isinstance(value, str):
                raise ValueError("Date must be an ISO string")
            if len(value) == 10:
                parsed = date.fromisoformat(value)
            else:
                parsed_timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed_timestamp.tzinfo is None:
                    raise ValueError("Timestamp must have a timezone")
                parsed = parsed_timestamp.astimezone(timezone.utc).date()
            output[name] = days_since(parsed, now.astimezone(timezone.utc).date())
        elif spec.function == "minutes_since":
            if not isinstance(value, str):
                raise ValueError("Timestamp must be an ISO string")
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            output[name] = minutes_since(parsed, now)
        elif spec.function == "cents_to_display":
            if not spec.currency_source:
                raise ValueError("Currency source is required")
            output[name] = cents_to_display(value, lookup(spec.currency_source))
        elif spec.function == "count":
            if not isinstance(value, list):
                raise ValueError("Count source must be a list")
            output[name] = len(value)
        else:
            raise ValueError("Unknown derived function")
    return output
