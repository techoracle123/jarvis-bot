"""Report how the assistant's recorded market predictions actually turned out.

Kept in its own module so the action loader can discover it: the loader reads a
single module-level ``TOOL`` per file, so a second declaration here needs its
own file rather than a second ``TOOL`` dict in ``market_plan.py``.
"""
from __future__ import annotations

from trading.feed import MarketFeed
from trading.intelligence import norm_candles
from trading.tracker import canon_symbol, format_summary, summary, update_tracked

# A refresh is a handful of public requests, not a scan. Enough to grade
# everything realistically open, few enough to stay quick.
_MAX_REFRESH_SYMBOLS = 12


def market_plan_status(parameters: dict, player=None, **_context) -> str:
    """Re-grade open plans against current candles, then report the tracker."""
    params = parameters or {}
    symbols = params.get("symbols") or params.get("symbol") or []
    if isinstance(symbols, str):
        symbols = [symbols]
    symbols = [str(item or "").strip() for item in symbols if str(item or "").strip()]
    if not symbols:
        # "How did my calls do?" names no instrument. Grading only what the
        # caller remembered to list left every other open plan ungraded, so the
        # tracker reported a stale answer as if it were a complete one.
        symbols = sorted({plan.get("symbol") for plan in summary()["plans"]
                          if plan.get("status") == "open" and plan.get("symbol")})
        symbols = symbols[:_MAX_REFRESH_SYMBOLS]
    feed = MarketFeed("deriv")
    candles = {}
    for raw in symbols:
        symbol = "".join(str(raw or "").upper().split()).replace("/", "")
        if not symbol:
            continue
        try:
            market = feed.history(symbol, str(params.get("timeframe") or "1h"), 300)
            # Key by the plain code: the tracker matches on that, so a plan
            # recorded as frxEURUSD is graded from EURUSD candles.
            candles[canon_symbol(market.get("symbol") or symbol)] = norm_candles(
                market.get("candles") or [])
        except Exception:
            # No price, no verdict. A plan whose feed failed stays open.
            continue
    try:
        update_tracked(candles)
    except Exception as exc:
        # A failed grading pass must not look like a successful one: the summary
        # below would be identical either way.
        print(f"[MarketPlanStatus] grading failed: {type(exc).__name__}: {exc}")
    text = format_summary()
    if symbols and not candles:
        text = ("No instrument could be read, so nothing was re-graded — the numbers below "
                "are the last verified ones, not a fresh read.\n\n" + text)
    if player:
        try:
            player.show_content("PREDICTION TRACKER", text)
            player.write_log("SYS: Prediction tracker reviewed; open plans were re-graded against public candles.")
        except Exception:
            pass
    return text


def market_plan_clear(parameters: dict, player=None, **_context) -> str:
    """Delete every recorded prediction. Only on an explicit request."""
    from trading.tracker import clear
    removed = clear()
    message = (f"Cleared {removed} recorded prediction(s). The tracker now has no history, "
               "so no hit rate can be quoted until new plans resolve.")
    if player:
        try:
            player.show_content("PREDICTION TRACKER", message)
        except Exception:
            pass
    return message


TOOL = {
    "name": "market_plan_status",
    "tier": "core",
    "brief": "Report how recorded market predictions actually turned out.",
    "description": (
        "Use when the user asks how many predictions were right, how the market calls are doing, what "
        "happened to an earlier call, or for the tracker. Re-grades open plans against current public candles "
        "and reports targets hit, stops hit, how many are still open, and the net result in risk units. Never "
        "quote a hit rate when nothing has resolved — say that none have resolved yet. Read-only."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "symbols": {"type": "ARRAY", "items": {"type": "STRING"},
                        "description": "Optional instruments to refresh before grading, e.g. [\"EURUSD\"]."},
            "timeframe": {"type": "STRING", "description": "Timeframe for the refresh. Default 1h."},
        },
        "required": [],
    },
    "handler": market_plan_status,
}


def market_analytics(parameters: dict, player=None, **_context) -> str:
    """Expectancy and shape across everything the tracker has resolved."""
    from trading.tracker import format_analytics
    text = format_analytics()
    if player:
        try:
            player.show_content("PREDICTION EXPECTANCY", text)
            player.write_log("SYS: Prediction expectancy reported; read-only.")
        except Exception:
            pass
    return text


TOOL_ANALYTICS = {
    "name": "market_analytics",
    "tier": "core",
    "brief": "Report the expectancy and win/loss shape of every resolved prediction.",
    "description": (
        "Use when the user asks whether the predictions are actually making money, what the expectancy is, "
        "the profit factor, the average win versus the average loss, the longest run, or how a particular "
        "instrument has done. Reports expectancy in risk units, profit factor, average win/loss, streaks and "
        "a per-instrument breakdown — each with its sample size. Never present a hit rate without the sample "
        "size, and never describe expectancy from a handful of trades as a fact. Read-only."
    ),
    "parameters": {"type": "OBJECT", "properties": {}, "required": []},
    "handler": market_analytics,
}


TOOL_CLEAR = {
    "name": "market_plan_clear",
    "tier": "core",
    "brief": "Delete the recorded market-prediction history.",
    "description": (
        "Use only when the user explicitly asks to clear, reset, or forget the prediction history. Reports how "
        "many records were removed. This cannot be undone."
    ),
    "parameters": {"type": "OBJECT", "properties": {}, "required": []},
    "handler": market_plan_clear,
}
