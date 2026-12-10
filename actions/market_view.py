"""TradingView technical screen for a currency pair — the alternative feed.

Own module so it can carry its own name, description and parameters; the action
loader picks up every ``TOOL``/``TOOL_<NAME>`` declaration a module defines.
"""
from __future__ import annotations

from core import outcome
from trading.feed import FeedError, MarketFeed, format_analysis


def market_view(parameters: dict, player=None, **_context) -> str:
    """Return TradingView's public recommendation and indicator snapshot."""
    params = parameters or {}
    symbol = "".join(str(params.get("symbol") or "").upper().split()).replace("/", "")
    if not symbol:
        return outcome.ask("market_view", "which currency pair to screen")
    try:
        analysis = MarketFeed("tradingview").analysis(
            symbol,
            screener=str(params.get("screener") or ""),
            exchange=str(params.get("exchange") or ""),
        )
    except (FeedError, ValueError) as exc:
        # An uncovered symbol is an answer, not a crash: the caller reads
        # outcome.failed, and the model then says which pairs are covered
        # instead of surfacing a traceback string.
        return outcome.failed("market_view", str(exc), symbol=symbol)
    except Exception as exc:
        return outcome.failed("market_view",
                              f"TradingView could not be read ({type(exc).__name__})",
                              symbol=symbol)
    text = format_analysis(analysis)
    if player and not analysis.get("error"):
        try:
            player.show_content(f"TRADINGVIEW — {symbol}", text)
            player.write_log(f"SYS: TradingView screen read for {symbol}; no orders were placed.")
        except Exception:
            pass
    return text


TOOL = {
    "name": "market_view",
    "tier": "core",
    "brief": "Read a TradingView technical screen for a currency pair as an alternative to Deriv.",
    "description": (
        "Use when the user asks for TradingView, a technical screen, or a second opinion on a pair. Returns "
        "TradingView's public recommendation and an indicator snapshot for the major FX pairs. It is a screen "
        "of indicators, not a forecast, and it places no orders. If TradingView is unavailable or the pair is "
        "not covered, say so plainly rather than substituting another feed silently. TradingView's public "
        "scanner does not serve indices at all, so the DAX cannot be read this way — say that, and use "
        "market_plan for the DAX instead."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "symbol": {"type": "STRING", "description": "Currency pair, e.g. EURUSD. Required."},
            "screener": {"type": "STRING",
                         "description": "Optional TradingView screener, for anything outside the major FX pairs. Indices are not served at all."},
            "exchange": {"type": "STRING",
                         "description": "Optional TradingView exchange, e.g. NASDAQ. Needed whenever a screener is given."},
        },
        "required": ["symbol"],
    },
    "handler": market_view,
}
