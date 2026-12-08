"""Read-only voice-driven market assistant using Deriv public market data."""
from __future__ import annotations

import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
import time

from trading.analysis import analyze, format_report
from trading.chart import build_svg, write_chart
from trading.market_data import DerivPublicData, MarketDataError
from trading.macro import format_context, get_context
from core import outcome


def _higher_timeframe_summary(provider: DerivPublicData, market: dict) -> str:
    ladders = {
        "1m": ("5m", "15m"), "5m": ("15m", "1h"),
        "15m": ("1h", "4h"), "30m": ("1h", "4h"),
        "1h": ("4h", "1d"), "4h": ("1d",), "1d": (),
    }
    base = str(market.get("timeframe") or "1h")
    frames = ladders.get(base, ())
    if not frames:
        return "Higher-timeframe check: no higher supported timeframe is available for the selected chart."

    def inspect(frame: str) -> tuple[str, str]:
        data = provider.candles_resolved(market["symbol"], market["display_name"], frame, bars=160)
        data["quote"] = market.get("quote")
        data["received_epoch"] = time.time()
        summary = analyze(data)
        digits = int(summary.get("digits", 5))
        trend = summary.get("technical_bias", "not available")
        sma20, sma50 = summary.get("sma20"), summary.get("sma50")
        averages = (f"SMA20 {sma20:.{digits}f} / SMA50 {sma50:.{digits}f}"
                    if sma20 is not None and sma50 is not None else "insufficient history for both averages")
        candle_time = summary.get("last_candle_utc", "unknown")
        return frame, f"{frame}: {trend}; completed candle {candle_time}; {averages}."

    rows: dict[str, str] = {}
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=len(frames), thread_name_prefix="jarvis-mtf") as pool:
        tasks = {pool.submit(inspect, frame): frame for frame in frames}
        for future in as_completed(tasks):
            frame = tasks[future]
            try:
                key, row = future.result()
                rows[key] = row
            except Exception as exc:
                errors[frame] = f"{frame}: unavailable ({type(exc).__name__}); no reading inferred."
    lines = ["Higher-timeframe cross-check (same Deriv feed; descriptive only):"]
    lines.extend(rows.get(frame, errors.get(frame, f"{frame}: unavailable.")) for frame in frames)
    return "\n".join(lines)


def market_assistant(parameters: dict, player=None, **_context) -> str:
    """Fetch public candles, show the chart promptly, then explain the data."""
    params = parameters or {}
    symbol = str(params.get("symbol") or "").strip()
    timeframe = str(params.get("timeframe") or "1h").strip().lower()
    want_chart = params.get("open_chart", True) is not False
    if not symbol:
        return "Which market should I open—for example EURUSD or a Deriv synthetic index?"
    try:
        provider = DerivPublicData()
        data = provider.candles(symbol, timeframe=timeframe, bars=180)
        result = analyze(data)
        technical_report = format_report(result)

        # Make the visual appear as soon as price history is ready. The more
        # expensive optional context below must not keep the chart hidden.
        chart_path = None
        chart_svg = None
        opened = False
        in_app = False
        if want_chart:
            chart_path = write_chart(result)
            chart_svg = build_svg(result)
            if player and callable(getattr(player, "show_market_chart", None)):
                try:
                    player.show_market_chart(result["instrument"], chart_svg, technical_report)
                    in_app = opened = True
                except Exception:
                    pass
            if not in_app:
                try:
                    opened = bool(webbrowser.open(chart_path.as_uri(), new=2))
                except Exception:
                    opened = False

        report_parts = [technical_report]
        returned_parts = [technical_report]
        include_mtf = params.get("multi_timeframe", False) is True
        if include_mtf:
            mtf_text = _higher_timeframe_summary(provider, data)
            report_parts.append(mtf_text)
            returned_parts.append(mtf_text)
        else:
            report_parts.append("Higher-timeframe cross-check was skipped at the user's request.")
        # Macro feeds are opt-in so a simple request to open a chart is not
        # delayed by multiple news/calendar sources.
        include_macro = params.get("include_macro", False) is True
        is_forex = str(data.get("symbol", "")).casefold().startswith("frx")
        if is_forex and include_macro:
            try:
                context = get_context(data["symbol"])
                macro_text = format_context(context)
                report_parts.append(macro_text)
                returned_parts.append(outcome.untrusted("official-macro-sources", macro_text[:12_000]))
            except Exception as exc:
                coverage = f"Official macro sources could not be collected ({type(exc).__name__}); no macro conclusion is available."
                report_parts.append(coverage)
                returned_parts.append(coverage)
        elif not is_forex:
            synthetic_note = (
                "Macro/news interpretation skipped: this is not a Deriv Forex symbol. "
                "Do not transfer currency-event narratives to a synthetic index."
            )
            report_parts.append(synthetic_note)
            returned_parts.append(synthetic_note)
        else:
            report_parts.append("Official macro context was not requested; no news-based conclusion is included.")

        display_report = "\n\n".join(report_parts)
        if player:
            try:
                # Update the already-open chart with the completed analysis.
                if in_app and chart_svg:
                    player.show_market_chart(result["instrument"], chart_svg, display_report)
                player.show_content(f"MARKET — {result['instrument']}", display_report)
                player.write_log(f"Adesuwa: Read-only market analysis prepared for {result['instrument']}.")
            except Exception:
                pass
        if want_chart:
            if in_app:
                where = "Chart opened in Adesuwa's market window."
            else:
                where = ("Chart opened in your default browser." if opened else
                         f"Chart saved locally at {chart_path}; the browser could not be opened automatically.")
            returned_parts.append(where)
        return "\n\n".join(returned_parts)
    except MarketDataError as exc:
        reason = str(exc)
        if "application id" in reason.casefold():
            reason = (
                "Deriv public market data is not configured because its App ID is missing. "
                "Register a public-data App ID, add it to config/trading.json as deriv_app_id "
                "or set DERIV_APP_ID, then restart Adesuwa. This is not a trading-account "
                "token. Do not suggest changing instruments; the feed needs configuration."
            )
        return outcome.failed("market_assistant", reason, symbol=symbol, timeframe=timeframe)
    except Exception as exc:
        return f"I could not complete the market analysis for {symbol} ({type(exc).__name__}). No trade was placed."


TOOL = {
    "name": "market_assistant",
    "tier": "core",
    "brief": "Open an asset chart and analyze it using public read-only market data; never place or manage trades.",
    "description": (
        "For any request to open, show, pull up, inspect, or analyze a supported Forex pair or Deriv synthetic index chart, call this tool. "
        "A chart-only request still means open the chart; do not wait for the user to also ask for analysis. "
        "Fetches public Deriv candles, opens a local read-only chart, and returns a deterministic technical summary. Optional higher-timeframe confirmation can be requested with multi_timeframe=true "
        "with conditional target/invalidation levels when the averages align. The output is a scenario, not a "
        "prediction, recommendation or trade instruction. This connector has NO trading/account authorization. "
        "When include_macro is requested for Forex, it also collects scheduled releases and recent headlines from official sources (no API key; source links are returned, consensus is never invented). This is off by default for faster chart responses. "
        "Source-feed failures are surfaced as coverage warnings. It still does not provide a consolidated Forex order book or market-wide Forex order flow; do not claim it does. "
        "For ambiguous instrument names, ask the user to clarify rather than guessing."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "symbol": {"type": "STRING", "description": "Instrument name, e.g. EURUSD or a Deriv synthetic index name/code."},
            "timeframe": {"type": "STRING", "description": "Chart timeframe: 1m, 5m, 15m, 30m, 1h, 4h, or 1d. Default 1h."},
            "open_chart": {"type": "BOOLEAN", "description": "Open the requested chart in the Adesuwa market window or browser. Default true."},
            "include_macro": {"type": "BOOLEAN", "description": "For Forex, also collect official macro calendar/RSS context; optional and off by default to keep chart requests fast."},
            "multi_timeframe": {"type": "BOOLEAN", "description": "Optionally compare the next higher chart timeframes using the same public feed. Default false for a faster first response."},
        },
        "required": ["symbol"],
    },
    "handler": market_assistant,
}
