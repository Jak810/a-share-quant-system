"""Pure, PAPER-only accounting calculations for cash movements and corporate actions.

No database writes or posting authority are provided by this module.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from collections.abc import Mapping, Sequence

_MAX_DECIMAL_DIGITS = 128
_MAX_DECIMAL_EXPONENT = 128
_ARITHMETIC_PRECISION = 512
_MAX_INTEGER = 2**63 - 1


def _amount(value, field: str, *, positive: bool = False, nonnegative: bool = False) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError(f"{field} must be a finite decimal")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a finite decimal") from None
    if not result.is_finite() or (positive and result <= 0) or (nonnegative and result < 0):
        raise ValueError(f"{field} is outside the permitted range")
    parts = result.as_tuple()
    if (len(parts.digits) > _MAX_DECIMAL_DIGITS
            or abs(parts.exponent) > _MAX_DECIMAL_EXPONENT
            or (result != 0 and abs(result.adjusted()) > _MAX_DECIMAL_EXPONENT)):
        raise ValueError(f"{field} exceeds the supported decimal precision or exponent")
    return result


def _positive_int(value, field: str) -> int:
    if (isinstance(value, bool) or not isinstance(value, int)
            or value <= 0 or value > _MAX_INTEGER):
        raise ValueError(f"{field} must be a positive bounded integer")
    return value


def _identity(value, field: str, limit: int = 128) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{field} must be a canonical non-empty identifier")
    return value


@dataclass(frozen=True)
class CashMovementCalculation:
    direction: str
    principal: Decimal
    fee: Decimal
    cash_delta: Decimal
    cash_after: Decimal


@dataclass(frozen=True)
class DividendCalculation:
    eligible_quantity: int
    gross_per_share: Decimal
    withholding_rate: Decimal
    gross_amount: Decimal
    withholding_amount: Decimal
    net_amount: Decimal


@dataclass(frozen=True)
class SplitLotAdjustment:
    lot_id: str
    instrument: str
    old_quantity: int
    new_quantity: int
    old_unit_cost: Decimal
    new_unit_cost: Decimal
    total_cost_basis: Decimal


def calculate_cash_movement(*, direction: str, principal, fee, current_cash) -> CashMovementCalculation:
    """Calculate a deposit/withdrawal without posting it to any ledger."""
    if not isinstance(direction, str) or direction not in {"DEPOSIT", "WITHDRAWAL"}:
        raise ValueError("unsupported cash movement direction")
    amount = _amount(principal, "principal", positive=True)
    charge = _amount(fee, "fee", nonnegative=True)
    cash = _amount(current_cash, "current_cash", nonnegative=True)
    with localcontext() as context:
        context.prec = _ARITHMETIC_PRECISION
        if direction == "DEPOSIT":
            if charge > amount:
                raise ValueError("deposit fee cannot exceed principal")
            delta = amount - charge
        else:
            delta = -(amount + charge)
            if amount + charge > cash:
                raise ValueError("withdrawal exceeds available cash")
        cash_after = cash + delta
    return CashMovementCalculation(direction, amount, charge, delta, cash_after)


def calculate_cash_dividend(*, eligible_quantity: int, gross_per_share, withholding_rate) -> DividendCalculation:
    """Calculate gross/withholding/net dividend; no tax policy is inferred."""
    quantity = _positive_int(eligible_quantity, "eligible_quantity")
    per_share = _amount(gross_per_share, "gross_per_share", nonnegative=True)
    rate = _amount(withholding_rate, "withholding_rate", nonnegative=True)
    if rate > 1:
        raise ValueError("withholding_rate must be between zero and one")
    with localcontext() as context:
        context.prec = _ARITHMETIC_PRECISION
        gross = per_share * quantity
        withholding = gross * rate
        net = gross - withholding
    return DividendCalculation(quantity, per_share, rate, gross, withholding, net)


def calculate_split_adjustments(*, lots: Sequence[Mapping], numerator: int, denominator: int) -> tuple[SplitLotAdjustment, ...]:
    """Apply new-shares/old-shares ratio; fractional shares fail closed."""
    numerator = _positive_int(numerator, "numerator")
    denominator = _positive_int(denominator, "denominator")
    if isinstance(lots, (str, bytes)) or not isinstance(lots, Sequence):
        raise TypeError("lots must be a sequence of lot mappings")
    seen: set[str] = set()
    output = []
    for lot in lots:
        if not isinstance(lot, Mapping):
            raise TypeError("each lot must be a mapping")
        lot_id = _identity(lot.get("lot_id"), "lot_id")
        instrument = _identity(lot.get("instrument"), "instrument", 64)
        if lot_id in seen:
            raise ValueError("duplicate lot_id")
        seen.add(lot_id)
        old_quantity = _positive_int(lot.get("quantity"), "lot quantity")
        old_cost = _amount(lot.get("unit_cost"), "unit_cost", positive=True)
        scaled = old_quantity * numerator
        if scaled % denominator:
            raise ValueError("fractional post-action shares require verified cash-in-lieu policy")
        new_quantity = scaled // denominator
        if new_quantity <= 0 or new_quantity > _MAX_INTEGER:
            raise ValueError("corporate action would produce an unsupported lot quantity")
        with localcontext() as context:
            context.prec = _ARITHMETIC_PRECISION
            basis = old_cost * old_quantity
        # Keep total lot basis as the authoritative exact amount. The per-share
        # unit cost is a high-precision Decimal derivation and may be recurring.
        with localcontext() as context:
            context.prec = 50
            new_cost = old_cost * denominator / numerator
        output.append(SplitLotAdjustment(lot_id, instrument, old_quantity, new_quantity, old_cost, new_cost, basis))
    return tuple(output)
