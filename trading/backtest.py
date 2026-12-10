"""Small, transparent OHLC backtester for explicitly supported rule templates.

Signals use completed candle closes and execute at the NEXT candle's open.
Returns are unlevered, fixed-notional price returns before costs. This is a
research aid, not broker execution or a claim of future performance.
"""
from __future__ import annotations

import math
from statistics import mean
from typing import Any

_STRATEGIES = {"sma_crossover", "rsi_reversal", "breakout"}
_DIRECTIONS = {"long_only", "short_only", "both"}


def _rsi_series(closes: list[float], period: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= period:
        return out
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    def calc(gain: float, loss: float) -> float:
        if loss == 0:
            return 100.0 if gain else 50.0
        rs = gain / loss
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = calc(avg_gain, avg_loss)
    for change_index in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[change_index]) / period
        avg_loss = (avg_loss * (period - 1) + losses[change_index]) / period
        out[change_index + 1] = calc(avg_gain, avg_loss)
    return out


def _sma_series(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    rolling = 0.0
    for i, value in enumerate(values):
        rolling += value
        if i >= period:
            rolling -= values[i - period]
        if i >= period - 1:
            out[i] = rolling / period
    return out


def _validate(strategy_type: str, params: dict[str, Any]) -> tuple[str, str]:
    key = str(strategy_type or "").strip().casefold()
    if key not in _STRATEGIES:
        raise ValueError("Unsupported strategy. Choose sma_crossover, rsi_reversal, or breakout.")
    direction = str(params.get("direction", "both")).strip().casefold()
    if direction not in _DIRECTIONS:
        raise ValueError("direction must be long_only, short_only, or both.")
    for name in ("spread_bps", "commission_bps", "slippage_bps"):
        try:
            cost = float(params.get(name, 0.0))
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{name} must be a non-negative basis-point value.")
        if not math.isfinite(cost) or not 0.0 <= cost <= 1000.0:
            raise ValueError(f"{name} must be between 0 and 1000 basis points per side.")
    if key == "sma_crossover":
        fast = int(params.get("fast_period", 20))
        slow = int(params.get("slow_period", 50))
        if not (2 <= fast < slow <= 200):
            raise ValueError("SMA periods must satisfy 2 <= fast_period < slow_period <= 200.")
    elif key == "rsi_reversal":
        lower = float(params.get("oversold", 30))
        upper = float(params.get("overbought", 70))
        if not (5 <= lower < 50 < upper <= 95):
            raise ValueError("RSI levels must satisfy 5 <= oversold < 50 < overbought <= 95.")
    else:
        lookback = int(params.get("lookback", 20))
        if not (2 <= lookback <= 200):
            raise ValueError("Breakout lookback must be between 2 and 200 candles.")
    return key, direction


def strategy_rules(strategy_type: str, params: dict[str, Any]) -> str:
    """Human-readable exact rules that are also included in every report."""
    key, direction = _validate(strategy_type, params)
    if key == "sma_crossover":
        fast, slow = int(params.get("fast_period", 20)), int(params.get("slow_period", 50))
        return (f"SMA crossover: enter {direction} on a completed-candle {fast}-period / {slow}-period "
                "cross; opposite cross exits or reverses according to direction. Signals execute at the next candle open.")
    if key == "rsi_reversal":
        lower, upper = float(params.get("oversold", 30)), float(params.get("overbought", 70))
        return (f"RSI14 mean reversion: {direction}; long when RSI14 is at/below {lower:g}, exit long at/above 50; "
                f"short when RSI14 is at/above {upper:g}, exit short at/below 50. Signals execute at the next candle open.")
    lookback = int(params.get("lookback", 20))
    return (f"{lookback}-candle close breakout: {direction}; long on a close above the previous {lookback} candles' high, "
            f"short on a close below their low; exit on the opposite boundary. Signals execute at the next candle open.")


def backtest(candles: list[dict], strategy_type: str, params: dict[str, Any] | None = None,
             evaluation_start: int = 0) -> dict:
    params = dict(params or {})
    key, direction = _validate(strategy_type, params)
    rows = list(candles or [])
    if len(rows) < 30:
        raise ValueError("At least 30 historical candles are required for a useful test.")
    try:
        evaluation_start = max(0, min(len(rows) - 1, int(evaluation_start)))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("evaluation_start must be a candle index.")
    clean = []
    for row in rows:
        candle = {name: float(row[name]) for name in ("open", "high", "low", "close")}
        candle["epoch"] = int(row.get("epoch") or 0)
        if not all(value == value and abs(value) != float("inf") for value in candle.values()):
            raise ValueError("Historical candles contain non-finite values.")
        if min(candle["open"], candle["high"], candle["low"], candle["close"]) <= 0:
            raise ValueError("Historical candles contain non-positive prices.")
        if (candle["high"] < max(candle["open"], candle["close"])
                or candle["low"] > min(candle["open"], candle["close"])
                or candle["high"] < candle["low"]):
            raise ValueError("Historical candle OHLC values are inconsistent.")
        clean.append(candle)
    closes = [row["close"] for row in clean]
    fast_period = int(params.get("fast_period", 20))
    slow_period = int(params.get("slow_period", 50))
    lookback = int(params.get("lookback", 20))
    if key == "sma_crossover":
        fast_values, slow_values = _sma_series(closes, fast_period), _sma_series(closes, slow_period)
        first_index = slow_period
    elif key == "rsi_reversal":
        rsi_values = _rsi_series(closes)
        first_index = 15
    else:
        first_index = lookback

    position = 0
    entry_price = None
    entry_epoch = 0
    trades = []
    equity = 1.0
    gross_equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    equity_depleted = False

    def record_exit(price: float, epoch: int, exit_reason: str = "rule_signal") -> None:
        nonlocal equity, gross_equity, peak, max_drawdown, position, entry_price, entry_epoch, equity_depleted
        if not position or entry_price is None:
            return
        gross_ret = position * (price - entry_price) / entry_price
        per_side_bps = sum(float(params.get(name, 0.0)) for name in
                           ("spread_bps", "commission_bps", "slippage_bps"))
        ret = gross_ret - (2.0 * per_side_bps / 10_000.0)
        profit_units = equity * ret
        gross_equity *= max(0.0, 1.0 + gross_ret)
        equity_factor = 1.0 + ret
        if equity_factor <= 0.0:
            equity_factor = 0.0
            equity_depleted = True
        equity *= equity_factor
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, (peak - equity) / peak if peak else 0.0)
        trades.append({"side": "long" if position > 0 else "short", "entry_price": entry_price,
                       "exit_price": price, "entry_epoch": entry_epoch, "exit_epoch": epoch,
                       "return_pct": ret * 100.0, "gross_return_pct": gross_ret * 100.0,
                       "cost_bps_round_trip": 2.0 * per_side_bps,
                       "exit_reason": exit_reason,
                       "profit_units": profit_units, "equity_after": equity})
        position, entry_price, entry_epoch = 0, None, 0

    # Indicators see the full prefix, but trades begin only at evaluation_start.
    # A signal on the prior completed bar may enter at the first test bar's open.
    loop_start = max(1, first_index, evaluation_start - 1)
    for i in range(loop_start, len(clean) - 1):
        target = None  # None means hold; 0 means flatten.
        if key == "sma_crossover":
            fast_now, slow_now = fast_values[i], slow_values[i]
            fast_prev, slow_prev = fast_values[i - 1], slow_values[i - 1]
            if None not in (fast_now, slow_now, fast_prev, slow_prev):
                crossed_up = fast_prev <= slow_prev and fast_now > slow_now
                crossed_down = fast_prev >= slow_prev and fast_now < slow_now
                if crossed_up:
                    target = 0 if direction == "short_only" else 1
                elif crossed_down:
                    target = 0 if direction == "long_only" else -1
        elif key == "rsi_reversal":
            value = rsi_values[i]
            if value is not None:
                lower, upper = float(params.get("oversold", 30)), float(params.get("overbought", 70))
                if position > 0 and value >= 50:
                    target = 0
                elif position < 0 and value <= 50:
                    target = 0
                elif position == 0:
                    if direction != "short_only" and value <= lower:
                        target = 1
                    elif direction != "long_only" and value >= upper:
                        target = -1
        else:
            previous = clean[i - lookback:i]
            upper = max(row["high"] for row in previous)
            lower = min(row["low"] for row in previous)
            close = clean[i]["close"]
            if position > 0 and close < lower:
                target = 0 if direction == "long_only" else -1
            elif position < 0 and close > upper:
                target = 0 if direction == "short_only" else 1
            elif position == 0:
                if direction != "short_only" and close > upper:
                    target = 1
                elif direction != "long_only" and close < lower:
                    target = -1

        if target is not None and target != position:
            execution = clean[i + 1]["open"]
            execution_epoch = clean[i + 1]["epoch"]
            record_exit(execution, execution_epoch)
            if target:
                position, entry_price, entry_epoch = target, execution, execution_epoch
        if position and entry_price:
            entry_cost = sum(float(params.get(name, 0.0)) for name in
                             ("spread_bps", "commission_bps", "slippage_bps")) / 10_000.0
            marked = equity * (1.0 + position * (clean[i + 1]["close"] - entry_price) / entry_price - entry_cost)
            marked = max(0.0, marked)
            peak = max(peak, marked)
            max_drawdown = max(max_drawdown, (peak - marked) / peak if peak else 0.0)
            # A one-times short cannot lose more than all modeled capital in
            # this simplified account. Candle OHLC does not reveal intrabar
            # liquidation timing, so stop at the first non-positive close mark.
            if marked <= 0.0:
                record_exit(clean[i + 1]["close"], clean[i + 1]["epoch"], "modeled_equity_floor")
                break

    if position:
        record_exit(clean[-1]["close"], clean[-1]["epoch"], "sample_end_mark")

    # Baseline starts at the same evaluation boundary, not in warmup data.
    # Cash is a zero-yield comparison, not a risk-free rate proxy.
    passive_entry = clean[evaluation_start]["open"]
    passive_cost = 2 * sum(float(params.get(name, 0.0)) for name in
                           ("spread_bps", "commission_bps", "slippage_bps")) / 10_000
    passive_peak, passive_drawdown = 1.0, 0.0
    for candle in clean[evaluation_start:]:
        passive_equity = max(0.0, candle["close"] / passive_entry - passive_cost)
        passive_peak = max(passive_peak, passive_equity)
        passive_drawdown = max(passive_drawdown, 1 - passive_equity / passive_peak)

    wins = sum(trade["return_pct"] > 0 for trade in trades)
    gross_profit = sum(trade["profit_units"] for trade in trades if trade["profit_units"] > 0)
    gross_loss = abs(sum(trade["profit_units"] for trade in trades if trade["profit_units"] < 0))
    return {
        "strategy_type": key,
        "direction": direction,
        "rules": strategy_rules(key, params),
        "bars_used": max(0, len(clean) - evaluation_start),
        "warmup_bars": evaluation_start,
        "trade_count": len(trades),
        "win_rate_pct": (wins / len(trades) * 100.0) if trades else None,
        "total_return_pct": (equity - 1.0) * 100.0,
        "gross_return_pct": (gross_equity - 1.0) * 100.0,
        "max_drawdown_pct": max_drawdown * 100.0,
        "benchmark": {
            "buy_hold_net_pct": (passive_equity - 1) * 100,
            "buy_hold_drawdown_pct": passive_drawdown * 100,
            "cash_return_pct": 0.0,
        },
        "profit_factor": (gross_profit / gross_loss) if gross_loss else (float("inf") if gross_profit else None),
        "trades": trades,
        "costs_included": any(float(params.get(name, 0.0)) > 0 for name in
                              ("spread_bps", "commission_bps", "slippage_bps")),
        "cost_assumptions_bps_per_side": {name: float(params.get(name, 0.0)) for name in
                                           ("spread_bps", "commission_bps", "slippage_bps")},
        "limitations": (
            "Returns are normalized 1x price exposure, not a personalized position size. Configured spread, "
            "commission, and slippage are flat per-side basis-point estimates, not historical instrument quotes. "
            "Financing, liquidity impact, and rejected orders are not modeled. Signals use completed candles and execute at the next open. "
            "Drawdown is based on candle-close marks and can miss intrabar excursions. A short position is "
            "floored at total modeled-capital loss at a candle close; intrabar liquidation is not modeled. "
            "This historical sample is not out-of-sample validation and does not predict future performance."
        ),
        "equity_depleted": equity_depleted,
    }
