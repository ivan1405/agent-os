"""Decimal money rules.

Rounding rules (documented in README):

1. Rates are USD (or the price table currency) per one million tokens with at most
   ``RATE_PLACES`` fractional digits.
2. A cost line is the exact sum of ``tokens * rate / 1_000_000`` over its token categories,
   rounded once to ``AMOUNT_PLACES`` (12) fractional digits with ROUND_HALF_EVEN.
   Categories are never rounded individually.
3. Totals are exact sums of stored cost line amounts and are never re-rounded.
4. Display rounding (for example to cents) is a presentation concern of the client.
"""

import re
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)

AMOUNT_PLACES = 12
RATE_PLACES = 10
TOKENS_PER_PRICE_UNIT = Decimal(1_000_000)
_AMOUNT_QUANTUM = Decimal(1).scaleb(-AMOUNT_PLACES)
_CONTEXT = Context(
    prec=60, rounding=ROUND_HALF_EVEN, traps=[InvalidOperation, Overflow, DivisionByZero]
)
_DECIMAL_TEXT = re.compile(r"^[0-9]{1,12}(\.[0-9]{1,12})?$")
_RATE_TEXT = re.compile(r"^[0-9]{1,9}(\.[0-9]{1,10})?$")


def money_context() -> Context:
    return _CONTEXT.copy()


def round_amount(value: Decimal) -> Decimal:
    """Rule 2: one rounding step per cost line."""
    with localcontext(_CONTEXT):
        return value.quantize(_AMOUNT_QUANTUM, rounding=ROUND_HALF_EVEN)


def token_cost(tokens: int, rate_per_million: Decimal) -> Decimal:
    """Exact cost of `tokens` at `rate_per_million`; never rounded here."""
    with localcontext(_CONTEXT):
        return Decimal(tokens) * rate_per_million / TOKENS_PER_PRICE_UNIT


def parse_rate(text: str) -> Decimal:
    if not _RATE_TEXT.match(text):
        raise ValueError(
            f"rate must be a non-negative decimal string with at most {RATE_PLACES} decimals"
        )
    return Decimal(text)


def parse_amount(text: str) -> Decimal:
    if not _DECIMAL_TEXT.match(text):
        raise ValueError(
            f"amount must be a non-negative decimal string with at most {AMOUNT_PLACES} decimals"
        )
    return Decimal(text)


def format_decimal(value: Decimal) -> str:
    """Plain decimal string without exponent or trailing zeros: Decimal('0.004000') -> '0.004'."""
    if value == 0:
        return "0"
    normalized = value.normalize(_CONTEXT)
    text = format(normalized, "f")
    return text
