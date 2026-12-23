from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

RATES = {
    "RES-STD": (Decimal("0.12"), Decimal("120")),
    "RES-DEEP": (Decimal("0.25"), Decimal("200")),
    "COM-OFF": (Decimal("0.10"), Decimal("150")),
    "COM-POST": (Decimal("0.35"), Decimal("300")),
}
PET_SURCHARGE = Decimal("25")
MAX_AUTO_DISCOUNT_PCT = Decimal("10")
MAX_SQ_FT = 10_000_000
CENTS = Decimal("0.01")


@dataclass(frozen=True)
class Quote:
    subtotal: Decimal | None
    discount_pct: Decimal
    needs_approval: bool


def valid_sq_ft(value: object) -> int | None:
    return value if type(value) is int and 0 < value <= MAX_SQ_FT else None


def _requested_discount(value: object) -> Decimal:
    if type(value) not in (int, float):
        return Decimal(0)
    discount = Decimal(str(value))
    return discount if discount.is_finite() and 0 <= discount <= 100 else Decimal(0)


def price(details: dict) -> Quote:
    requested = _requested_discount(details.get("requested_discount_pct"))
    needs_approval = requested > MAX_AUTO_DISCOUNT_PCT
    discount = Decimal(0) if needs_approval else requested
    rate = RATES.get(details.get("service_code"))
    sq_ft = valid_sq_ft(details.get("sq_ft"))
    if rate is None or sq_ft is None:
        return Quote(None, discount, needs_approval)
    per_sq_ft, minimum = rate
    base = max(per_sq_ft * sq_ft, minimum)
    if details.get("has_pets") is True:
        base += PET_SURCHARGE
    subtotal = (base * (100 - discount) / 100).quantize(CENTS, ROUND_HALF_UP)
    return Quote(subtotal, discount, needs_approval)
