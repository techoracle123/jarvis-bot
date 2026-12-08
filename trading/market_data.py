"""Read-only market data adapter for Deriv's public WebSocket API.

This module intentionally implements only public market-data requests. It has no
account authorization, balance, proposal, buy, sell, or order-management code.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "trading.json"
_SUPPORTED_GRANULARITIES = {
    "1m": 60, "5m": 300, "15m": 900, "30m": 1800,
    "1h": 3600, "4h": 14400, "1d": 86400,
}
_SYMBOL_CACHE: list[dict] = []
_SYMBOL_CACHE_AT = 0.0
_SYMBOL_CACHE_LOCK = threading.Lock()
_SYMBOL_CACHE_TTL = 300.0
_FX_ALIASES = {
    "EURUSD": "frxEURUSD", "GBPUSD": "frxGBPUSD", "USDJPY": "frxUSDJPY",
    "USDCHF": "frxUSDCHF", "USDCAD": "frxUSDCAD", "AUDUSD": "frxAUDUSD",
    "NZDUSD": "frxNZDUSD", "EURGBP": "frxEURGBP", "EURJPY": "frxEURJPY",
}


class MarketDataError(RuntimeError):
    """A market-data request failed or returned unusable data."""


def _settings(config_path: Path | None = None) -> dict:
    path = config_path or DEFAULT_CONFIG
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        return {}


def get_app_id(config_path: Path | None = None) -> str:
    """Read the public Deriv application ID (not an account token)."""
    value = os.environ.get("DERIV_APP_ID", "").strip()
    if not value:
        value = str(_settings(config_path).get("deriv_app_id", "")).strip()
    if not value or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise MarketDataError(
            "Deriv market data needs an application ID. Add your Deriv App ID to "
            "config/trading.json or set DERIV_APP_ID. Do not enter an account token; "
            "this connector is public-data-only."
        )
    return value


def timeframe_seconds(timeframe: str) -> int:
    key = str(timeframe or "1h").strip().lower()
    if key not in _SUPPORTED_GRANULARITIES:
        choices = ", ".join(_SUPPORTED_GRANULARITIES)
        raise MarketDataError(f"Unsupported timeframe '{key}'. Choose one of: {choices}.")
    return _SUPPORTED_GRANULARITIES[key]


def _run_request(payload: dict, app_id: str, timeout: float = 15.0) -> dict:
    """Make one bounded public WebSocket request; reject API errors explicitly."""
    try:
        import websockets
    except ImportError as exc:
        raise MarketDataError("The WebSocket dependency is missing. Run setup.py first.") from exc

    async def request() -> dict:
        uri = "wss://ws.derivws.com/websockets/v3?" + urlencode({"app_id": app_id})
        try:
            async with websockets.connect(
                uri, open_timeout=timeout, close_timeout=2,
                ping_interval=20, ping_timeout=20, max_size=2_000_000,
            ) as socket:
                await socket.send(json.dumps(payload))
                while True:
                    raw = await asyncio.wait_for(socket.recv(), timeout=timeout)
                    response = json.loads(raw)
                    if not isinstance(response, dict):
                        continue
                    if response.get("error"):
                        err = response["error"]
                        message = str(err.get("message") or "Deriv returned an API error")
                        code = str(err.get("code") or "")
                        raise MarketDataError(f"{message}" + (f" ({code})" if code else ""))
                    expected = {
                        "active_symbols": "active_symbols",
                        "ticks_history": "candles",
                        "ticks": "tick",
                    }.get(next(iter(payload), ""))
                    if (response.get("req_id") == payload.get("req_id")
                            or response.get("msg_type") == expected):
                        return response
        except MarketDataError:
            raise
        except asyncio.TimeoutError as exc:
            raise MarketDataError("Deriv did not respond before the market-data timeout.") from exc
        except Exception as exc:
            raise MarketDataError(f"Could not reach Deriv market data ({type(exc).__name__}).") from exc

    try:
        return asyncio.run(request())
    except RuntimeError as exc:
        # The assistant dispatches tools on worker threads. Keep a clear failure
        # if a caller nevertheless invokes this synchronous adapter in an event loop.
        if "asyncio.run() cannot be called" in str(exc):
            raise MarketDataError("Market data must be requested from a worker thread.") from exc
        raise


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


class DerivPublicData:
    """Small read-only client for public quotes and historical candles."""

    def __init__(self, app_id: str | None = None, config_path: Path | None = None):
        self.app_id = app_id or get_app_id(config_path)
        self.config_path = config_path

    def active_symbols(self) -> list[dict]:
        global _SYMBOL_CACHE, _SYMBOL_CACHE_AT
        with _SYMBOL_CACHE_LOCK:
            if _SYMBOL_CACHE and time.monotonic() - _SYMBOL_CACHE_AT < _SYMBOL_CACHE_TTL:
                return [dict(row) for row in _SYMBOL_CACHE]
        response = _run_request(
            {"active_symbols": "brief", "product_type": "basic", "req_id": 1},
            self.app_id,
        )
        rows = response.get("active_symbols") or response.get("symbols") or []
        if not isinstance(rows, list):
            raise MarketDataError("Deriv returned an unexpected active-symbols response.")
        clean = [row for row in rows if isinstance(row, dict)]
        with _SYMBOL_CACHE_LOCK:
            _SYMBOL_CACHE, _SYMBOL_CACHE_AT = [dict(row) for row in clean], time.monotonic()
        return clean

    def resolve_symbol(self, requested: str) -> tuple[str, str]:
        name = " ".join(str(requested or "").strip().split())
        if not name:
            raise MarketDataError("Please name an instrument, such as EURUSD or Volatility 75.")
        key = _norm(name)
        aliases = {**_FX_ALIASES}
        rows: list[dict] = []
        try:
            rows = self.active_symbols()
        except MarketDataError:
            # Known codes remain usable if the symbol catalogue is temporarily down.
            # A display-name search, however, requires the authoritative catalogue.
            if key not in {_norm(k) for k in aliases} and not re.fullmatch(r"[A-Za-z0-9_]{2,30}", name):
                raise

        for row in rows:
            symbol = str(row.get("symbol") or "")
            display = str(row.get("display_name") or row.get("name") or symbol)
            if key in (_norm(symbol), _norm(display)):
                return symbol, display
        exact = [r for r in rows if key and (
            key in _norm(r.get("display_name", "")) or key in _norm(r.get("symbol", ""))
        )]
        if len(exact) == 1:
            row = exact[0]
            return str(row.get("symbol") or ""), str(row.get("display_name") or row.get("symbol") or name)
        if len(exact) > 1:
            names = ", ".join(str(r.get("display_name") or r.get("symbol")) for r in exact[:8])
            raise MarketDataError(f"'{name}' matches multiple instruments: {names}. Please be more specific.")

        alias = aliases.get(key)
        if alias:
            return alias, name
        if re.fullmatch(r"[A-Za-z0-9_]{2,30}", name):
            return name, name
        raise MarketDataError(f"I could not match '{name}' to an active Deriv market symbol.")

    def quote(self, symbol: str) -> dict:
        """Fetch one public tick; no subscription is left open."""
        response = _run_request({"ticks": symbol, "req_id": 3}, self.app_id)
        tick = response.get("tick")
        if not isinstance(tick, dict) or tick.get("quote") is None:
            raise MarketDataError(f"Deriv returned no current quote for {symbol}.")
        try:
            return {"quote": float(tick["quote"]), "epoch": int(tick.get("epoch") or 0),
                    "pip_size": int(tick.get("pip_size") or 0)}
        except (TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError(f"Deriv returned an invalid quote for {symbol}.") from exc

    def candles(self, requested_symbol: str, timeframe: str = "1h", bars: int = 180) -> dict:
        symbol, display = self.resolve_symbol(requested_symbol)
        # Historical candles and the current quote are independent public reads.
        # Fetch them concurrently after resolving the symbol to remove one full
        # network round-trip from every chart request.
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="market-data") as pool:
            candles_future = pool.submit(self.candles_resolved, symbol, display, timeframe, bars)
            quote_future = pool.submit(self.quote, symbol)
            result = candles_future.result()
            result["quote"] = quote_future.result()
        result["received_epoch"] = time.time()
        return result

    def candles_resolved(self, symbol: str, display: str, timeframe: str = "1h", bars: int = 180) -> dict:
        """Fetch another timeframe for a previously validated active symbol."""
        if not re.fullmatch(r"[A-Za-z0-9_]{2,30}", str(symbol or "")):
            raise MarketDataError("Refusing an invalid market symbol.")
        granularity = timeframe_seconds(timeframe)
        count = max(60, min(500, int(bars)))
        response = _run_request({
            "ticks_history": symbol,
            "adjust_start_time": 1,
            "count": count,
            "end": "latest",
            "start": 1,
            "style": "candles",
            "granularity": granularity,
            "req_id": 2,
        }, self.app_id)
        raw = response.get("candles")
        if not isinstance(raw, list) or not raw:
            raise MarketDataError(f"Deriv returned no candles for {display} ({timeframe}).")
        candles = []
        for item in raw:
            try:
                epoch = int(item["epoch"])
                o, h, low, c = (float(item[k]) for k in ("open", "high", "low", "close"))
                if not all(map(lambda n: n == n and abs(n) != float("inf"), (o, h, low, c))):
                    continue
                if h < max(o, c, low) or low > min(o, c, h):
                    continue
                candles.append({"epoch": epoch, "open": o, "high": h, "low": low, "close": c})
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        candles.sort(key=lambda candle: candle["epoch"])
        if len(candles) < 3:
            raise MarketDataError(f"Deriv returned too few valid candles for {display}.")
        return {
            "symbol": symbol,
            "display_name": display,
            "timeframe": timeframe,
            "granularity": granularity,
            "candles": candles,
            "source": "Deriv public market-data API",
            "received_epoch": __import__("time").time(),
        }
