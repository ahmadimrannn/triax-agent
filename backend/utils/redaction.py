"""Redact common payment, address and credential patterns from data leaving tools."""
import logging
import re
import traceback

CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
TOKEN = re.compile(r"\b(?:Bearer\s+|sk_(?:live|test)_|sk-|pk_(?:live|test)_|shpat_|shpss_)[A-Za-z0-9._-]{8,}\b", re.I)
ASSIGNED_TOKEN = re.compile(r"\b(?:api[_-]?key|access[_-]?token|secret|password)\s*[:=]\s*['\"]?[^\s,;'\"}]{8,}", re.I)
ADDRESS = re.compile(r"\b\d{1,6}\s+[A-Za-z0-9 .'-]+?\s+(?:street|st|road|rd|avenue|ave|lane|ln|drive|dr|boulevard|blvd)\b\.?", re.I)
UUID_PATTERN = re.compile(r"(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])", re.I)
HEX_ID_PATTERN = re.compile(r"(?<![0-9a-f])[0-9a-f]{16,64}(?![0-9a-f])", re.I)


def redact(value):
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if re.search(r"(?:secret|token|api.?key|password|address1|address2|street)", str(k), re.I)
                    else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, tuple):
        return tuple(redact(v) for v in value)
    if not isinstance(value, str):
        return value
    value = TOKEN.sub("[REDACTED_TOKEN]", value)
    value = ASSIGNED_TOKEN.sub("[REDACTED_TOKEN]", value)
    value = CARD.sub(lambda m: "****" + re.sub(r"\D", "", m.group())[-4:], value)
    return ADDRESS.sub("[REDACTED_ADDRESS]", value)


class RedactionFilter(logging.Filter):
    def filter(self, record):
        record.msg = redact(record.msg)
        if record.args:
            record.args = redact(record.args)
        if record.exc_info:
            record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        return True


def install_logging_redaction():
    previous = logging.getLogRecordFactory()
    if getattr(previous, "_triax_redacting", False):
        return

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        RedactionFilter().filter(record)
        return record

    factory._triax_redacting = True
    logging.setLogRecordFactory(factory)
