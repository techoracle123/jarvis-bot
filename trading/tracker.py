"""Prediction tracking: write a plan down, then grade what price actually did.

Why this exists
---------------
A forecast nobody checks is a story. The user asked for the analysis to
*predict and track*, so every plan the assistant produces is recorded here,
with the evidence it rested on, and later compared against the price that
actually followed.

Grading is mechanical and deliberately dull. It does not re-optimise anything,
does not average away a failure, and reports the hit rate out of however many
predictions have actually resolved — including the ones that went nowhere. A
plan that never reached its target or stop is recorded as a "no trade", not
silently dropped.

Storage
-------
`config/trading_predictions.json`. The directory is gitignored. Nothing here
sends data anywhere; the file is only ever written by the local assistant.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path

_LOCK = threading.RLock()
_PATH: Path | None = None
_MISSING = object()


def _store_path() -> Path:
    global _PATH
    if _PATH is None:
        override = os.environ.get("JARVIS_PREDICTION_STORE")
        _PATH = Path(override).expanduser() if override else Path("config/trading_predictions.json")
    return _PATH


def _read_all() -> dict[str, list[dict]]:
    path = _store_path()
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and isinstance(data.get("plans"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"plans": []}


def _write_all(data: dict) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
    temporary.replace(path)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _number(value) -> float | None:
    """A finite float, or None. NaN and infinity are not prices."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _price(candle: dict | None) -> float | None:
    if not candle:
        return None
    try:
        return float(candle["close"])
    except (KeyError, TypeError, ValueError):
        return None


def _candle_time(candle: dict | None) -> int | None:
    """A candle's epoch, from whichever key the feed used."""
    if not candle:
        return None
    for key in ("time", "epoch", "close_time"):
        value = _number(candle.get(key))
        if value is not None:
            return int(value)
    return None


def record_plan(plan: dict, *, status: str = "open") -> dict | None:
    """Append a trade plan to the tracker. Returns the stored record.

    A plan with no directional edge is NOT recorded. "No trade, the layers
    disagree" is a valid answer but it is not a prediction: entry, stop and
    target are all None, so it can never be graded, and it would sit in the
    store as an open plan forever — inflating the open count and making the
    hit rate look like it had outcomes it did not.
    """
    if not isinstance(plan, dict) or not plan.get("symbol"):
        return None
    if not has_geometry(plan):
        return None
    with _LOCK:
        data = _read_all()
        if len(data["plans"]) >= 200:
            # Keep the newest 200; the file is a review aid, not an archive.
            data["plans"] = data["plans"][-200:]
        record = {
            "id": f"{plan['symbol']}-{_utc_now()}-{len(data['plans'])}",
            "symbol": plan["symbol"],
            "recorded_at": _utc_now(),
            # The epoch of the last candle the plan was built from. Grading walks
            # only bars AFTER it: without this the grader started at bar zero of
            # whatever history the refresh supplied, so a plan formed at the top
            # of a rising market was "stopped out" by candles from before the
            # call was ever made.
            "planned_at": plan.get("planned_at"),
            "status": status,
            "bias": plan.get("bias"),
            "conviction": plan.get("conviction"),
            "score": plan.get("score"),
            "entry": plan.get("entry"),
            "stop": plan.get("stop"),
            "target": plan.get("target"),
            "risk_reward": plan.get("risk_reward"),
            "reasons": list(plan.get("reasons") or []),
            "warnings": list(plan.get("warnings") or []),
            "structure": (plan.get("structure") or {}).get("reason"),
            "sentiment": ((plan.get("sentiment") or {}).get("label")
                          if isinstance(plan.get("sentiment"), dict) else None),
            "resolved_at": None,
            "result": None,
        }
        data["plans"].append(record)
        _write_all(data)
        return dict(record)


def canon_symbol(symbol) -> str:
    """Compare instruments by their plain code, not the feed's prefix.

    Deriv returns `frxEURUSD` for a plan that was requested as `EURUSD`, so the
    tracker stores one form while a refresh supplies the other. Without this the
    lookup missed, every recorded plan stayed open forever, and the hit rate was
    silently always zero.
    """
    text = re.sub(r"[^A-Z0-9]", "", str(symbol or "").upper())
    return text[3:] if text.startswith("FRX") else text


def _same_number(left, right) -> bool:
    """Compare two price levels that were both rounded to the feed's pip size."""
    try:
        return math.isclose(float(left), float(right), rel_tol=1e-6, abs_tol=1e-9)
    except (TypeError, ValueError):
        return False


def has_geometry(plan: dict) -> bool:
    """True when a plan has the three numbers a verdict can be graded against."""
    return all(isinstance(plan.get(key), (int, float))
               and not isinstance(plan.get(key), bool)
               and math.isfinite(float(plan.get(key)))
               for key in ("entry", "stop", "target"))


def has_open(plan: dict) -> bool:
    """True when an equivalent plan is already being tracked.

    A scan refreshes every few minutes. Without this, the same directional read
    would be appended again on every refresh and the hit rate would be measured
    out of duplicates of one call.
    """
    if not has_geometry(plan):
        return False
    entry, stop, target = plan["entry"], plan["stop"], plan["target"]
    with _LOCK:
        for record in _read_all()["plans"]:
            if record.get("status") != "open":
                continue
            if (canon_symbol(record.get("symbol")) != canon_symbol(plan.get("symbol"))
                    or record.get("bias") != plan.get("bias")):
                continue
            if (_same_number(record.get("entry"), entry)
                    and _same_number(record.get("stop"), stop)
                    and _same_number(record.get("target"), target)):
                return True
    return False


def record_new(plan: dict, *, status: str = "open") -> dict | None:
    """Record a plan only if the tracker is not already holding it open."""
    return None if has_open(plan) else record_plan(plan, status=status)


def _resolve(record: dict, candles: list[dict]) -> dict:
    """Grade one plan against the price path that followed it.

    A record with no usable geometry is marked `invalid`, not left open: an open
    plan with no levels can never be resolved, and it would sit in the store
    forever distorting the open count and the hit rate.
    """
    entry = record.get("entry")
    stop = record.get("stop")
    target = record.get("target")
    if not all(_number(v) is not None for v in (entry, stop, target)):
        return {"status": "invalid", "result": "no usable geometry"}

    # Only the path AFTER the plan existed. `market_plan_status` refreshes with
    # the last 300 bars, so without this cut a plan formed on the final bar of
    # that window would be graded against the whole 300 bars of its own past —
    # and a bullish call on a rising chart would be marked stopped out by the
    # dip at the start of the window. Records written before the epoch was
    # stored have no cut, which is the honest fallback: no time, no cut.
    planned_at = _number(record.get("planned_at"))
    usable = [c for c in candles if _price(c) is not None]
    if planned_at is not None:
        usable = [c for c in usable
                  if (_candle_time(c) or 0) > int(planned_at)]
    if not usable:
        return {"status": "open", "result": None}

    bias = record.get("bias")
    prices = [_price(c) for c in usable]
    # Whichever level price reached FIRST decides the outcome. Checking
    # `any(target)` before `any(stop)` graded a path that stopped out early and
    # later rallied to the target as a win, because both conditions were true —
    # which inflates the hit rate of every plan and makes the tracker's only
    # honest number a lie. Real execution is sequential.
    #
    # Within one bar the high/low are used when the feed supplies them: a candle
    # can trade through the stop and close back above the target, and the stop
    # is the level actually filled. Where only a close exists, the close is the
    # whole truth available.
    outcome = None
    for candle in usable:
        price = _price(candle)
        high = _number(candle.get("high"))
        low = _number(candle.get("low"))
        if bias == "bullish":
            touched_stop = (low if low is not None else price) <= stop
            touched_target = (high if high is not None else price) >= target
        elif bias == "bearish":
            touched_stop = (high if high is not None else price) >= stop
            touched_target = (low if low is not None else price) <= target
        else:
            break
        if touched_stop:
            outcome = "stop hit"      # conservative: the stop filled first
            break
        if touched_target:
            outcome = "target hit"
            break

    if outcome is None:
        return {"status": "open", "result": None}

    risk = abs(entry - stop)
    reward = abs(target - entry)
    realised = reward if outcome == "target hit" else -risk
    return {
        "status": "resolved",
        "result": outcome,
        "outcome": outcome,
        "realised_risk_units": round(realised, 6),
        "resolved_at": _utc_now(),
        "bars_checked": len(prices),
        "last_price": round(prices[-1], 6),
        "max_favourable": round(max(prices) - entry if bias == "bullish" else entry - min(prices), 6),
        "max_adverse": round(entry - min(prices) if bias == "bullish" else max(prices) - entry, 6),
    }


def update_tracked(candles_by_symbol: dict[str, list[dict]] | None = None,
                   *, limit: int = 40) -> dict[str, list[dict]]:
    """Re-grade open plans using the supplied candle history.

    `candles_by_symbol` maps a symbol to its recent completed candles. Plans
    whose symbol is not supplied stay open — no price means no verdict.
    """
    supplied = {canon_symbol(k): v for k, v in (candles_by_symbol or {}).items() if v}
    with _LOCK:
        data = _read_all()
        updated = 0
        for record in data["plans"][-limit:]:
            if record.get("status") != "open":
                continue
            candles = supplied.get(canon_symbol(record.get("symbol")))
            verdict = _resolve(record, candles or [])
            if verdict["status"] == "open":
                continue
            record.update({k: v for k, v in verdict.items() if v is not None})
            record["status"] = verdict["status"]
            updated += 1
        if updated:
            _write_all(data)
    return {"updated": updated, "plans": data["plans"]}


def summary(*, limit: int = 200) -> dict:
    """Hit rate over resolved plans — reported as a count, never a promise."""
    with _LOCK:
        data = _read_all()
        plans = data["plans"][-limit:]
    resolved = [p for p in plans if p.get("status") == "resolved" and p.get("outcome")]
    hits = [p for p in resolved if p.get("outcome") == "target hit"]
    misses = [p for p in resolved if p.get("outcome") == "stop hit"]
    open_plans = [p for p in plans if p.get("status") == "open"]
    units = sum(p.get("realised_risk_units") or 0.0 for p in resolved)
    return {
        "total": len(plans),
        "resolved": len(resolved),
        "open": len(open_plans),
        "targets_hit": len(hits),
        "stops_hit": len(misses),
        "hit_rate": round(len(hits) / len(resolved), 3) if resolved else None,
        "net_risk_units": round(units, 4),
        "plans": plans,
    }


def analytics(*, limit: int = 200) -> dict:
    """Expectancy and shape, not just a hit count.

    A hit rate alone is uninterpretable: 40% of 3:1 is excellent and 40% of
    1:0.5 is ruin. Expectancy in risk units is the number that decides, and the
    win/loss averages show whether the hits are the ones the plan asked for.
    """
    with _LOCK:
        plans = _read_all()["plans"][-limit:]
    resolved = [p for p in plans if p.get("status") == "resolved" and p.get("outcome")]
    wins = [p for p in resolved if p.get("outcome") == "target hit"]
    losses = [p for p in resolved if p.get("outcome") == "stop hit"]

    def _units(items):
        return [float(p.get("realised_risk_units") or 0.0) for p in items]

    win_units, loss_units = _units(wins), _units(losses)
    gross_win = sum(win_units)
    gross_loss = abs(sum(loss_units))
    # Streaks over the RECORD ORDER, oldest first, so the run the user remembers
    # is the one reported.
    ordered = [p for p in plans if p.get("status") == "resolved" and p.get("outcome")]
    best_win_streak = current_win = 0
    worst_loss_streak = current_loss = 0
    for plan in ordered:
        if plan.get("outcome") == "target hit":
            current_win += 1
            current_loss = 0
            best_win_streak = max(best_win_streak, current_win)
        else:
            current_loss += 1
            current_win = 0
            worst_loss_streak = max(worst_loss_streak, current_loss)

    by_symbol: dict[str, dict] = {}
    for plan in resolved:
        key = canon_symbol(plan.get("symbol"))
        row = by_symbol.setdefault(key, {"symbol": key, "resolved": 0, "targets_hit": 0,
                                         "stops_hit": 0, "net_risk_units": 0.0})
        row["resolved"] += 1
        row["targets_hit"] += 1 if plan.get("outcome") == "target hit" else 0
        row["stops_hit"] += 1 if plan.get("outcome") == "stop hit" else 0
        row["net_risk_units"] += float(plan.get("realised_risk_units") or 0.0)
    for row in by_symbol.values():
        row["net_risk_units"] = round(row["net_risk_units"], 4)
        row["hit_rate"] = round(row["targets_hit"] / row["resolved"], 3) if row["resolved"] else None

    net = sum(win_units) + sum(loss_units)
    return {
        "resolved": len(resolved),
        "targets_hit": len(wins),
        "stops_hit": len(losses),
        "expectancy": round(net / len(resolved), 4) if resolved else None,
        "avg_win_risk_units": round(gross_win / len(wins), 4) if wins else None,
        "avg_loss_risk_units": round(sum(loss_units) / len(losses), 4) if losses else None,
        "profit_factor": round(gross_win / gross_loss, 3) if gross_loss else None,
        "best_win_streak": best_win_streak,
        "worst_loss_streak": worst_loss_streak,
        "by_symbol": sorted(by_symbol.values(), key=lambda r: r["net_risk_units"], reverse=True),
    }


def format_analytics() -> str:
    """The expectancy block, with its sample size attached."""
    out = analytics()
    if not out["resolved"]:
        return ("No resolved prediction yet, so there is no expectancy to report. "
                "A expectancy from zero trades is not a number.")
    lines = [
        f"EXPECTANCY — {out['resolved']} resolved predictions",
        f"Expectancy {out['expectancy']:+} risk units per plan.",
    ]
    # Either side can be absent: a sample of only winners is not a licence to
    # print a phantom average loss, and a run of only losers must not crash.
    win, loss = out["avg_win_risk_units"], out["avg_loss_risk_units"]
    parts = []
    if win is not None:
        parts.append(f"average win {win:+} risk units")
    if loss is not None:
        parts.append(f"average loss {loss:+} risk units")
    if parts:
        lines.append(f"Average: {' · '.join(parts)}.")
        if loss is None:
            lines.append("Average loss: none in this sample.")
    if out["profit_factor"] is not None:
        lines.append(f"Profit factor {out['profit_factor']} (gross wins ÷ gross losses).")
    else:
        lines.append("Profit factor: no losing plan yet, so it is undefined rather than infinite.")
    lines.append(f"Longest winning run {out['best_win_streak']} · longest losing run "
                 f"{out['worst_loss_streak']}.")
    if out["by_symbol"]:
        lines.append("")
        lines.append("BY INSTRUMENT:")
        for row in out["by_symbol"][:6]:
            rate = f"{row['hit_rate'] * 100:.0f}%" if row["hit_rate"] is not None else "n/a"
            lines.append(f"  {row['symbol']}: {row['resolved']} resolved · {rate} · "
                         f"{row['net_risk_units']:+} units")
    lines.append("")
    lines.append("Expectancy over a handful of trades is noise. It becomes a fact "
                 "only as the sample grows, and it never predicts the next trade.")
    return "\n".join(lines)


def format_summary() -> str:
    """A compact, honest spoken-and-shown report of the tracker."""
    out = summary()
    if not out["resolved"]:
        return (f"{out['open']} prediction(s) are still open and none have resolved yet. "
                "No hit rate can be quoted from zero outcomes.")
    rate = f"{out['hit_rate'] * 100:.0f}%" if out["hit_rate"] is not None else "n/a"
    lines = [
        f"PREDICTION TRACKER — {out['resolved']} resolved · {out['open']} still open",
        f"Targets hit {out['targets_hit']} · stops hit {out['stops_hit']} · hit rate {rate}",
        f"Net result {out['net_risk_units']:+} risk units (1 unit = the risk taken per plan).",
        "",
    ]
    recent = out["plans"][-8:]
    for plan in recent:
        if plan.get("status") == "open":
            lines.append(f"  {plan['symbol']} {plan['bias']} — open (target {plan.get('target')}, stop {plan.get('stop')})")
        else:
            lines.append(f"  {plan['symbol']} {plan['bias']} — {plan.get('outcome')} "
                         f"({plan.get('realised_risk_units', 0):+} units)")
    lines.append("This counts what happened. It is not evidence that the method will repeat it.")
    return "\n".join(lines)


def clear() -> int:
    """Delete every stored prediction. Used by the reset command."""
    with _LOCK:
        data = _read_all()
        count = len(data["plans"])
        _write_all({"plans": []})
    return count
