from decimal import Decimal, ROUND_HALF_UP

QUANTUM = Decimal("0.0001")

def quantize_money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(QUANTUM, rounding=ROUND_HALF_UP)

def event_charge(pricing_model: str, unit_rate: Decimal, event_type: str) -> Decimal:
    if pricing_model == "CPC" and event_type == "click":
        return quantize_money(unit_rate)
    if pricing_model == "CPM" and event_type == "impression":
        return quantize_money(Decimal(unit_rate) / Decimal("1000"))
    return Decimal("0.0000")

def split_revenue(charge: Decimal) -> tuple[Decimal, Decimal]:
    publisher = quantize_money(Decimal(charge) * Decimal("0.70"))
    return publisher, quantize_money(Decimal(charge) - publisher)
