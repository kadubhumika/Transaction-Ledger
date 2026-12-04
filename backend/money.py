
from decimal import Decimal
from typing import Annotated

from pydantic import Field

MAX_DIGITS = 18
DECIMAL_PLACES = 2
CENT = Decimal("0.01")

# Any money amount: at most 18 digits in total, at most 2 after the point,
# and never NaN / Infinity.
Money = Annotated[
    Decimal,
    Field(max_digits=MAX_DIGITS, decimal_places=DECIMAL_PLACES, allow_inf_nan=False),
]

# A money amount that must be greater than zero (transfers, scheduled payments).
PositiveMoney = Annotated[
    Decimal,
    Field(gt=0, max_digits=MAX_DIGITS, decimal_places=DECIMAL_PLACES, allow_inf_nan=False),
]


def fmt(value) -> str:
    """1234567.5 -> '1,234,567.50' (for statements and messages)."""
    return f"{Decimal(value):,.2f}"
