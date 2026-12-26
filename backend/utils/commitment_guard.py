"""Flag specific customer-facing commitments that lack matching evidence."""

import re

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_COMMITMENT = re.compile(
    r"\b(?:"
    r"(?:we|i)\s+(?:(?:will|shall|have|already|are\s+going\s+to)\s+)?"
    r"(?:refund(?:ed)?|credit(?:ed)?|deliver(?:ed)?|ship(?:ped)?)\b"
    r"|(?:we|i)\s+(?:will|shall|have)\s+(?:issue|issued|provide|provided|process|processed|send|sent)\b"
    r"[^.!?\n]{0,60}\b(?:refund|credit|order|delivery|shipment)\b"
    r"|you\s+(?:will|shall|have)\s+(?:receive|received)\b[^.!?\n]{0,60}"
    r"\b(?:refund|credit|order|delivery|shipment)\b"
    r"|(?:you|your\s+(?:refund|credit|order|delivery))\s+(?:will|shall|have|has)\s+"
    r"(?:be\s+(?:refunded|credited|delivered|shipped))\b"
    r"|(?:your\s+)?(?:refund|credit|order|delivery)\s+(?:will|shall|has|have)\s+"
    r"(?:be\s+|been\s+)?(?:processed|issued|delivered|shipped|credited)\b"
    r"|(?:your|the)\s+(?:refund|credit|order|delivery)\s+"
    r"(?:is|was|has\s+been)\s+(?:approved|issued|processed|delivered|shipped|credited)\b"
    r"|(?:guarantee(?:d)?|guarantees)\b[^.!?\n]{0,100}\b(?:refund|credit|deliver\w*|ship\w*)\b"
    r"|\b(?:refund|credit|deliver\w*|ship\w*)\b[^.!?\n]{0,100}\bguarantee(?:d|s)?\b"
    r")",
    re.I,
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.casefold())).strip()


def unsupported_commitments(reply: str, evidence: str) -> list[str]:
    """Return unsupported commitment sentences; exact evidence text is allowed.

    The guard is intentionally conservative: a general policy does not prove a
    promise to a particular customer, and missing evidence is not approval.
    """
    source_sentences = [_normalize(sentence) for sentence in _SENTENCE.split(evidence or "")]
    unsupported = []
    previous = ""
    for sentence in _SENTENCE.split(reply or ""):
        continuation = (
            bool(re.search(r"\b(?:guaranteed|we guarantee)\b", sentence, re.I))
            and bool(re.search(r"\b(?:refund|credit|order|delivery|shipment)\b", previous, re.I))
        )
        if _COMMITMENT.search(sentence) or continuation:
            claim = _normalize(sentence)
            supported = any(
                claim in source and not re.search(r"\b(?:not|never|no|cannot|avoid|dont|do not)\b", source)
                for source in source_sentences
            )
            if claim and not supported:
                unsupported.append(sentence.strip())
        previous = sentence
    return unsupported
