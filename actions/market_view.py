"""TradingView technical screen for a currency pair — the alternative feed.

Own module because the action loader reads one module-level ``TOOL`` per file.
"""
from __future__ import annotations

from core import outcome
from trading.feed import format_analysis, MarketFeed


def market_view(parameters: dict, player=None, **_context) -> str:
    """Return TradingView's public recommendation and indicator snapshot."""
    params = parameters or {}
    symbol = "".join(str(params.get("symbol") or "").upper().split()).replace("/", "")
    if not symbol:
        return outcome.ask("market_view", "which currency pair to screen")
    analysis = MarketFeed("tradingview").analysis(symbol)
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
        "not covered, say so plainly rather than substituting another feed silently."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {"symbol": {"type": "STRING", "description": "Currency pair, e.g. EURUSD. Required."}},
        "required": ["symbol"],
    },
    "handler": market_view,
}
