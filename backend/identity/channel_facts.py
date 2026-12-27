"""Extract identity proof from trusted channel metadata."""

import re
from email.utils import parseaddr

from identity.resolver import ChannelFacts

# A future chat widget must validate a signed token before creating channel facts.


def _remove_comments(value: str) -> str:
    """Remove nested comments and reject ambiguous quoted fields."""
    depth = 0
    result = []
    escaped = False
    for char in value:
        if escaped:
            escaped = False
        elif char == "\\" and depth:
            escaped = True
        elif char == "(":
            depth += 1
        elif char == ")":
            if not depth:
                return ""
            depth -= 1
        elif not depth:
            if char in {'"', "\\"}:
                return ""
            result.append(char)
    return "" if depth or escaped else "".join(result)


def gmail_facts(headers: list[dict]) -> ChannelFacts:
    """Use the first Gmail authentication result and the From address."""
    senders = [str(h.get("value") or "") for h in headers if str(h.get("name") or "").lower() == "from"]
    sender = senders[0] if len(senders) == 1 else ""
    address = parseaddr(sender)[1].lower()
    domain = address.rpartition("@")[2]
    results = next((str(h.get("value") or "") for h in headers if str(h.get("name") or "").lower() == "authentication-results"), "")
    proof = None
    if domain and re.match(r"^\s*mx\.google\.com\s*;", results, re.I):
        clauses = re.split(r";\s*", _remove_comments(results))[1:]
        dmarc = any(re.match(r"\s*dmarc\s*=\s*pass\b", c, re.I) and re.search(r"\bheader\.from\s*=\s*" + re.escape(domain) + r"(?:\s|$|;)", c, re.I) for c in clauses)
        spf = any(re.match(r"\s*spf\s*=\s*pass\b", c, re.I) and re.search(r"\bsmtp\.mailfrom\s*=\s*(?:[^\s;@]+@)?" + re.escape(domain) + r"(?:\s|$|;)", c, re.I) for c in clauses)
        dkim = any(re.match(r"\s*dkim\s*=\s*pass\b", c, re.I) and re.search(r"\bheader\.(?:d|i)\s*=\s*@?" + re.escape(domain) + r"(?:\s|$|;)", c, re.I) for c in clauses)
        failed = any(re.match(r"\s*(?:dmarc|spf|dkim)\s*=\s*(?:fail|softfail|temperror|permerror)\b", c, re.I) for c in clauses)
        if dmarc and not failed:
            proof = "gmail_dmarc_pass"
        elif spf and dkim and not failed:
            proof = "gmail_spf_dkim_pass"
    return ChannelFacts("email", address, proof)
