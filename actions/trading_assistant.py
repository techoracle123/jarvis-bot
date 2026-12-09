"""Read-only voice-driven market assistant using Deriv public market data."""
from __future__ import annotations

import asyncio
import json
import math
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed

from trading.analysis import analyze, format_report
from trading.chart import build_svg, write_chart
from trading.market_data import DerivPublicData, MarketDataError
from trading.macro import format_context, get_context
from core import outcome


_LIVE_WATCHER_LOCK = threading.Lock()
_LIVE_WATCHER = None


class _LiveQuoteWatcher:
    """Keep the in-app quote line current while its chart window is open.

    Candle history and indicator levels remain the verified snapshot from the
    chart request; this stream updates only the current quote, never invents new
    OHLC bars or recalculates a scenario from ticks alone.
    """

    def __init__(self, provider, market: dict, supplemental: str, player):
        self._provider = provider
        self._market = dict(market)
        self._base_result = analyze(self._market)
        self._supplemental = supplemental.strip()
        self._player = player
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._thread_main, daemon=True,
                                        name="DerivLiveQuote")

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _thread_main(self) -> None:
        delay = 1.0
        while not self._stop.is_set():
            try:
                asyncio.run(self._listen_once())
                delay = 1.0
            except Exception as exc:
                if self._stop.is_set():
                    break
                try:
                    self._player.write_log(
                        f"SYS: Live quote updates paused ({type(exc).__name__}); "
                        "the last chart snapshot remains visible.")
                except Exception:
                    pass
                self._stop.wait(delay)
                delay = min(30.0, delay * 2.0)

    async def _listen_once(self) -> None:
        import websockets
        uri = self._provider.ws_url
        async with websockets.connect(uri, open_timeout=12, close_timeout=2,
                                      ping_interval=20, ping_timeout=20,
                                      max_size=2_000_000) as socket:
            await socket.send(json.dumps({
                "ticks": self._market["symbol"], "subscribe": 1, "req_id": 4,
            }))
            last_draw = 0.0
            while not self._stop.is_set():
                try:
                    raw = await asyncio.wait_for(socket.recv(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                response = json.loads(raw)
                if not isinstance(response, dict):
                    continue
                if response.get("error"):
                    err = response["error"]
                    raise RuntimeError(str(err.get("message") or "Deriv tick stream failed"))
                tick = response.get("tick")
                if not isinstance(tick, dict) or tick.get("quote") is None:
                    continue
                now = time.time()
                if now - last_draw < 0.5:
                    continue
                try:
                    quote = float(tick["quote"])
                    epoch = int(tick.get("epoch") or 0)
                    if not math.isfinite(quote) or quote <= 0 or epoch <= 0:
                        continue
                except (TypeError, ValueError, OverflowError):
                    continue
                try:
                    pip_size = int(tick.get("pip_size") or self._base_result["digits"])
                except (TypeError, ValueError, OverflowError):
                    pip_size = int(self._base_result["digits"])
                live_result = dict(self._base_result)
                live_result.update({
                    "current_quote": quote,
                    "quote_epoch": epoch,
                    "quote_age_seconds": max(0.0, now - epoch),
                    "quote_fresh": now - epoch <= 120,
                    "received_epoch": now,
                    "digits": pip_size,
                })
                svg = build_svg(live_result)
                report = format_report(live_result)
                if self._supplemental:
                    report += "\n\n" + self._supplemental
                report += (
                    "\n\nLive tick stream is active. The quote marker updates as ticks "
                    "arrive; candle history and technical levels remain the original "
                    "snapshot until a new analysis is requested."
                )
                self._player.show_market_chart(
                    live_result["instrument"], svg, report)
                last_draw = now


def stop_live_updates() -> None:
    """Stop the active Deriv quote stream, if one is running."""
    global _LIVE_WATCHER
    with _LIVE_WATCHER_LOCK:
        watcher, _LIVE_WATCHER = _LIVE_WATCHER, None
    if watcher is not None:
        watcher.stop()


def _start_live_updates(provider, market: dict, supplemental: str, player) -> bool:
    """Start public quote ticks only when an app ID and in-app chart exist."""
    global _LIVE_WATCHER
    ws_url = str(getattr(provider, "ws_url", ""))
    if (not player or not callable(getattr(player, "show_market_chart", None))
            or not ws_url.startswith("wss://")):
        return False
    stop_live_updates()
    watcher = _LiveQuoteWatcher(provider, market, supplemental, player)
    with _LIVE_WATCHER_LOCK:
        _LIVE_WATCHER = watcher
    try:
        watcher.start()
    except RuntimeError:
        with _LIVE_WATCHER_LOCK:
            if _LIVE_WATCHER is watcher:
                _LIVE_WATCHER = None
        return False
    return True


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
        live_requested = params.get("live_updates", True) is not False
        live_started = False
        if want_chart and in_app and live_requested:
            live_started = _start_live_updates(provider, data, display_report, player)
            if live_started:
                display_report += (
                    "\n\nConnecting to Deriv's public live-tick feed. "
                    "Only the quote marker updates; candles and technical levels "
                    "remain the fetched snapshot. Close the chart to stop updates."
                )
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
        return outcome.failed("market_assistant", str(exc), symbol=symbol, timeframe=timeframe)
    except Exception as exc:
        return f"I could not complete the market analysis for {symbol} ({type(exc).__name__}). No trade was placed."


TOOL = {
    "name": "market_assistant",
    "tier": "core",
    "brief": "Open an asset chart and analyze it using public read-only market data; never place or manage trades.",
    "description": (
        "For any request to open, show, pull up, inspect, or analyze a supported Forex pair or Deriv synthetic index chart, call this tool. "
        "A chart-only request still means open the chart; do not wait for the user to also ask for analysis. "
        "Fetches public Deriv candles, opens a local read-only chart, and returns a deterministic technical summary. The in-app chart subscribes to Deriv's public tick WebSocket by default: only the live quote marker updates, while candle history and technical levels remain the fetched snapshot; set live_updates=false for a one-time view. The subscription ends when the chart closes. Optional higher-timeframe confirmation can be requested with multi_timeframe=true "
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
            "live_updates": {"type": "BOOLEAN", "description": "Keep the in-app chart's quote marker updated from Deriv's public tick stream while the chart remains open. Candle history is not streamed or changed. Default true; set false for a one-time snapshot."},
        },
        "required": ["symbol"],
    },
    "handler": market_assistant,
}
