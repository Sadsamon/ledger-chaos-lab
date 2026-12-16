from decimal import ROUND_DOWN, Decimal

MAX_AMOUNT = 10**12


def convert(amount: int, rate: Decimal, src_exp: int, dst_exp: int) -> int:
    """Convert minor units between currencies, always rounding down."""
    value = Decimal(amount) * rate * Decimal(10) ** (dst_exp - src_exp)
    return int(value.to_integral_value(rounding=ROUND_DOWN))
