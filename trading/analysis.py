"""Transparent chart summaries, conditional scenarios, and experimental projections.

The forecast is a deterministic recent-price extrapolation with a rolling
historical audit, not a calibrated probability or trading instruction. A
language model can narrate this structured result but must not invent targets
or claim certainty.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import mean
from typing import Any

from trading.forecast import detect_patterns, price_projection, train_quant_model


@dataclass(frozen=True)
class Scenario:
    bias: str
    condition: str
    target: float | None
    invalidation: float | None
    basis: str


def _sma(values: list[float], period: int) -> float | None:
    return mean(values[-period:]) if len(values) >= period else None


def _rsi(values: list[float], period: int = 14) -> float | None:
    """Wilder RSI, seeded from the first period of close-to-close changes."""
    if len(values) <= period:
        return None
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    avg_gain = sum(max(change, 0.0) for change in changes[:period]) / period
    avg_loss = sum(max(-change, 0.0) for change in changes[:period]) / period
    for change in changes[period:]:
        avg_gain = (avg_gain * (period - 1) + max(change, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-change, 0.0)) / period
    if avg_loss == 0:
        return 100.0 if avg_gain else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(candles: list[dict], period: int = 14) -> float | None:
    """Wilder ATR from true ranges, seeded with a simple mean."""
    if len(candles) <= period:
        return None
    ranges = []
    for previous, current in zip(candles[:-1], candles[1:]):
        ranges.append(max(
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"]),
        ))
    if len(ranges) < period:
        return None
    atr = mean(ranges[:period])
    for true_range in ranges[period:]:
        atr = (atr * (period - 1) + true_range) / period
    return atr


def _swings(candles: list[dict], radius: int = 2) -> tuple[list[float], list[float]]:
    highs, lows = [], []
    for i in range(radius, len(candles) - radius):
        high = candles[i]["high"]
        low = candles[i]["low"]
        if all(high >= candles[j]["high"] for j in range(i - radius, i + radius + 1) if j != i):
            highs.append(high)
        if all(low <= candles[j]["low"] for j in range(i - radius, i + radius + 1) if j != i):
            lows.append(low)
    return highs, lows


def _nearest_above(values: list[float], price: float) -> float | None:
    candidates = [value for value in values if value > price]
    return min(candidates) if candidates else None


def _nearest_below(values: list[float], price: float) -> float | None:
    candidates = [value for value in values if value < price]
    return max(candidates) if candidates else None


def _fmt(value: float | None, digits: int) -> str:
    return "not available" if value is None else f"{value:.{digits}f}"


def _time(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def analyze(market: dict[str, Any], *, include_quant_model: bool = False) -> dict[str, Any]:
    candles = list(market.get("candles") or [])
    if not candles:
        raise ValueError("There are no candles to analyze.")
    received_epoch = float(market.get("received_epoch") or 0)
    granularity = int(market.get("granularity") or 0)
    forming = bool(
        granularity and received_epoch
        and int(candles[-1]["epoch"]) + granularity > received_epoch
    )
    complete_candles = candles[:-1] if forming and len(candles) > 1 else candles
    if len(complete_candles) < 3:
        raise ValueError("There are too few completed candles to analyze reliably.")
    quote = market.get("quote") or {}
    quote_epoch = int(quote.get("epoch") or 0)
    quote_age = max(0.0, received_epoch - quote_epoch) if received_epoch and quote_epoch else None
    quote_pip_size = int(quote.get("pip_size") or 0)
    symbol_text = str(market.get("symbol", "")).upper()
    digits = quote_pip_size or (3 if "JPY" in symbol_text else (5 if any(pair in symbol_text for pair in ("EUR", "GBP", "AUD", "NZD")) else 4))
    quote_fresh = quote_age is not None and quote_age <= 120
    closes = [float(c["close"]) for c in complete_candles]
    highs, lows = _swings(complete_candles[-120:])
    price = closes[-1]
    sma20, sma50 = _sma(closes, 20), _sma(closes, 50)
    atr14, rsi14 = _atr(complete_candles, 14), _rsi(closes, 14)

    if sma20 is not None and sma50 is not None and price > sma20 > sma50:
        bias = "bullish structure"
        target = _nearest_above(highs, price)
        target_basis = "nearest detected swing high above the latest close"
        invalidation = _nearest_below(lows, price)
        invalidation_basis = "nearest detected swing low below the latest close"
        if target is None and atr14 is not None:
            target = price + 1.5 * atr14
            target_basis = "1.5 × ATR above the latest close (fallback estimate)"
        if invalidation is None and atr14 is not None:
            invalidation = price - atr14
            invalidation_basis = "1 × ATR below the latest close (fallback estimate)"
        condition = f"Price remains above the 20-period average ({sma20:.6g}) and the latest swing support."
    elif sma20 is not None and sma50 is not None and price < sma20 < sma50:
        bias = "bearish structure"
        target = _nearest_below(lows, price)
        target_basis = "nearest detected swing low below the latest close"
        invalidation = _nearest_above(highs, price)
        invalidation_basis = "nearest detected swing high above the latest close"
        if target is None and atr14 is not None:
            target = price - 1.5 * atr14
            target_basis = "1.5 × ATR below the latest close (fallback estimate)"
        if invalidation is None and atr14 is not None:
            invalidation = price + atr14
            invalidation_basis = "1 × ATR above the latest close (fallback estimate)"
        condition = f"Price remains below the 20-period average ({sma20:.6g}) and the latest swing resistance."
    else:
        bias = "mixed / range-bound or insufficient trend evidence"
        target = invalidation = None
        target_basis = invalidation_basis = "No directional scenario is emitted when the averages do not align."
        condition = "Wait for clearer structure; the 20- and 50-period averages do not confirm a directional alignment."

    latest = complete_candles[-1]
    patterns = detect_patterns(complete_candles)
    has_pattern = not any(item.startswith(("No supported", "Insufficient")) for item in patterns)
    scenario = None
    if bias != "mixed / range-bound or insufficient trend evidence" and quote_fresh:
        scenario = Scenario(bias, condition, target, invalidation,
                            f"Target: {target_basis}; invalidation: {invalidation_basis}.")
    scenario_note = (
        "No forward target/invalidation emitted because the current quote is stale or its timestamp is unavailable."
        if not quote_fresh else
        "No target or invalidation emitted because the technical trend evidence is mixed or insufficient."
        if scenario is None else ""
    )
    result = {
        "instrument": market.get("display_name") or market.get("symbol") or "Unknown",
        "symbol": market.get("symbol") or "",
        "timeframe": market.get("timeframe") or "",
        "source": market.get("source") or "Unknown source",
        "received_epoch": market.get("received_epoch"),
        "last_candle_epoch": int(latest["epoch"]),
        "last_candle_utc": _time(int(latest["epoch"])),
        "latest_close": price,
        "current_quote": quote.get("quote"),
        "quote_epoch": quote_epoch,
        "quote_age_seconds": quote_age,
        "quote_fresh": quote_fresh,
        "forming_candle_excluded": forming,
        "candle_count": len(complete_candles),
        "sma20": sma20,
        "sma50": sma50,
        "rsi14": rsi14,
        "atr14": atr14,
        "nearest_resistance": _nearest_above(highs, price),
        "nearest_support": _nearest_below(lows, price),
        "technical_bias": bias,
        "scenario": scenario,
        "scenario_note": scenario_note,
        "candles": candles,
        "patterns": patterns,
        "pattern_marker_epoch": int(latest["epoch"]) if has_pattern else None,
        "forecast": price_projection(complete_candles),
        **({"quant_model": train_quant_model(complete_candles)} if include_quant_model else {}),
        "digits": digits,
        "scope_note": (
            "Experimental recent-price projections and conditional technical scenarios are uncertain research aids, "
            "not calibrated probabilities, personalized financial advice, or trade instructions. "
            "The ATR envelope is not a confidence interval."
        ),
        "macro_note": "Macro and official-news context is supplied separately when available; it is not blended into the technical indicator calculations.",
        "orderflow_note": (
            "This public candle feed contains no consolidated order book or market-wide Forex order flow. "
            "No order-flow conclusion is made."
        ),
        "target_basis": target_basis,
        "invalidation_basis": invalidation_basis,
    }
    return result


def format_report(result: dict[str, Any]) -> str:
    digits = int(result.get("digits", 5))
    lines = [
        f"{result['instrument']} · {result['timeframe']} · {result['source']}",
        f"Latest candle: {result['last_candle_utc']} · {result['candle_count']} candles analyzed",
        f"Last completed candle close: {_fmt(result['latest_close'], digits)}",
        (f"Current Deriv quote: {_fmt(result.get('current_quote'), digits)} · "
         f"quote time {_time(int(result['quote_epoch'])) if result.get('quote_epoch') else 'not supplied'} · "
         f"age {result['quote_age_seconds']:.0f}s" + (" (fresh)" if result.get("quote_fresh") else " (STALE — do not treat as live)"))
        if result.get("current_quote") is not None and result.get("quote_age_seconds") is not None
        else (f"Current Deriv quote: {_fmt(result.get('current_quote'), digits)} · timestamp unavailable; freshness cannot be verified."
              if result.get("current_quote") is not None else "Current quote: not available."),
        ("The still-forming candle was excluded from indicator/scenario calculations."
         if result.get("forming_candle_excluded") else "The last returned candle is treated as complete."),
        "",
        f"Technical read: {result.get('technical_bias', 'not available')}.",
        f"SMA 20: {_fmt(result.get('sma20'), digits)} · SMA 50: {_fmt(result.get('sma50'), digits)} · "
        f"RSI 14: {_fmt(result.get('rsi14'), 1)} · ATR 14: {_fmt(result.get('atr14'), digits)}",
    ]
    patterns = result.get("patterns") or []
    lines.extend(["", "Pattern scan (completed candles; descriptive, not predictive):"])
    lines.extend(f"• {pattern}" for pattern in patterns[:4])
    forecast = result.get("forecast") or {}
    if forecast.get("available"):
        horizon = forecast["horizon_bars"]
        lines.append("")
        lines.append(f"Experimental {horizon}-bar projection: {_fmt(forecast.get('point_estimate'), digits)} "
                     f"({forecast.get('method')}; not a reliable promise or trade signal).")
        if forecast.get("range_low") is not None and forecast.get("range_high") is not None:
            lines.append(f"ATR-scaled scenario envelope: {_fmt(forecast['range_low'], digits)}–"
                         f"{_fmt(forecast['range_high'], digits)}; this is not a confidence interval.")
        if forecast.get("validation_origins"):
            lines.append(f"Rolling historical audit: {forecast['validation_origins']} origins · "
                         f"directional hit rate {_fmt(forecast.get('directional_hit_rate_pct'), 1)}% · "
                         f"model MAE {_fmt(forecast.get('model_mae_pct'), 3)}% vs naive last-price MAE "
                         f"{_fmt(forecast.get('naive_mae_pct'), 3)}%. "
                         f"{'Beat' if forecast.get('beats_naive_in_sample') else 'Did not beat'} the naive baseline "
                         "in this historical sample; this does not forecast future performance.")
    else:
        lines.append(f"Experimental projection unavailable: {forecast.get('note', 'insufficient data')}.")
    model = result.get("quant_model") or {}
    if model.get("available"):
        lines.append("")
        lines.append(f"Historical quant model: {model['model']} trained on {model['fit_origins']} origins "
                     f"({model['training_origins']} labelled origins available); predicts whether close is higher "
                     f"after {model['horizon_bars']} bars.")
        lines.append(f"Current uncalibrated up-score: {_fmt(model.get('up_score_pct'), 1)}% — a model score, "
                     "not a real-world probability.")
        lines.append(f"Chronological holdout: {model['test_origins']} samples · accuracy "
                     f"{_fmt(model.get('test_accuracy_pct'), 1)}% · majority baseline "
                     f"{_fmt(model.get('test_majority_baseline_pct'), 1)}% · 3-bar momentum baseline "
                     f"{_fmt(model.get('test_momentum_baseline_pct'), 1)}% · Brier score "
                     f"{_fmt(model.get('test_brier_score'), 3)}. No random shuffling; split-boundary labels were purged.")
        weights = model.get("standardized_feature_weights") or {}
        if weights:
            leading = sorted(weights.items(), key=lambda pair: abs(pair[1]), reverse=True)[:3]
            lines.append("Largest standardized model weights: " + " · ".join(
                f"{name} {value:+.3f}" for name, value in leading) + "; associations are not causal evidence.")
        lines.append(model.get("note", ""))
    elif model:
        lines.append(f"Historical quant model unavailable: {model.get('note', 'insufficient candles')}.")
    scenario = result.get("scenario")
    if scenario:
        lines.extend([
            f"Conditional scenario: {scenario.bias} only while this condition holds: {scenario.condition}",
            f"Potential target zone: {_fmt(scenario.target, digits)} ({result.get('target_basis')}).",
            f"Invalidation level: {_fmt(scenario.invalidation, digits)} ({result.get('invalidation_basis')}).",
        ])
    else:
        lines.append(result.get("scenario_note") or "No forward target or invalidation level emitted.")
    lines.extend([
        "",
        result["macro_note"],
        result["orderflow_note"],
        result["scope_note"],
    ])
    return "\n".join(lines)
