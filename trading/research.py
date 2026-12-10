"""Deterministic market diagnostics and backtest robustness helpers.

Every metric is descriptive. Correlation and lead/lag output is exploratory,
not causal or predictive. Research-card files are per-user runtime data.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trading.backtest import backtest


def quality_report(candles: list[dict], granularity: int) -> dict:
    epochs = [int(row.get("epoch") or 0) for row in candles]
    duplicates = sum(1 for a, b in zip(epochs, epochs[1:]) if a == b)
    backwards = sum(1 for a, b in zip(epochs, epochs[1:]) if b < a)
    gaps = []
    if granularity > 0:
        gaps = [max(0, round((b - a) / granularity) - 1)
                for a, b in zip(epochs, epochs[1:]) if b > a + granularity]
    missing = sum(gaps)
    return {
        "candle_count": len(candles),
        "duplicate_timestamps": duplicates,
        "backwards_timestamps": backwards,
        "gap_count": sum(value > 0 for value in gaps),
        "estimated_missing_candles": missing,
        "coverage_pct": (max(0.0, len(candles) / (len(candles) + missing) * 100.0)
                         if candles else 0.0),
        "ok": bool(candles) and duplicates == 0 and backwards == 0 and missing == 0,
        "note": "Time gaps can include normal market closures; inspect source/session schedules before treating them as missing feed data.",
    }


def _returns(candles: list[dict]) -> list[float]:
    closes = [float(row["close"]) for row in candles]
    return [b / a - 1.0 for a, b in zip(closes, closes[1:]) if a > 0]


def _corr(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 3:
        return None
    mean_l, mean_r = statistics.fmean(left), statistics.fmean(right)
    dev_l = [v - mean_l for v in left]
    dev_r = [v - mean_r for v in right]
    den = math.sqrt(sum(v * v for v in dev_l) * sum(v * v for v in dev_r))
    return sum(a * b for a, b in zip(dev_l, dev_r)) / den if den else None


def market_profile(candles: list[dict]) -> dict:
    """Trend regime, relative volatility, and compact synthetic behavior stats."""
    closes = [float(row["close"]) for row in candles]
    returns = _returns(candles)
    if len(closes) < 55 or len(returns) < 30:
        return {"regime": "insufficient history", "volatility": "unknown",
                "realized_vol_pct": None, "lag1_autocorrelation": None,
                "jump_count": 0, "median_abs_return_pct": None}
    sma20, sma50, latest = statistics.fmean(closes[-20:]), statistics.fmean(closes[-50:]), closes[-1]
    if latest > sma20 > sma50:
        regime = "uptrend structure"
    elif latest < sma20 < sma50:
        regime = "downtrend structure"
    else:
        regime = "mixed/range structure"
    recent = returns[-20:]
    baseline = returns[-100:-20] if len(returns) >= 100 else returns[:-20]
    recent_vol = statistics.pstdev(recent) if len(recent) > 1 else 0.0
    baseline_vol = statistics.pstdev(baseline) if len(baseline) > 1 else recent_vol
    vol_ratio = recent_vol / baseline_vol if baseline_vol else None
    vol_label = ("unknown" if vol_ratio is None else "elevated" if vol_ratio >= 1.5
                 else "compressed" if vol_ratio <= .67 else "near baseline")
    lag = _corr(returns[1:], returns[:-1]) if len(returns) > 4 else None
    abs_returns = [abs(v) for v in returns]
    med = statistics.median(abs_returns) if abs_returns else 0.0
    jumps = sum(v > 4 * med for v in abs_returns) if med > 0 else 0
    return {"regime": regime, "volatility": vol_label, "realized_vol_pct": recent_vol * 100.0,
            "volatility_ratio": vol_ratio, "lag1_autocorrelation": lag, "jump_count": jumps,
            "median_abs_return_pct": med * 100.0}


def cross_market_report(series: dict[str, list[dict]], minimum_samples: int = 30) -> dict:
    """Return contemporaneous and next-aligned-sample lead/lag correlations."""
    aligned: dict[str, dict[int, float]] = {}
    for symbol, candles in series.items():
        ordered = sorted(candles, key=lambda row: int(row.get("epoch") or 0))
        aligned[symbol] = {}
        for prior, current in zip(ordered, ordered[1:]):
            a, b = float(prior["close"]), float(current["close"])
            if a > 0 and b > 0:
                aligned[symbol][int(current.get("epoch") or 0)] = b / a - 1.0
    names = sorted(aligned)
    pairs = []
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            common = sorted(set(aligned[left]) & set(aligned[right]))
            if len(common) < minimum_samples:
                continue
            lvals = [aligned[left][t] for t in common]
            rvals = [aligned[right][t] for t in common]
            pairs.append({"left": left, "right": right, "samples": len(common),
                          "correlation": _corr(lvals, rvals),
                          "left_leads_right": _corr(lvals[:-1], rvals[1:]),
                          "right_leads_left": _corr(rvals[:-1], lvals[1:])})
    pairs.sort(key=lambda item: abs(item["correlation"] or 0), reverse=True)
    return {"pairs": pairs[:12], "tested_pairs": len(pairs),
            "note": "Historical associations only, aligned by candle epoch; lead/lag is not causal evidence or a forecast."}


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * percentile
    lo, hi = math.floor(index), math.ceil(index)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - index) + ordered[hi] * (index - lo)


def monte_carlo(trades: list[dict], seed_text: str, simulations: int = 1000) -> dict:
    returns = [float(trade["return_pct"]) / 100.0 for trade in trades]
    if len(returns) < 2:
        return {"simulations": 0, "trades": len(returns), "p05_return_pct": None,
                "median_return_pct": None, "p95_return_pct": None, "p95_drawdown_pct": None,
                "note": "At least two completed trades are needed for a resampling view."}
    seed = int.from_bytes(hashlib.sha256(seed_text.encode("utf-8")).digest()[:8], "big")
    rng = random.Random(seed)
    count = max(100, min(5000, int(simulations)))
    finals, drawdowns = [], []
    for _ in range(count):
        equity = peak = 1.0
        max_dd = 0.0
        for _trade in returns:
            equity *= max(0.0, 1.0 + rng.choice(returns))
            peak = max(peak, equity)
            max_dd = max(max_dd, (peak - equity) / peak if peak else 1.0)
        finals.append((equity - 1.0) * 100.0)
        drawdowns.append(max_dd * 100.0)
    return {"simulations": count, "trades": len(returns),
            "p05_return_pct": _percentile(finals, .05),
            "median_return_pct": _percentile(finals, .50),
            "p95_return_pct": _percentile(finals, .95),
            "p95_drawdown_pct": _percentile(drawdowns, .95),
            "note": "Trade-return order bootstrap with replacement; assumes the observed trade-return distribution repeats. Not a probability of future profit."}


def parameter_sensitivity(candles: list[dict], strategy_type: str, params: dict) -> dict:
    key = str(strategy_type).casefold()
    candidates = []
    if key == "sma_crossover":
        fast, slow = int(params.get("fast_period", 20)), int(params.get("slow_period", 50))
        fasts = sorted({max(2, fast - 4), fast, min(80, fast + 4)})
        slows = sorted({max(4, slow - 10), slow, min(200, slow + 10)})
        for f in fasts:
            for s in slows:
                if f < s:
                    candidates.append({**params, "fast_period": f, "slow_period": s})
    elif key == "rsi_reversal":
        lower, upper = float(params.get("oversold", 30)), float(params.get("overbought", 70))
        for low in sorted({max(5, lower - 5), lower, min(45, lower + 5)}):
            for high in sorted({max(55, upper - 5), upper, min(95, upper + 5)}):
                if low < 50 < high:
                    candidates.append({**params, "oversold": low, "overbought": high})
    elif key == "breakout":
        center = int(params.get("lookback", 20))
        for value in sorted({max(2, center - 5), center, min(200, center + 5)}):
            candidates.append({**params, "lookback": value})
    else:
        raise ValueError("unsupported strategy for sensitivity check")
    results = []
    for candidate in candidates:
        try:
            result = backtest(candles, key, candidate)
            keys = {"fast_period", "slow_period", "oversold", "overbought", "lookback", "direction"}
            results.append({"parameters": {k: candidate[k] for k in candidate if k in keys},
                            "return_pct": result["total_return_pct"],
                            "gross_return_pct": result["gross_return_pct"],
                            "drawdown_pct": result["max_drawdown_pct"],
                            "trades": result["trade_count"], "win_rate_pct": result["win_rate_pct"]})
        except (ValueError, KeyError):
            continue
    returns = [row["return_pct"] for row in results]
    return {"results": results, "min_return_pct": min(returns) if returns else None,
            "max_return_pct": max(returns) if returns else None,
            "spread_pct_points": (max(returns) - min(returns)) if returns else None,
            "note": "Nearby parameter perturbations are a sensitivity check, not an optimized parameter search."}


def walk_forward(candles: list[dict], strategy_type: str, params: dict, folds: int = 3) -> dict:
    n, key = len(candles), str(strategy_type).casefold()
    warmup = max(50 if key == "sma_crossover" else 20,
                 int(params.get("slow_period", 50)) if key == "sma_crossover" else 0,
                 int(params.get("lookback", 20)) if key == "breakout" else 0, 30)
    remaining = n - warmup
    if remaining < folds * 20:
        required = warmup + folds * 20
        return {"folds": [], "trade_count": 0, "total_return_pct": None,
                "note": f"Need at least {required} candles for a bounded {folds}-fold walk-forward check."}
    fold_size = remaining // folds
    reports = []
    for index in range(folds):
        start = warmup + index * fold_size
        end = n if index == folds - 1 else warmup + (index + 1) * fold_size
        result = backtest(candles[:end], key, params, evaluation_start=start)
        reports.append({"fold": index + 1, "from_epoch": int(candles[start].get("epoch") or 0),
                        "to_epoch": int(candles[end - 1].get("epoch") or 0),
                        "bars": end - start, "trades": result["trade_count"],
                        "return_pct": result["total_return_pct"],
                        "drawdown_pct": result["max_drawdown_pct"]})
    equity = 1.0
    for row in reports:
        equity *= max(0.0, 1.0 + row["return_pct"] / 100.0)
    return {"folds": reports, "trade_count": sum(row["trades"] for row in reports),
            "total_return_pct": (equity - 1.0) * 100.0,
            "note": "Chronological fixed-rule out-of-sample folds. Parameters were not fitted or optimized on the training segments."}


def adversarial_review(result: dict, walk: dict, sensitivity: dict) -> dict:
    trades = result.get("trade_count", 0)
    ret = float(result.get("total_return_pct") or 0.0)
    dd = float(result.get("max_drawdown_pct") or 0.0)
    wf_ret = walk.get("total_return_pct")
    spread = sensitivity.get("spread_pct_points")
    bull = (f"Historical net estimate was {ret:+.2f}% across {trades} completed trades."
            if trades else "No completed trades support a directional bull case in this sample.")
    bear = (f"Walk-forward fixed-rule return was {wf_ret:+.2f}%." if wf_ret is not None
            else "Walk-forward sample was too short to assess; no out-of-sample case is available.")
    risk = [f"Observed max drawdown was {dd:.2f}%."]
    if trades < 30:
        risk.append("Fewer than 30 trades: small-sample uncertainty is high.")
    if spread is not None and spread > 20:
        risk.append(f"Nearby settings varied by {spread:.1f} percentage points, indicating parameter sensitivity.")
    if wf_ret is not None and wf_ret <= 0:
        risk.append("The fixed rules did not stay positive across the walk-forward windows.")
    risk.append("Gross returns are reported; any net estimate uses only configured flat costs, and no side is a recommendation.")
    return {"bull_case": bull, "bear_case": bear, "risk_case": " ".join(risk)}


def directional_counterfactuals(candles: list[dict], strategy_type: str, params: dict) -> list[dict]:
    comparisons = []
    for direction in ("long_only", "short_only", "both"):
        try:
            result = backtest(candles, strategy_type, {**params, "direction": direction})
            comparisons.append({"direction": direction, "return_pct": result["total_return_pct"],
                                "gross_return_pct": result["gross_return_pct"],
                                "drawdown_pct": result["max_drawdown_pct"],
                                "trades": result["trade_count"]})
        except (ValueError, KeyError):
            continue
    return comparisons


def _json_safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return "infinity" if value > 0 else ("-infinity" if value < 0 else "not-a-number")
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def save_research_card(symbol: str, timeframe: str, strategy_type: str, params: dict,
                       candles: list[dict], result: dict, diagnostics: dict,
                       directory: Path | None = None) -> Path:
    """Save exact public-candle sample, configuration, digest and results locally."""
    root = directory or (Path(__file__).resolve().parents[1] / "memory" / "trading" / "research_cards")
    root.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(candles, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    card = {
        "schema_version": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
        "data_source": "Deriv public market-data API", "instrument": symbol,
        "timeframe": timeframe, "strategy_type": strategy_type, "parameters": params,
        "data_sha256": digest, "candle_count": len(candles),
        "first_epoch": candles[0].get("epoch") if candles else None,
        "last_epoch": candles[-1].get("epoch") if candles else None,
        "candles": candles, "result": result, "diagnostics": diagnostics,
        "notice": "Historical simplified simulation; costs and execution limits may be incomplete. It is not a forecast.",
    }
    safe_symbol = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in symbol)[:36] or "market"
    safe_strategy = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in strategy_type)[:24] or "strategy"
    stamp = int(datetime.now(timezone.utc).timestamp())
    target = root / f"{safe_symbol}-{safe_strategy}-{stamp}-{digest[:10]}.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(_json_safe(card), indent=2, sort_keys=True, allow_nan=False), encoding="utf-8")
    temporary.replace(target)
    return target
