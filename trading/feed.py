"""Market data feeds: Deriv's public WebSocket, and TradingView as an alternative.

Why a second feed
------------------
The user asked for TradingView as an alternative to Deriv. TradingView has no
public REST endpoint that returns historical candles without an account, but
`tradingview-ta` wraps its public technical-analysis and candle endpoints. This
module treats it as an *optional* source: if the package or the network is
missing, every caller gets a clear exception instead of a silent fallback, so
the interface can say "TradingView is unavailable" rather than showing an empty
chart and calling it data.

Deriv remains the primary source because its feed is live and unambiguous.
Neither feed can place an order, and nothing here authorises a broker.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from trading.market_data import DerivPublicData

# TradingView scanner/exchange codes. Only markets TradingView actually serves.
_TV_SYMBOLS = {
    "EURUSD": ("FOREX", "EURUSD"), "GBPUSD": ("FOREX", "GBPUSD"),
    "USDJPY": ("FOREX", "USDJPY"), "AUDUSD": ("FOREX", "AUDUSD"),
    "USDCAD": ("FOREX", "USDCAD"), "USDCHF": ("FOREX", "USDCHF"),
    "NZDUSD": ("FOREX", "NZDUSD"), "EURGBP": ("FOREX", "EURGBP"),
    "EURJPY": ("FOREX", "EURJPY"), "GBPJPY": ("FOREX", "GBPJPY"),
}

# TradingView-ta interval strings mapped to minutes.
_TV_INTERVALS = {
    "1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "2h": 120,
    "4h": 240, "1d": 1440, "1w": 10080,
}

SUPPORTED_INTERVALS = tuple(_TV_INTERVALS)


class FeedError(RuntimeError):
    """A feed could not be read. Carries a message safe to show the user."""


@dataclass(frozen=True)
class FeedQuote:
    symbol: str
    last: float | None
    source: str
    as_of: str


def _safe_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except TypeError as exc:                      # missing/invalid argument
        raise FeedError(f"the feed rejected the request: {exc}") from exc
    except Exception as exc:                      # network, package, parsing
        raise FeedError(f"{type(exc).__name__}: {exc}") from exc


class TradingViewFeed:
    """Thin, read-only wrapper over `tradingview-ta`.

    Import is lazy: the package is optional and must not break the app for
    someone who has not installed it.
    """

    name = "TradingView"
    supports_history = False   # no account-free historical candles

    def __init__(self, interval: str = "1h", exchange: str = "FOREX"):
        self.interval = _TV_INTERVALS.get(interval, 60)
        self.exchange = exchange or "FOREX"

    def _import(self):
        try:
            import tradingview_ta
        except ImportError as exc:
            raise FeedError(
                "the TradingView package is not installed in this environment "
                "(install `tradingview-ta` to use it)"
            ) from exc
        return tradingview_ta

    def analyse(self, symbol: str) -> dict[str, Any]:
        """Technical summary for one symbol from TradingView's public endpoint."""
        clean = str(symbol or "").upper().replace("/", "").replace(" ", "")
        if clean not in _TV_SYMBOLS:
            raise FeedError(
                f"TradingView feed covers these pairs only: {', '.join(sorted(_TV_SYMBOLS))}. "
                "Use the Deriv feed for other instruments."
            )
        exchange, tv_symbol = _TV_SYMBOLS[clean]
        ta = self._import()
        interval_name = next((key for key, value in _TV_INTERVALS.items()
                              if value == self.interval), "1h")
        try:
            handler = ta.TA_Handler(screener="forex", exchange=exchange,
                                    symbol=tv_symbol, interval=interval_name,
                                    timeout=20)
            summary = _safe_call(handler.get_analysis)
        except FeedError:
            raise
        except Exception as exc:
            raise FeedError(f"TradingView returned no analysis ({type(exc).__name__}: {exc})") from exc
        if summary is None:
            raise FeedError("TradingView returned no analysis for this symbol.")
        # Different package versions expose the recommendation under different
        # attribute names; read whichever exist and say so if none do.
        indicators = dict(getattr(summary, "indicators", {}) or {})
        counts = {
            "buy": int(getattr(summary, "buy", 0) or 0),
            "sell": int(getattr(summary, "sell", 0) or 0),
            "neutral": int(getattr(summary, "neutral", 0) or 0),
        }
        summary_text = str(getattr(summary, "summary", "") or "").upper()
        if summary_text in {"BUY", "STRONG_BUY", "SELL", "STRONG_SELL", "NEUTRAL"}:
            recommendation = summary_text
        elif any(counts.values()):
            total = sum(counts.values()) or 1
            recommendation = counts["buy"] / total - counts["sell"] / total
        else:
            recommendation = None
        return {
            "symbol": clean,
            "source": self.name,
            "interval": interval_name,
            "recommend": recommendation,
            "recommend_counts": counts,
            "recommend_text": summary_text or None,
            "indicators": indicators,
            "oscillators": dict(getattr(summary, "oscillators", {}) or {}),
            "moving_averages": dict(getattr(summary, "moving_averages", {}) or {}),
            "last": _as_float(indicators.get("close")),
            "open": _as_float(indicators.get("open")),
            "high": _as_float(indicators.get("high")),
            "low": _as_float(indicators.get("low")),
            "volume": _as_float(indicators.get("volume")),
            "as_of": datetime.now(UTC).isoformat(timespec="seconds"),
        }


def _as_float(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _indicator_table(analysis: dict) -> list[tuple[str, str]]:
    indicators = dict(analysis.get("indicators") or {})
    indicators.update(analysis.get("oscillators") or {})
    indicators.update(analysis.get("moving_averages") or {})
    wanted = ("RSI", "RSI[1]", "RSI[1]", "MACD.macd", "MACD.signal", "EMA20", "EMA50",
              "EMA200", "SMA20", "SMA50", "ATR", "Stoch.K", "ADX", "CCI", "AO", "close")
    rows = []
    for key in wanted:
        value = _as_float(indicators.get(key))
        if value is None:
            continue
        rows.append((key, f"{value:.5f}" if abs(value) < 1 else f"{value:.4f}"))
    return rows


def format_analysis(analysis: dict) -> str:
    """A short, structured read of a TradingView analysis."""
    if analysis.get("error"):
        return f"{analysis.get('source', 'Feed')} could not be read: {analysis['error']}"
    recommendation = analysis.get("recommend")
    label = "n/a"
    score_text = ""
    if isinstance(recommendation, (int, float)):
        label = ("strong buy" if recommendation >= 0.5 else "buy" if recommendation > 0.1
                 else "strong sell" if recommendation <= -0.5 else "sell" if recommendation < -0.1
                 else "neutral")
        score_text = f" (score {recommendation:+.2f})"
    elif isinstance(recommendation, str):
        label = recommendation.replace("_", " ").lower()
    lines = [
        f"TRADINGVIEW — {analysis['symbol']} · {analysis.get('interval')} · {analysis.get('as_of', '')}",
        f"Recommendation: {label}{score_text}",
    ]
    rows = _indicator_table(analysis)
    if rows:
        lines.append("Indicators: " + " · ".join(f"{key} {value}" for key, value in rows[:6]))
    lines.append("A recommendation is a screen, not a forecast. No orders are placed.")
    return "\n".join(lines)


class MarketFeed:
    """A feed that can answer from Deriv, or from TradingView when asked.

    `preferred` selects the source for quote-only reads. History and structural
    analysis always come from Deriv, because TradingView's public endpoints do
    not expose account-free historical candles; the interface says so rather
    than substituting a made-up series.
    """

    def __init__(self, preferred: str = "deriv"):
        self.preferred = "tradingview" if str(preferred).casefold().startswith("trad") else "deriv"
        self._deriv: DerivPublicData | None = None
        self._tv: TradingViewFeed | None = None

    def _deriv_feed(self) -> DerivPublicData:
        if self._deriv is None:
            self._deriv = DerivPublicData()
        return self._deriv

    def _tv_feed(self) -> TradingViewFeed:
        if self._tv is None:
            self._tv = TradingViewFeed()
        return self._tv

    def source_name(self) -> str:
        return "TradingView" if self.preferred == "tradingview" else "Deriv public feed"

    def history(self, symbol: str, timeframe: str = "1h", bars: int = 200) -> dict:
        """Completed candles. Only Deriv provides history.

        This does NOT silently serve Deriv candles under a TradingView label.
        `source_name()` describes the quote source; callers that label the data
        must use `history_source_name()`, which is always Deriv.
        """
        return self._deriv_feed().candles(symbol, timeframe, bars)

    def history_source_name(self) -> str:
        """The source the candles actually came from, for labelling a report."""
        return "Deriv public feed"

    def quote(self, symbol: str) -> FeedQuote:
        clean = str(symbol or "").upper()
        if self.preferred == "tradingview":
            analysis = self._tv_feed().analyse(clean)
            last = analysis.get("last")
            if last is None:
                raise FeedError("TradingView returned no close price for this symbol.")
            return FeedQuote(clean, last, "TradingView", analysis.get("as_of", ""))
        market = self._deriv_feed().candles(clean, "1h", 5)
        quote = market.get("quote") or {}
        last = _as_float(quote.get("quote"))
        if last is None:
            raise FeedError(f"Deriv returned no quote for {clean}.")
        return FeedQuote(market.get("symbol", clean), last, "Deriv public feed", "")

    def analysis(self, symbol: str) -> dict:
        """TradingView technical summary, or a Deriv quote when unavailable."""
        try:
            return self._tv_feed().analyse(symbol)
        except FeedError as exc:
            try:
                quote = self.quote(symbol)
                return {"symbol": quote.symbol, "source": quote.source, "last": quote.last,
                        "error": str(exc)}
            except Exception:
                return {"symbol": str(symbol or "").upper(), "source": "none",
                        "error": str(exc)}


def available_sources() -> list[str]:
    """Sources that can actually be used right now, checked without raising."""
    sources = ["Deriv public feed"]
    try:
        TradingViewFeed()._import()
        sources.append("TradingView")
    except FeedError:
        pass
    return sources


def describe_sources() -> str:
    """Human-readable availability, for diagnostics and the interface."""
    deriv = DerivPublicData()
    try:
        deriv.active_symbols()
        deriv_state = "reachable"
    except Exception as exc:
        deriv_state = f"unreachable ({type(exc).__name__})"
    try:
        TradingViewFeed()._import()
        tv_state = "installed"
    except FeedError as exc:
        tv_state = f"unavailable ({str(exc)[:80]})"
    return f"Market feeds: Deriv public feed {deriv_state}; TradingView {tv_state}."
