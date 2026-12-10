"""Position size from an account risk rule — arithmetic, not advice.

The user's standing requirement is that trading is strictly read-only: nothing
here opens, sizes or manages a real position, and nothing is persisted. It
answers a question the plan alone cannot: "if I were risking X% of Y, how much
would that be, given THIS stop?"

Why it is worth having
-----------------------
A plan with entry 1.0450 and stop 1.0318 says nothing about how much to risk.
Two people reading it can lose 0.1% and 20% of their account on the same call.
Sizing is the difference between a plan and a risk decision, and it is pure
arithmetic, so it can be exact and tested.

What it refuses to do
---------------------
* No leverage assumptions. `unit_value` is the value of one unit in account
  currency per 1.00 of price; the default is 1.0 and the caller must say
  otherwise. Inventing a lot size for an unknown broker would be a fabricated
  number.
* No rounding up. Size is always rounded DOWN, because rounding up is how a
  1% risk rule becomes 1.4%.
* No guarantee. The output says the stop can be gapped through, and that the
  past hit rate is not a promise.
"""
from __future__ import annotations

from decimal import ROUND_DOWN, Decimal, InvalidOperation

# Below this many units the number is noise (a fraction of the smallest
# tradeable unit on most venues), so the honest answer is "too small to place".
_MIN_UNITS = Decimal("0.000001")


def _decimal(value) -> Decimal | None:
    """An exact finite Decimal, or None.

    The sizing maths is done in Decimal, not float. In binary floating point
    `100 / 0.01` is 9999.999999999998, so flooring it gave 9,999.99 units where
    the exact answer is 10,000 — a wrong position size on a clean round number,
    which is exactly the case a user checks by hand.
    """
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return number if number.is_finite() else None


def _step(precision: int) -> Decimal:
    return Decimal(1).scaleb(-max(0, int(precision)))


def position_size(*, equity, risk_percent, entry, stop, unit_value: float = 1.0,
                  precision: int = 2) -> dict:
    """Units to risk exactly `risk_percent` of `equity` on this stop distance.

    Returns a dict rather than a number so a refusal is explicit: `units` is 0.0
    and `reason` says why, instead of a silently wrong size.
    """
    eq = _decimal(equity)
    pct = _decimal(risk_percent)
    ent = _decimal(entry)
    stp = _decimal(stop)
    uv = _decimal(unit_value)
    if eq is None or eq <= 0:
        return {"units": 0.0, "risk_amount": 0.0, "reason": "no usable account equity"}
    if pct is None or pct <= 0:
        return {"units": 0.0, "risk_amount": 0.0, "reason": "no usable risk percentage"}
    if pct > 100:
        return {"units": 0.0, "risk_amount": 0.0, "reason": "risk over 100% is not a risk rule"}
    if ent is None or stp is None or ent == stp:
        return {"units": 0.0, "risk_amount": 0.0,
                "reason": "no usable entry/stop, so the risk per unit is unknown"}
    if uv is None or uv <= 0:
        return {"units": 0.0, "risk_amount": 0.0, "reason": "no usable unit value"}

    risk_amount = eq * pct / Decimal(100)
    risk_per_unit = abs(ent - stp) * uv
    if risk_per_unit <= 0:
        return {"units": 0.0, "risk_amount": 0.0, "reason": "the stop sits on the entry"}

    units = (risk_amount / risk_per_unit).quantize(_step(precision), rounding=ROUND_DOWN)
    if units < _MIN_UNITS:
        return {"units": 0.0,
                "risk_amount": float(risk_amount.quantize(Decimal("0.01"), rounding=ROUND_DOWN)),
                "reason": ("the stop is so wide relative to the account that the risk "
                           "amount buys less than one tradeable unit")}
    actual_risk = units * risk_per_unit
    return {
        "units": float(units),
        "risk_amount": float(actual_risk.quantize(Decimal("0.01"), rounding=ROUND_DOWN)),
        "risk_percent_actual": float((actual_risk / eq * Decimal(100)).quantize(
            Decimal("0.0001"), rounding=ROUND_DOWN)),
        "risk_amount_if_full": float(risk_amount.quantize(Decimal("0.01"), rounding=ROUND_DOWN)),
        "risk_per_unit": float(risk_per_unit.quantize(Decimal("0.000001"), rounding=ROUND_DOWN)),
        "reason": "",
    }


def risk_report(plan: dict, *, equity=None, risk_percent: float = 1.0,
                unit_value: float = 1.0) -> str:
    """A short, honest sizing block for the plan report.

    With no equity supplied, no size is computed at all — the block says the
    stop distance and leaves the arithmetic to the user rather than inventing an
    account size.
    """
    entry, stop = plan.get("entry"), plan.get("stop")
    if entry is None or stop is None:
        return "Risk: no stop, so no size can be derived."
    try:
        distance = abs(float(entry) - float(stop))
    except (TypeError, ValueError):
        return "Risk: the plan's entry/stop are not numbers, so no size can be derived."
    lines = [f"Risk per unit: {distance:.5f} (entry to stop)."]
    if equity is None:
        lines.append("Size: not computed — no account equity was given, and an "
                     "invented account size is worse than none.")
        return "\n".join(lines)
    out = position_size(equity=equity, risk_percent=risk_percent, entry=entry,
                        stop=stop, unit_value=unit_value)
    if not out["units"]:
        lines.append(f"Size: {out['reason']}.")
        return "\n".join(lines)
    shown_equity = f"{float(equity):,.2f}" if _decimal(equity) is not None else str(equity)
    lines.append(
        f"Size: {out['units']} units risks {out['risk_amount']} "
        f"({out['risk_percent_actual']}% of {shown_equity}) — the rule asked for "
        f"{risk_percent}% ({out['risk_amount_if_full']}), rounded down.")
    lines.append("A stop can be gapped through, so the loss can exceed this. "
                 "This is arithmetic on a hypothesis, not a position.")
    return "\n".join(lines)
