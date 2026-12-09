"""Transparent, small-sample price projections and descriptive pattern flags.

These are research aids, not calibrated probabilities. The trend projection is
re-fit from recent completed closes on each request, then compared with a naive
last-price baseline at rolling historical origins. It does not self-train or
claim that a backtest predicts future performance.
"""
from __future__ import annotations

from math import exp, log, sqrt
import hashlib
import json
from statistics import mean


def _slope(values: list[float]) -> float:
    """OLS slope through log-price values, in log-return per bar."""
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2
    y_mean = mean(values)
    denom = sum((i - x_mean) ** 2 for i in range(n))
    if denom <= 0:
        return 0.0
    return sum((i - x_mean) * (value - y_mean) for i, value in enumerate(values)) / denom


def _project(prices: list[float], horizon: int, window: int = 24) -> float:
    sample = prices[-window:]
    if len(sample) < 2 or any(value <= 0 for value in sample):
        return prices[-1]
    slope = _slope([log(value) for value in sample])
    return exp(log(sample[-1]) + slope * horizon)


def _atr(candles: list[dict], period: int = 14) -> float | None:
    ranges = []
    for previous, row in zip(candles[:-1], candles[1:]):
        try:
            high, low = float(row["high"]), float(row["low"])
            close_before = float(previous["close"])
        except (KeyError, TypeError, ValueError):
            continue
        ranges.append(max(high - low, abs(high - close_before), abs(low - close_before)))
    if not ranges:
        return None
    return mean(ranges[-period:])


def price_projection(candles: list[dict], horizon: int = 3) -> dict:
    """Project a local log-linear drift over N bars and audit it against naive.

    The displayed ATR envelope is a volatility-scaled scenario range, *not* a
    confidence interval. Historical hit/MAE statistics are descriptive only.
    """
    horizon = max(1, min(12, int(horizon)))
    closes = []
    clean = []
    for candle in candles:
        try:
            price = float(candle["close"])
            if price > 0 and price == price and abs(price) != float("inf"):
                closes.append(price)
                clean.append(candle)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    if len(closes) < 40:
        return {
            "available": False, "horizon_bars": horizon,
            "note": "At least 40 completed candles are required for a minimally useful projection audit.",
        }

    latest = closes[-1]
    point = _project(closes, horizon)
    atr = _atr(clean)
    envelope = (atr * sqrt(horizon) * 1.5) if atr is not None else None
    window = min(24, len(closes) - horizon - 1)
    model_errors, naive_errors, direction_hits = [], [], []
    # Rolling origins use no future data in the fitted segment. This is a small
    # historical diagnostic, not an independent or regime-stationary guarantee.
    first_origin = max(30, window)
    for origin in range(first_origin, len(closes) - horizon + 1):
        history = closes[max(0, origin - window):origin]
        if len(history) < 20:
            continue
        actual = closes[origin + horizon - 1]
        start = closes[origin - 1]
        estimate = _project(history, horizon, window=window)
        scale = max(start, 1e-12)
        model_errors.append(abs(estimate - actual) / scale * 100)
        naive_errors.append(abs(start - actual) / scale * 100)
        actual_move, forecast_move = actual - start, estimate - start
        if actual_move != 0 and forecast_move != 0:
            direction_hits.append((actual_move > 0) == (forecast_move > 0))

    return {
        "available": True,
        "method": "24-bar rolling log-linear drift extrapolation",
        "horizon_bars": horizon,
        "last_close": latest,
        "point_estimate": point,
        "range_low": max(0.0, point - envelope) if envelope is not None else None,
        "range_high": point + envelope if envelope is not None else None,
        "range_method": "1.5 × ATR × square-root-of-horizon envelope; not a confidence interval",
        "validation_origins": len(model_errors),
        "directional_hit_rate_pct": (sum(direction_hits) / len(direction_hits) * 100
                                      if direction_hits else None),
        "model_mae_pct": mean(model_errors) if model_errors else None,
        "naive_mae_pct": mean(naive_errors) if naive_errors else None,
        "beats_naive_in_sample": bool(model_errors and naive_errors
                                      and mean(model_errors) < mean(naive_errors)),
        "note": ("Recent-price extrapolation can fail when market regimes change. "
                 "Rolling historical diagnostics are not a probability of future direction or profit."),
    }


def detect_patterns(candles: list[dict]) -> list[str]:
    """Return a few reproducible descriptive patterns from completed OHLC bars."""
    rows = []
    for row in candles:
        try:
            values = {key: float(row[key]) for key in ("open", "high", "low", "close")}
            if values["high"] >= max(values["open"], values["close"], values["low"]):
                rows.append(values)
        except (KeyError, TypeError, ValueError):
            continue
    if len(rows) < 3:
        return ["Insufficient completed candles for pattern scanning."]

    last, previous = rows[-1], rows[-2]
    patterns = []
    if len(rows) >= 21:
        prior = rows[-21:-1]
        prior_high = max(row["high"] for row in prior)
        prior_low = min(row["low"] for row in prior)
        if last["close"] > prior_high:
            patterns.append("Close above the prior 20-bar high (bullish range breakout; confirmation not implied).")
        elif last["close"] < prior_low:
            patterns.append("Close below the prior 20-bar low (bearish range breakout; confirmation not implied).")

    # Engulfing is checked against real candle bodies; it is a single-bar clue,
    # not a standalone direction forecast.
    if (previous["close"] < previous["open"] and last["close"] > last["open"]
            and last["open"] <= previous["close"] and last["close"] >= previous["open"]):
        patterns.append("Bullish body-engulfing candle (one-bar pattern; context matters).")
    elif (previous["close"] > previous["open"] and last["close"] < last["open"]
          and last["open"] >= previous["close"] and last["close"] <= previous["open"]):
        patterns.append("Bearish body-engulfing candle (one-bar pattern; context matters).")

    if last["high"] < previous["high"] and last["low"] > previous["low"]:
        patterns.append("Inside bar: latest range is contained by the prior candle; direction is unresolved.")

    # Confirmed local pivots require two bars on either side, so the newest two
    # bars cannot be incorrectly reported as completed swing points.
    highs, lows = [], []
    for index in range(2, len(rows) - 2):
        row = rows[index]
        if all(row["high"] >= rows[j]["high"] for j in range(index - 2, index + 3) if j != index):
            highs.append(row["high"])
        if all(row["low"] <= rows[j]["low"] for j in range(index - 2, index + 3) if j != index):
            lows.append(row["low"])
    if len(highs) >= 2 and len(lows) >= 2:
        higher_highs = highs[-1] > highs[-2]
        higher_lows = lows[-1] > lows[-2]
        lower_highs = highs[-1] < highs[-2]
        lower_lows = lows[-1] < lows[-2]
        if higher_highs and higher_lows:
            patterns.append("Recent confirmed swing highs and lows are both rising (higher-high / higher-low structure).")
        elif lower_highs and lower_lows:
            patterns.append("Recent confirmed swing highs and lows are both falling (lower-high / lower-low structure).")

    return patterns[:4] or ["No supported breakout or candle pattern detected in the latest completed bars."]


def _feature_vector(candles: list[dict], index: int) -> list[float]:
    """Features available at the candle close; never read beyond `index`."""
    rows = candles[:index + 1]
    closes = [float(row["close"]) for row in rows]
    current = rows[-1]
    close = closes[-1]
    returns = [log(closes[i] / closes[i - 1]) for i in range(1, len(closes))
               if closes[i] > 0 and closes[i - 1] > 0]
    momentum = [log(close / closes[-period - 1]) if len(closes) > period
                else 0.0 for period in (1, 3, 6, 12)]
    sma20 = mean(closes[-20:])
    changes = [closes[i] - closes[i - 1] for i in range(max(1, len(closes) - 14), len(closes))]
    gains = sum(max(value, 0.0) for value in changes)
    losses = sum(max(-value, 0.0) for value in changes)
    rsi = 50.0 if gains + losses == 0 else 100.0 * gains / (gains + losses)
    volatility = mean(abs(value) for value in returns[-14:]) if returns else 0.0
    candle_range = max(float(current["high"]) - float(current["low"]), 1e-12)
    body = (float(current["close"]) - float(current["open"])) / candle_range
    return [*momentum, (close / sma20 - 1.0) if sma20 else 0.0,
            (rsi - 50.0) / 50.0, volatility, body]


def _sigmoid(value: float) -> float:
    value = max(-35.0, min(35.0, value))
    return 1.0 / (1.0 + exp(-value))


def _scale_fit(rows: list[dict]) -> tuple[list[float], list[float]]:
    width = len(rows[0]["x"])
    means = [mean(row["x"][j] for row in rows) for j in range(width)]
    scales = []
    for j, center in enumerate(means):
        variance = mean((row["x"][j] - center) ** 2 for row in rows)
        scales.append(max(variance ** 0.5, 1e-8))
    return means, scales


def _scaled(vector: list[float], means: list[float], scales: list[float]) -> list[float]:
    return [(value - center) / scale for value, center, scale in zip(vector, means, scales)]


def _fit_logistic(rows: list[dict], means: list[float], scales: list[float],
                  validation: list[dict] | None = None) -> tuple[float, list[float]]:
    """Deterministic L2 logistic regression with chronological early stopping."""
    width = len(means)
    weights = [0.0] * width
    bias = 0.0
    lr, penalty = 0.08, 0.025
    checks_without_improvement = 0
    best_loss = float("inf")
    best = (bias, list(weights))
    max_epochs = 300 if validation else 220
    for epoch in range(max_epochs):
        grad_b = 0.0
        grad_w = [0.0] * width
        for row in rows:
            x = _scaled(row["x"], means, scales)
            error = _sigmoid(bias + sum(w * value for w, value in zip(weights, x))) - row["y"]
            grad_b += error
            for j, value in enumerate(x):
                grad_w[j] += error * value
        divisor = max(1, len(rows))
        bias -= lr * grad_b / divisor
        for j in range(width):
            weights[j] -= lr * (grad_w[j] / divisor + penalty * weights[j])

        if validation and (epoch + 1) % 5 == 0:
            loss = 0.0
            for row in validation:
                x = _scaled(row["x"], means, scales)
                probability = _sigmoid(bias + sum(w * value for w, value in zip(weights, x)))
                probability = min(1 - 1e-9, max(1e-9, probability))
                loss -= row["y"] * log(probability) + (1 - row["y"]) * log(1 - probability)
            loss /= max(1, len(validation))
            if loss < best_loss - 1e-7:
                best_loss, best = loss, (bias, list(weights))
                checks_without_improvement = 0
            else:
                checks_without_improvement += 1
                if checks_without_improvement >= 10:
                    break
    return best if validation and best_loss < float("inf") else (bias, weights)


_FEATURE_NAMES = ("return_1_bar", "return_3_bar", "return_6_bar", "return_12_bar",
                  "distance_from_sma20", "rsi14_normalized", "mean_abs_return14", "body_to_range")


def train_quant_model(candles: list[dict], horizon: int = 3) -> dict:
    """Fit a small supervised direction classifier and test chronologically.

    Features are derived only from information known at each candle close. A
    chronological train/validation/test split avoids random-shuffle leakage;
    target-overlap bars are purged at the split boundaries. The final model is
    refit on all labelled history for the current score. No model is persisted
    or updated from live ticks.
    """
    horizon = max(1, min(12, int(horizon)))
    rows = []
    clean = []
    for candle in candles:
        try:
            values = [float(candle[key]) for key in ("open", "high", "low", "close")]
            if all(value == value and abs(value) != float("inf") for value in values) and values[3] > 0:
                row = {key: float(candle[key]) for key in ("open", "high", "low", "close")}
                row["epoch"] = int(candle.get("epoch") or 0)
                clean.append(row)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    for index in range(30, len(clean) - horizon):
        start, future = float(clean[index]["close"]), float(clean[index + horizon]["close"])
        rows.append({"origin": index, "x": _feature_vector(clean, index),
                     "y": int(future > start)})
    minimum = 100
    if len(rows) < minimum:
        return {"available": False, "horizon_bars": horizon,
                "training_origins": len(rows),
                "note": f"Need at least {minimum} labelled historical origins for a chronological model audit."}

    train_end = int(len(rows) * 0.60)
    validation_end = int(len(rows) * 0.80)
    validation_start_origin = rows[train_end]["origin"]
    test_start_origin = rows[validation_end]["origin"]
    train = [row for row in rows[:train_end]
             if row["origin"] + horizon < validation_start_origin]
    validation = [row for row in rows[train_end:validation_end]
                  if row["origin"] + horizon < test_start_origin]
    test = rows[validation_end:]
    if len(train) < 40 or len(validation) < 15 or len(test) < 20:
        return {"available": False, "horizon_bars": horizon,
                "training_origins": len(rows),
                "note": "The purged chronological splits are too small for a useful model audit; collect more candles."}

    means, scales = _scale_fit(train)
    bias, weights = _fit_logistic(train, means, scales, validation)
    test_probs = [_sigmoid(bias + sum(w * x for w, x in zip(weights,
                        _scaled(row["x"], means, scales)))) for row in test]
    test_predictions = [int(value >= 0.5) for value in test_probs]
    labels = [row["y"] for row in test]
    accuracy = mean(float(pred == target) for pred, target in zip(test_predictions, labels)) * 100
    brier = mean((prob - target) ** 2 for prob, target in zip(test_probs, labels))
    majority = max(sum(labels), len(labels) - sum(labels)) / len(labels) * 100
    momentum = [int(row["x"][1] > 0) for row in test]  # prior 3-bar return only
    momentum_accuracy = mean(float(pred == target) for pred, target in zip(momentum, labels)) * 100

    all_means, all_scales = _scale_fit(rows)
    final_bias, final_weights = _fit_logistic(rows, all_means, all_scales)
    current_x = _scaled(_feature_vector(clean, len(clean) - 1), all_means, all_scales)
    up_score = _sigmoid(final_bias + sum(w * x for w, x in zip(final_weights, current_x)))
    data_blob = json.dumps(clean, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    feature_weights = {name: round(weight, 6)
                       for name, weight in zip(_FEATURE_NAMES, final_weights)}
    return {
        "available": True,
        "model": "L2-regularized logistic classifier",
        "horizon_bars": horizon,
        "target": "whether the close is higher after the forecast horizon",
        "features": list(_FEATURE_NAMES),
        "standardized_feature_weights": feature_weights,
        "data_sha256": hashlib.sha256(data_blob).hexdigest(),
        "history_candles": len(clean),
        "first_candle_epoch": candles[0].get("epoch") if candles else None,
        "last_candle_epoch": candles[-1].get("epoch") if candles else None,
        "training_origins": len(rows), "fit_origins": len(train),
        "validation_origins": len(validation), "test_origins": len(test),
        "test_accuracy_pct": accuracy,
        "test_majority_baseline_pct": majority,
        "test_momentum_baseline_pct": momentum_accuracy,
        "test_brier_score": brier,
        "up_score_pct": up_score * 100,
        "note": ("The displayed up-score is an uncalibrated model score, not a real-world probability. "
                 "Weights are deterministically refit from these recent completed candles on each analysis; "
                 "no persistent state or self-training is used. Metrics come from one purged chronological "
                 "holdout; regime changes and costs are not modelled."),
    }
