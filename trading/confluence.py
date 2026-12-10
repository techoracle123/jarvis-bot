"""The layers a single chart cannot give you: higher timeframe, session, geometry.

`trading/intelligence.py` reads ONE chart. That is the right core — it is
testable, fast and honest — but it cannot see the tide the chart is swimming in.
This module adds the three reads that need more than one chart or more than one
bar, and each one says what it is and what it is not.

Nothing here places an order, and nothing here claims a direction on its own:

* **Higher timeframe** (`htf_read`, `confluence`) — the same layer stack run on a
  longer chart. A plan that agrees with it is "confirmed"; one that fights it is
  capped, because trading against the higher-timeframe bias is how a correct
  small read loses money.
* **Session** (`session_read`) — which wholesale session the last bar belongs to,
  and how much of the range was made in it. A plan formed in the thin late session
  is labelled as such rather than presented as equal to one formed in London.
* **Geometry backtest** (`geometry_backtest`) — the only honest backtest available
  without a forward window: take every bar in the sample as a hypothetical entry,
  project THIS plan's exact stop/target distances, and count how often price
  reached the target before the stop inside the horizon. It measures the
  *geometry*, not the signal, and it says so.

Deliberately not included: any promise that the past hit rate repeats. It is a
description of the sample, reported next to its sample size.
"""
from __future__ import annotations

import datetime as _dt

from trading.intelligence import (
    atr,
    market_structure,
    norm_candles,
    rsi,
    session_of,
)

# The ladder used to pick "the next chart up". Ordered, and only these: a
# timeframe outside it has no defined higher rung, so `higher_timeframe` returns
# "" rather than guessing.
_LADDER = ("1m", "5m", "15m", "30m", "1h", "4h", "1d")

# A higher-timeframe disagreement caps conviction at this. Chosen to match the
# fundamental-event cap in intelligence.py: both are "the trade is still
# defensible, but it is not a high-conviction one".
CAP_ON_DISAGREEMENT = "moderate"


def higher_timeframe(timeframe: str) -> str:
    """The next rung up from `timeframe`, or "" at the top of the ladder."""
    key = str(timeframe or "").strip().lower()
    if key not in _LADDER:
        return ""
    index = _LADDER.index(key)
    return _LADDER[index + 1] if index + 1 < len(_LADDER) else ""


def htf_read(candles: list[dict], *, timeframe: str = "") -> dict:
    """The same layer stack, run on a longer chart.

    Reuses `build_trade_plan` rather than reimplementing the layers, so the two
    reads can never drift apart. Only the bias is taken from it — the geometry it
    computes belongs to a different chart and must not be shown as this plan's.
    """
    from trading.intelligence import build_trade_plan

    rows = norm_candles(candles)
    if len(rows) < 30:
        return {"bias": "unknown", "conviction": "none", "score": None,
                "reason": "not enough higher-timeframe candles for a read",
                "agrees": None}
    try:
        plan = build_trade_plan("HTF", rows, title=timeframe or "")
    except Exception as exc:                                   # noqa: BLE001
        return {"bias": "unknown", "conviction": "none", "score": None,
                "reason": f"higher-timeframe read failed ({type(exc).__name__})",
                "agrees": None}
    structure = (plan.get("structure") or {}).get("reason") or "no structural read"
    return {
        "bias": plan.get("bias"),
        "conviction": plan.get("conviction"),
        "score": plan.get("score"),
        "reason": structure,
        "swings": ((plan.get("structure") or {}).get("swing_highs") or [])[-2:],
        "agrees": None,
    }


def confluence(plan: dict, htf_candles: list[dict], *, timeframe: str = "") -> dict:
    """Does the longer chart agree with this plan?

    `agrees` is None when the higher timeframe could not be read or is itself
    flat — "unknown" is a real answer and is reported as one, never as agreement.
    """
    bias = str(plan.get("bias") or "")
    read = htf_read(htf_candles, timeframe=timeframe)
    htf_bias = read.get("bias")
    out = {
        "timeframe": str(timeframe or ""),
        "bias": htf_bias,
        "conviction": read.get("conviction"),
        "score": read.get("score"),
        "reason": read.get("reason"),
        "agrees": None,
        "cap": None,
        "note": "",
    }
    if bias not in ("bullish", "bearish") or htf_bias not in ("bullish", "bearish"):
        out["note"] = "higher timeframe was flat or unread, so it neither confirms nor vetoes"
        return out
    out["agrees"] = bias == htf_bias
    if out["agrees"]:
        out["note"] = f"the {out['timeframe']} chart is also {htf_bias}"
    else:
        out["cap"] = CAP_ON_DISAGREEMENT
        out["note"] = (f"the {out['timeframe']} chart is {htf_bias} while this plan is "
                       f"{bias} — trading against the higher timeframe is a lower-edge trade")
    return out


def session_read(candles: list[dict], *, lookback: int = 24) -> dict:
    """Which session the market is in, and how the range was distributed.

    The session boundaries are the wholesale ones (UTC): Asia 00-07, London
    07-12, New York 12-16, late 16-24. They are coarse on purpose — the point is
    "is this the liquid part of the day", not a precise open time.
    """
    rows = norm_candles(candles)
    if not rows:
        return {"session": "unknown", "note": "no candles"}
    last = rows[-1]
    session = session_of(last)
    window = rows[-max(1, int(lookback)):]
    counts: dict[str, int] = {}
    for row in window:
        name = session_of(row)
        counts[name] = counts.get(name, 0) + 1
    highs = [r["high"] for r in window if r.get("high") is not None]
    lows = [r["low"] for r in window if r.get("low") is not None]
    span = (max(highs) - min(lows)) if highs and lows else 0.0
    thin = session in ("late", "asia")
    return {
        "session": session,
        "distribution": counts,
        "range_in_window": round(span, 6),
        "bars": len(window),
        "thin": thin,
        "note": (f"{session} session; {len(window)} bars in the window made "
                 f"{span:.5f} of range" + (" — thinner liquidity than London/New York"
                                            if thin else "")),
    }


def geometry_backtest(candles: list[dict], risk_reward: float, *,
                      direction: str = "bullish", horizon: int = 20,
                      stride: int = 1) -> dict:
    """How often this exact geometry would have reached target before stop.

    Every bar in the sample is taken as a hypothetical entry at its close, the
    plan's own stop and target distances are projected from it, and the next
    `horizon` bars are walked. A bar that touches both is a stop — the same
    conservative rule `trading/tracker.py` uses when it grades a real plan.

    WHAT THIS IS: a description of the geometry in this sample, which tells you
    whether the stop is tucked somewhere reachable or hanging out in space.
    WHAT THIS IS NOT: a hit rate for the signal. It counts setups the plan would
    never have taken, so it must never be quoted as "this call wins X% of the
    time".
    """
    rows = norm_candles(candles)
    rr = float(risk_reward or 2.0)
    # Zero samples is "this could not be measured", never "0% success". The
    # report prints a rate for any non-empty sample, so a rate is only ever
    # computed from observations that exist.
    if len(rows) < 40:
        return {"samples": 0, "target_first": 0, "stop_first": 0, "undecided": 0,
                "rate": None, "horizon": horizon,
                "note": "no sample could be taken — fewer than 40 usable candles"}
    volatility = atr(rows, 14)
    if not volatility or volatility <= 0:
        return {"samples": 0, "target_first": 0, "stop_first": 0, "undecided": 0,
                "rate": None, "horizon": horizon,
                "note": "no sample could be taken — ATR is zero, so the stop "
                        "distance would be zero"}

    # Distances come from ATR so the backtest is about SHAPE, not about this
    # plan's particular stop: every hypothetical entry gets the same risk.
    stop_distance = volatility * 1.5
    target_distance = stop_distance * max(0.5, min(5.0, rr))

    wins = losses = undecided = samples = 0
    for i in range(20, len(rows) - horizon, max(1, int(stride))):
        entry = rows[i]["close"]
        stop = entry - stop_distance if direction == "bullish" else entry + stop_distance
        target = entry + target_distance if direction == "bullish" else entry - target_distance
        outcome = None
        for j in range(i + 1, min(i + 1 + horizon, len(rows))):
            high, low = rows[j]["high"], rows[j]["low"]
            if direction == "bullish":
                hit_stop, hit_target = low <= stop, high >= target
            else:
                hit_stop, hit_target = high >= stop, low <= target
            if hit_stop:
                outcome = "stop"
                break
            if hit_target:
                outcome = "target"
                break
        samples += 1
        if outcome == "target":
            wins += 1
        elif outcome == "stop":
            losses += 1
        else:
            undecided += 1
    decided = wins + losses
    return {
        "samples": samples,
        "target_first": wins,
        "stop_first": losses,
        "undecided": undecided,
        "rate": round(wins / decided, 3) if decided else None,
        "horizon": horizon,
        "stop_atr": 1.5,
        "note": ("share of hypothetical entries that reached the target before the stop "
                 "inside the horizon — a description of the geometry, NOT a hit rate "
                 "for this signal"),
    }


def describe_confluence(read: dict) -> str:
    """One honest line for the report."""
    if not read:
        return ""
    tf = read.get("timeframe") or "?"
    if read.get("agrees") is None:
        # Never print a Python None where a bias belongs.
        bias = read.get("bias")
        state = "unread" if not bias else f"{bias} (no directional edge)"
        return f"Higher timeframe ({tf}): {state} — {read.get('note') or 'unread'}."
    if read.get("agrees"):
        return (f"Higher timeframe ({tf}): {read.get('bias')} — "
                f"agrees with this plan. {read.get('reason')}.")
    return (f"Higher timeframe ({tf}): {read.get('bias')} — "
            f"DISAGREES with this plan. {read.get('note')}.")
