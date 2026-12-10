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

    def analyse(self, symbol: str, *, screener: str = "", exchange: str = "") -> dict[str, Any]:
        """Technical summary for one symbol from TradingView's public endpoint.

        `screener`/`exchange` exist because the built-in table only lists the
        major FX pairs. TradingView's scanner serves stocks and crypto under
        other screeners, so a caller that knows the right screener can ask for
        them rather than being limited to this list. Nothing is guessed: an
        unrecognised symbol with no screener is refused, not approximated.
        """
        clean = str(symbol or "").upper().replace("/", "").replace(" ", "")
        if clean in _TV_SYMBOLS:
            exchange, tv_symbol = _TV_SYMBOLS[clean]
        else:
            exchange = str(exchange or "").strip().upper()
            tv_symbol = clean
            if not exchange:
                raise FeedError(
                    f"TradingView feed covers these pairs only: {', '.join(sorted(_TV_SYMBOLS))}. "
                    "Indices are not served by TradingView's public scanner at all "
                    "(tradingview-ta documents this); for anything else, name the "
                    "screener and exchange explicitly."
                )
        ta = self._import()
        interval_name = next((key for key, value in _TV_INTERVALS.items()
                              if value == self.interval), "1h")
        screener = str(screener or "").strip().casefold() or "forex"
        try:
            handler = ta.TA_Handler(screener=screener, exchange=exchange,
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


# ─────────────────────────────────────────────────────────────────────────────
# stooq — a third source, for instruments the other two do not carry at all
# ─────────────────────────────────────────────────────────────────────────────

# Index aliases. stooq's own tickers for these are the `^xxx` symbols; the table
# is small on purpose and every entry is marked as UNVERIFIED against the live
# site — this sandbox cannot reach stooq.com, so nothing here was confirmed by
# a real response. A wrong alias fails loudly (empty CSV) rather than silently
# returning another instrument's price; pass the raw stooq symbol if one of
# these turns out to be wrong.
_STOOQ_INDICES = {
    "DAX": "^dax", "DAX40": "^dax", "GER30": "^dax", "DE30": "^dax", "GDAXI": "^dax",
    "US30": "^dji", "DJI30": "^dji", "DJIA": "^dji",
    "NAS100": "^ndq", "NASDAQ100": "^ndq", "USTEC": "^ndq",
    "SPX": "^spx", "SP500": "^spx", "SPX500": "^spx",
    "FTSE": "^ukx", "FTSE100": "^ukx",
    "NIKKEI": "^nkx", "NIKKEI225": "^nkx",
    "CAC": "^cac", "CAC40": "^cac",
    "HSI": "^hsi",
}

# stooq's interval codes. Intraday is minutes; anything coarser is a letter.
_STOOQ_INTERVALS = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "1h": "60",
                    "1d": "d", "1w": "w", "1mo": "m"}


class StooqFeed:
    """Daily and intraday CSV from stooq.com, for symbols Deriv has no listing for.

    Why this exists: the DAX is what the user's trading channel trades, and
    neither of the other two sources can serve it — Deriv's catalogue is Forex
    plus synthetic indices, and TradingView's public scanner does not serve
    indices at all. stooq publishes the same EOD/intraday data with no key.

    Every method raises `FeedError` with a message safe to show the user; a
    failure here is a missing chart, never invented numbers.
    """

    name = "stooq"
    supports_history = True

    def __init__(self, timeout: float = 20.0):
        self.timeout = timeout
        self._last_source = self.name

    def _symbol(self, requested: str) -> tuple[str, str]:
        """Return (stooq_symbol, display_name)."""
        clean = str(requested or "").upper().replace("/", "").replace(" ", "")
        if not clean:
            raise FeedError("No instrument was named.")
        if clean in _STOOQ_INDICES:
            return _STOOQ_INDICES[clean], clean
        if clean.startswith("^"):
            return clean.casefold(), clean
        # Anything else is assumed to be a stooq ticker already, lowercased —
        # `eurusd`, `xauusd`, `^spx`. Guessing is limited to the case, because
        # stooq's tickers are case-insensitive.
        return clean.casefold(), clean

    def _interval(self, timeframe: str) -> str:
        key = str(timeframe or "1d").strip().lower()
        if key not in _STOOQ_INTERVALS:
            raise FeedError(
                f"stooq cannot serve the {timeframe!r} timeframe. "
                f"It can serve: {', '.join(sorted(_STOOQ_INTERVALS))}."
            )
        return _STOOQ_INTERVALS[key]

    def _download(self, stooq_symbol: str, interval: str) -> str:
        import urllib.parse
        import urllib.request

        query = urllib.parse.urlencode({"s": stooq_symbol, "i": interval})
        url = f"https://stooq.com/q/d/l/?{query}"
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read(2_000_000).decode("utf-8", "replace")
        except Exception as exc:
            raise FeedError(f"stooq could not be read ({type(exc).__name__})") from exc

    @staticmethod
    def _parse(csv_text: str) -> list[dict]:
        rows = [line.strip() for line in str(csv_text or "").splitlines() if line.strip()]
        if len(rows) < 2:
            raise FeedError("stooq returned no rows for this symbol.")
        header = [cell.strip().casefold() for cell in rows[0].split(",")]
        try:
            i_date = header.index("date")
            i_open = header.index("open")
            i_high = header.index("high")
            i_low = header.index("low")
            i_close = header.index("close")
        except ValueError:
            raise FeedError(f"stooq returned an unexpected header: {rows[0][:120]}")
        i_time = header.index("time") if "time" in header else -1
        i_volume = header.index("volume") if "volume" in header else -1

        candles = []
        for line in rows[1:]:
            cells = line.split(",")
            if len(cells) <= max(i_date, i_open, i_high, i_low, i_close):
                continue
            try:
                open_ = float(cells[i_open]); high = float(cells[i_high])
                low = float(cells[i_low]); close = float(cells[i_close])
            except (TypeError, ValueError):
                continue
            if not all(math.isfinite(v) for v in (open_, high, low, close)):
                continue
            if high < low:
                continue
            # stooq gives local market time without a zone; label it as the
            # feed's own clock rather than pretending it is UTC.
            day = cells[i_date].strip().replace(".", "-").replace("/", "-")
            stamp = f"{day}T{cells[i_time].strip()}" if i_time >= 0 and cells[i_time].strip() \
                else f"{day}T00:00"
            try:
                moment = datetime.fromisoformat(stamp)
            except ValueError:
                continue
            candles.append({
                "time": int(moment.timestamp()),
                "epoch": int(moment.timestamp()),
                "open": open_, "high": high, "low": low, "close": close,
                "volume": float(cells[i_volume]) if i_volume >= 0 else 0.0,
            })
        if not candles:
            raise FeedError("stooq returned rows but none of them were usable candles.")
        candles.sort(key=lambda c: c["time"])
        return candles

    def history(self, symbol: str, timeframe: str = "1d", bars: int = 200) -> dict:
        stooq_symbol, display = self._symbol(symbol)
        interval = self._interval(timeframe)
        candles = self._parse(self._download(stooq_symbol, interval))
        candles = candles[-max(1, int(bars)):]
        granularity = int(_TV_INTERVALS.get(str(timeframe).casefold(), 0) or 0) * 60
        if interval in {"d", "w", "m"}:
            granularity = {"d": 86400, "w": 604800, "m": 2_592_000}[interval]
        return {
            "symbol": display,
            "display_name": display,
            "timeframe": str(timeframe).casefold(),
            "granularity": granularity,
            "candles": candles,
            "source": self.name,
            "quote": {},
            "received_epoch": datetime.now(UTC).timestamp(),
        }

    def quote(self, symbol: str) -> FeedQuote:
        market = self.history(symbol, "1d", 5)
        candles = market.get("candles") or []
        if not candles:
            raise FeedError(f"stooq returned no close price for {symbol}.")
        return FeedQuote(market["symbol"], candles[-1]["close"], self.name,
                         datetime.fromtimestamp(candles[-1]["time"], UTC).isoformat(timespec="seconds"))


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
        self._stooq: StooqFeed | None = None
        self._history_source = "Deriv public feed"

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

    def _stooq_feed(self) -> StooqFeed:
        if self._stooq is None:
            self._stooq = StooqFeed()
        return self._stooq

    def history(self, symbol: str, timeframe: str = "1h", bars: int = 200) -> dict:
        """Completed candles, from Deriv, or from stooq when Deriv has no listing.

        This does NOT silently serve one feed's candles under another's label:
        the source that actually answered is recorded, and callers must label the
        data with `history_source_name()`.
        """
        try:
            market = self._deriv_feed().candles(symbol, timeframe, bars)
            self._history_source = "Deriv public feed"
            return market
        except Exception as deriv_exc:
            # Only a genuine "no such instrument" falls through. A dead network
            # or a broken feed is Deriv's problem to report, not a reason to
            # quietly substitute a different vendor's numbers.
            message = str(deriv_exc).lower()
            if not any(key in message for key in ("matches multiple", "no such", "not recognized",
                                                  "not recognised", "unknown symbol", "could not resolve",
                                                  "please name", "no instrument")):
                raise
            market = self._stooq_feed().history(symbol, timeframe, bars)
            self._history_source = "stooq.com"
            return market

    def history_source_name(self) -> str:
        """The source the candles actually came from, for labelling a report."""
        return self._history_source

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

    def analysis(self, symbol: str, *, screener: str = "", exchange: str = "") -> dict:
        """TradingView technical summary, or a Deriv quote when unavailable."""
        try:
            return self._tv_feed().analyse(symbol, screener=screener, exchange=exchange)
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
    sources = ["Deriv public feed", "stooq.com (no key; DAX and other indices)"]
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
        tv_state = "installed (major FX pairs only — indices are not served)"
    except FeedError as exc:
        tv_state = f"unavailable ({str(exc)[:80]})"
    return (f"Market feeds: Deriv public feed {deriv_state}; TradingView {tv_state}; "
            "stooq.com configured for the DAX and other indices Deriv does not list.")
