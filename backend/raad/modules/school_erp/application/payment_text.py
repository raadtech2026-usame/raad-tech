"""Reads a mobile-money confirmation message (ADR-0068).

Deliberately generic. We have **no sample messages** from EVC Plus, Zaad or Sahal, so this finds
only what every such message must contain, an amount, who sent it, and a reference if one is
labelled, and leaves everything it is unsure of as `None`. A provider-specific parser is added only
against real samples, with tests built from them. Nothing here guesses: when two different amounts
or two different numbers are plausible, it returns none of them and the notice goes to review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_AMOUNT = re.compile(
    r"(?:(?P<cur1>\$|usd|us\$|shs?|ssh|so\.?sh)\s*(?P<a1>\d[\d,]*(?:\.\d{1,2})?)"
    r"|(?P<a2>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<cur2>\$|usd|dollars?|shs?|ssh))",
    re.IGNORECASE,
)
_PHONE = re.compile(r"(?<![\d])(?:\+|00)?(?:252)?0?(6\d{7,8}|7\d{7,8})(?![\d])")
_REFERENCE = re.compile(
    r"(?:ref(?:erence)?|txn?|trans(?:action)?(?:\s*id)?|id)\s*[:#=\-]?\s*([A-Za-z0-9]{6,32})",
    re.IGNORECASE,
)
_CURRENCY = {"$": "USD", "usd": "USD", "us$": "USD", "dollar": "USD", "dollars": "USD"}


@dataclass(frozen=True)
class ParsedPayment:
    amount: Decimal | None
    currency: str | None
    sender_phone: str | None
    reference: str | None


def normalise_somali_phone(raw: str) -> str | None:
    """`061 234 5678`, `0612345678`, `252612345678` and `+252612345678` all become
    `+252612345678`. `None` when it is not a Somali mobile number."""
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("00252"):
        digits = digits[5:]
    elif digits.startswith("252"):
        digits = digits[3:]
    digits = digits.lstrip("0")
    return f"+252{digits}" if re.fullmatch(r"[67]\d{7,8}", digits) else None


def parse_payment_text(text: str) -> ParsedPayment:
    clean = " ".join(text.split())

    amounts: set[tuple[Decimal, str | None]] = set()
    for m in _AMOUNT.finditer(clean):
        raw = (m.group("a1") or m.group("a2")).replace(",", "")
        cur = (m.group("cur1") or m.group("cur2") or "").lower().rstrip(".")
        try:
            value = Decimal(raw)
        except InvalidOperation:
            continue
        if value > 0:
            amounts.add((value, _CURRENCY.get(cur)))
    amount = currency = None
    if len(amounts) == 1:
        amount, currency = next(iter(amounts))

    phones = {p for m in _PHONE.finditer(clean) if (p := normalise_somali_phone(m.group(0)))}
    phone = next(iter(phones)) if len(phones) == 1 else None

    refs = {m.group(1) for m in _REFERENCE.finditer(clean)}
    reference = next(iter(refs)) if len(refs) == 1 else None
    return ParsedPayment(amount=amount, currency=currency, sender_phone=phone, reference=reference)
