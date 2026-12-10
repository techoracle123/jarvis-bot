"""Forward-only paper shadow tracking; it has no live execution capability."""
from __future__ import annotations

from core import outcome
from trading.backtest import strategy_rules
from trading.market_data import timeframe_seconds
from trading.paper import paper_status, recent_paper_session, start_paper, stop_paper


def paper_trading(parameters: dict, player=None, **_context) -> str:
    params = parameters or {}
    operation = str(params.get("operation") or "start").strip().casefold()
    if operation == "status":
        return paper_status()
    if operation in {"history", "recent"}:
        return recent_paper_session()
    if operation == "stop":
        _stopped, message = stop_paper()
        return message
    if operation != "start":
        return outcome.ask("paper_trading", "whether to start, stop, or check paper shadow status")
    symbol = str(params.get("symbol") or "").strip()
    strategy_type = str(params.get("strategy_type") or "").strip().casefold()
    if not symbol:
        return outcome.ask("paper_trading", "which one Deriv Forex or synthetic instrument to paper-monitor")
    if not strategy_type:
        return outcome.ask("paper_trading", "which supported strategy rule to shadow-test")
    timeframe = str(params.get("timeframe") or "1h").strip().lower()
    try:
        timeframe_seconds(timeframe)
        rule_params = {
            "direction": params.get("direction", "both"),
            "fast_period": params.get("fast_period", 20),
            "slow_period": params.get("slow_period", 50),
            "oversold": params.get("oversold", 30),
            "overbought": params.get("overbought", 70),
            "lookback": params.get("lookback", 20),
            "spread_bps": params.get("spread_bps", 0),
            "commission_bps": params.get("commission_bps", 0),
            "slippage_bps": params.get("slippage_bps", 0),
        }
        strategy_rules(strategy_type, rule_params)
        started, message = start_paper(player, symbol, strategy_type, rule_params,
                                       timeframe, params.get("poll_seconds", 60))
        return message
    except (ValueError, TypeError, OverflowError) as exc:
        return outcome.ask("paper_trading", str(exc))
    except Exception as exc:
        return outcome.failed("paper_trading", f"could not start the public-data paper monitor ({type(exc).__name__}); no orders were placed")


TOOL = {
    "name": "paper_trading",
    "tier": "core",
    "brief": "Start or stop a forward-only paper shadow test for one explicit strategy and Deriv instrument. Never places broker orders.",
    "description": (
        "Use when the user asks to paper trade, shadow test, track a strategy forward without real orders, or review the latest paper ledger. Supported rules are the same strict templates as strategy_backtest: sma_crossover, rsi_reversal, breakout. "
        "Requires one instrument and a clearly mapped rule; ask if either is ambiguous. It uses completed public Deriv candles, records hypothetical closed trades locally, and shows a dashboard. "
        "It has no login, account authorization, order/proposal API, or live position. Cost parameters are optional flat per-side basis points; default zero. This is not a forecast or trading advice."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": "start | stop | status | history. Default start."},
            "symbol": {"type": "STRING", "description": "One Deriv Forex or synthetic instrument; required for start."},
            "strategy_type": {"type": "STRING", "description": "sma_crossover | rsi_reversal | breakout."},
            "direction": {"type": "STRING", "description": "long_only | short_only | both; default both."},
            "timeframe": {"type": "STRING", "description": "1m, 5m, 15m, 30m, 1h, 4h, or 1d. Default 1h."},
            "poll_seconds": {"type": "INTEGER", "description": "Public candle refresh period, bounded to 15–300 seconds; default 60."},
            "fast_period": {"type": "INTEGER", "description": "SMA fast period; default 20."},
            "slow_period": {"type": "INTEGER", "description": "SMA slow period; default 50."},
            "oversold": {"type": "NUMBER", "description": "RSI oversold; default 30."},
            "overbought": {"type": "NUMBER", "description": "RSI overbought; default 70."},
            "lookback": {"type": "INTEGER", "description": "Breakout lookback; default 20."},
            "spread_bps": {"type": "NUMBER", "description": "Optional spread estimate per side, basis points."},
            "commission_bps": {"type": "NUMBER", "description": "Optional commission estimate per side, basis points."},
            "slippage_bps": {"type": "NUMBER", "description": "Optional slippage estimate per side, basis points."},
        },
        "required": [],
    },
    "handler": paper_trading,
}
