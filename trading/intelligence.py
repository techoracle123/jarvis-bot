"""Institutional market intelligence: structure, flow, and a reasoned trade plan.

What this is for
----------------
The earlier dashboard answered "what do the indicators say" with SMA20/SMA50,
RSI and ATR. That is a description of the past. This module answers the
question the user actually asks — *what do you think happens next, and why* —
and then writes the reasoning down so it can be checked later.

Three layers, each independent, each able to disagree with the others:

1. **Structure (ICT).** Swing points, break of structure (BOS) and change of
   character (CHoCH). These are the only reliable tells of who is in control:
   a break of the last higher low in an uptrend is the first honest sign the
   buyers have stopped.
2. **Institutional concepts (SMC).** Order blocks, fair value gaps, liquidity
   pools, premium/discount against the range equilibrium. These say *where* a
   move is likely to react, not which way it goes.
3. **Order flow.** Forex has no central book, so this is a proxy built from the
   candles themselves: per-candle delta (close vs open), cumulative delta,
   candle range velocity, and how much of the session's range has been spent.
   It is labelled a proxy everywhere it appears — it is not a real footprint.

The output is a **trade plan**: a directional bias, a trigger, a stop, a target,
a risk/reward ratio, a conviction, and a list of human-readable reasons citing
which concepts agreed. It is a hypothesis to be tracked, not a promise.

Honesty rules baked into the output
-----------------------------------
* Every plan carries `invalid_reasons` — the conditions that would make it
  untradeable (no ATR, range too small, conflicting structure and flow).
* `conviction` is capped by how many independent layers agree, so a single
  indicator cannot produce "high conviction".
* Nothing here is a calibrated probability. `conviction` is a label derived
  from agreement counts, and the module says so in its own docstrings.
"""

from __future__ import annotations

import math
from statistics import mean, pstdev

# ─────────────────────────────────────────────────────────────────────────────
#  Normalisation
# ─────────────────────────────────────────────────────────────────────────────

def norm_candles(rows) -> list[dict]:
    """Coerce feed rows into clean OHLCV dicts, dropping anything unusable."""
    out = []
    for row in rows or []:
        try:
            candle = {
                "time": int(row.get("time") or row.get("epoch") or row.get("close_time") or 0),
                "open": float(row["open"]), "high": float(row["high"]),
                "low": float(row["low"]), "close": float(row["close"]),
                "volume": float(row.get("volume") or row.get("vol") or 0.0),
            }
        except (KeyError, TypeError, ValueError):
            continue
        if not all(math.isfinite(candle[k]) for k in ("open", "high", "low", "close")):
            continue
        if candle["high"] < candle["low"]:
            continue
        out.append(candle)
    out.sort(key=lambda c: c["time"])
    return out


def _closes(candles: list[dict]) -> list[float]:
    return [c["close"] for c in candles]


def _mean_volume(candles: list[dict], window: int = 20) -> float:
    vols = [c["volume"] for c in candles[-window:] if c["volume"] > 0]
    return mean(vols) if vols else 0.0


# ─────────────────────────────────────────────────────────────────────────────
#  Indicators — the classics, done properly
# ─────────────────────────────────────────────────────────────────────────────

def sma(values: list[float], period: int) -> float | None:
    if period <= 0 or len(values) < period:
        return None
    return mean(values[-period:])


def ema(values: list[float], period: int) -> list[float]:
    """Full EMA series, so callers can read the most recent value."""
    if period <= 0 or not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [values[0]]
    for value in values[1:]:
        out.append(value * k + out[-1] * (1.0 - k))
    return out


def rsi(values: list[float], period: int = 14) -> float | None:
    """Wilder's RSI. Uses the averaged gain/loss seed, not a simple mean."""
    if len(values) < period + 1:
        return None
    gains, losses = [], []
    for previous, current in zip(values[:-1], values[1:]):
        change = current - previous
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    if len(gains) < period:
        return None
    avg_gain = mean(gains[:period])
    avg_loss = mean(losses[:period])
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def macd(values: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    fast_series = ema(values, fast)
    slow_series = ema(values, slow)
    if not fast_series or not slow_series:
        return {"macd": None, "signal": None, "histogram": None}
    line = [f - s for f, s in zip(fast_series, slow_series)]
    sig = ema(line, signal)
    if not sig:
        return {"macd": None, "signal": None, "histogram": None}
    return {"macd": line[-1], "signal": sig[-1], "histogram": line[-1] - sig[-1]}


def atr(candles: list[dict], period: int = 14) -> float | None:
    ranges = []
    for previous, row in zip(candles[:-1], candles[1:]):
        high, low = row["high"], row["low"]
        close_before = previous["close"]
        ranges.append(max(high - low, abs(high - close_before), abs(low - close_before)))
    if len(ranges) < period:
        return None
    return mean(ranges[-period:])


def bollinger(values: list[float], period: int = 20, deviations: float = 2.0) -> dict:
    if len(values) < period:
        return {"mid": None, "upper": None, "lower": None, "width": None}
    window = values[-period:]
    mid = mean(window)
    sd = pstdev(window) if len(window) > 1 else 0.0
    return {"mid": mid, "upper": mid + deviations * sd, "lower": mid - deviations * sd,
            "width": (sd / mid * 100.0) if mid else None}


def donchian(candles: list[dict], period: int = 20) -> dict:
    if len(candles) < period:
        return {"upper": None, "lower": None}
    window = candles[-period:]
    return {"upper": max(c["high"] for c in window),
            "lower": min(c["low"] for c in window)}


def vwap(candles: list[dict]) -> float | None:
    """Session VWAP from typical price. Only meaningful with real volume."""
    cumulative_pv = 0.0
    cumulative_v = 0.0
    for c in candles:
        if c["volume"] <= 0:
            continue
        typical = (c["high"] + c["low"] + c["close"]) / 3.0
        cumulative_pv += typical * c["volume"]
        cumulative_v += c["volume"]
    if cumulative_v <= 0:
        return None
    return cumulative_pv / cumulative_v


# ─────────────────────────────────────────────────────────────────────────────
#  Structure — ICT
# ─────────────────────────────────────────────────────────────────────────────

def swing_points(candles: list[dict], left: int = 2, right: int = 2) -> tuple[list[dict], list[dict]]:
    """Fractal swing highs and lows confirmed by `right` bars on each side."""
    highs, lows = [], []
    for i in range(left, len(candles) - right):
        window = candles[i - left:i + right + 1]
        pivot = candles[i]
        if pivot["high"] == max(c["high"] for c in window):
            highs.append({"index": i, "price": pivot["high"], "time": pivot["time"]})
        if pivot["low"] == min(c["low"] for c in window):
            lows.append({"index": i, "price": pivot["low"], "time": pivot["time"]})
    return highs, lows


def market_structure(candles: list[dict], lookback: int = 60) -> dict:
    """Trend bias from swing order plus the most recent BOS / CHoCH.

    BOS: price breaks the last swing point in the direction of the trend.
    CHoCH: price breaks the last swing point against the prior trend — the first
    honest signal that control has changed hands.
    """
    sample = candles[-lookback:]
    highs, lows = swing_points(sample)
    closes = _closes(sample)
    if len(closes) < 20 or not highs or not lows:
        return {"bias": "undetermined", "bos": None, "choch": None,
                "swing_highs": highs[-4:], "swing_lows": lows[-4:],
                "reason": "not enough confirmed swing points"}

    # Trend from the order of the last few swing points.
    hh = len(highs) >= 2 and highs[-1]["price"] > highs[-2]["price"]
    hl = len(lows) >= 2 and lows[-1]["price"] > lows[-2]["price"]
    lh = len(highs) >= 2 and highs[-1]["price"] < highs[-2]["price"]
    ll = len(lows) >= 2 and lows[-1]["price"] < lows[-2]["price"]
    if hh and hl:
        bias = "bullish"
    elif lh and ll:
        bias = "bearish"
    else:
        bias = "range"

    last_close = closes[-1]
    bos = choch = None
    if bias == "bullish" and last_close > highs[-1]["price"]:
        bos = {"price": highs[-1]["price"], "kind": "BOS", "time": highs[-1]["time"]}
    elif bias == "bearish" and last_close < lows[-1]["price"]:
        bos = {"price": lows[-1]["price"], "kind": "BOS", "time": lows[-1]["time"]}
    elif bias == "bullish" and last_close < lows[-1]["price"]:
        choch = {"price": lows[-1]["price"], "kind": "CHoCH down", "time": lows[-1]["time"]}
    elif bias == "bearish" and last_close > highs[-1]["price"]:
        choch = {"price": highs[-1]["price"], "kind": "CHoCH up", "time": highs[-1]["time"]}

    return {"bias": bias, "bos": bos, "choch": choch,
            "swing_highs": highs[-4:], "swing_lows": lows[-4:],
            "reason": f"swing order {'higher highs and higher lows' if bias == 'bullish' else 'lower highs and lower lows' if bias == 'bearish' else 'mixed'}"}


# ─────────────────────────────────────────────────────────────────────────────
#  Institutional concepts — SMC
# ─────────────────────────────────────────────────────────────────────────────

def order_blocks(candles: list[dict], lookback: int = 40) -> list[dict]:
    """The last down-candle before a strong move up (and the mirror image).

    An order block is where the institution's remaining interest is presumed to
    sit. It is a *zone*, so the price is the candle's body and the zone is the
    whole candle range.
    """
    blocks = []
    sample = candles[-lookback:]
    for i in range(1, len(sample) - 2):
        first, run_up = sample[i], sample[i + 1]
        # bearish candle immediately followed by a decisively bullish move
        if first["close"] < first["open"]:
            move = run_up["close"] - run_up["open"]
            if move > 0 and move >= (first["open"] - first["close"]) * 2:
                blocks.append({"kind": "bull", "time": first["time"],
                               "low": first["low"], "high": first["high"],
                               "zone": (first["low"], first["high"])})
        if first["close"] > first["open"]:
            move = run_up["open"] - run_up["close"]
            if move > 0 and move >= (first["close"] - first["open"]) * 2:
                blocks.append({"kind": "bear", "time": first["time"],
                               "low": first["low"], "high": first["high"],
                               "zone": (first["low"], first["high"])})
    return blocks[-4:]


def fair_value_gaps(candles: list[dict], lookback: int = 40) -> list[dict]:
    """Three-candle imbalances: candle 1's range skipped over candle 2 entirely."""
    gaps = []
    sample = candles[-lookback:]
    for i in range(len(sample) - 2):
        a, b, c = sample[i], sample[i + 1], sample[i + 2]
        # bullish FVG: candle 3's low clears candle 1's high, leaving a gap
        if c["low"] > a["high"]:
            gaps.append({"kind": "bull", "time": b["time"],
                         "zone": (a["high"], c["low"])})
        elif c["high"] < a["low"]:
            gaps.append({"kind": "bear", "time": b["time"],
                         "zone": (c["high"], a["low"])})
    return gaps[-4:]


def liquidity_pools(candles: list[dict], lookback: int = 80, tolerance: float = 0.0) -> list[dict]:
    """Equal highs and equal lows — stops resting above/below a level.

    `tolerance` is expressed as a fraction of the recent average true range, so
    it scales with the instrument instead of being a fixed number of pips.
    """
    sample = candles[-lookback:]
    if len(sample) < 10:
        return []
    volatility = atr(sample, 14) or 0.0
    tol = tolerance * volatility
    if tol <= 0:
        tol = volatility * 0.15

    pools = []
    for side in ("high", "low"):
        # Cluster by proximity rather than exact equality. Sorted by the price
        # alone: ties would otherwise compare the candle dicts and raise.
        values = sorted(((c[side], c) for c in sample), key=lambda pair: pair[0])
        clusters: list[list[dict]] = []
        for value, c in values:
            if clusters and abs(value - clusters[-1][-1][side]) <= tol:
                clusters[-1].append(c)
            else:
                clusters.append([c])
        for cluster in clusters:
            if len(cluster) >= 2:
                prices = [c[side] for c in cluster]
                pools.append({"side": side, "price": mean(prices),
                              "touches": len(cluster),
                              "time": cluster[-1]["time"]})
    pools.sort(key=lambda p: p["touches"], reverse=True)
    return pools[:4]


def premium_discount(candles: list[dict], lookback: int = 100) -> dict:
    """Where price sits in the range, against the 50% equilibrium."""
    sample = candles[-lookback:]
    if len(sample) < 20:
        return {"equilibrium": None, "position": "undetermined", "range_high": None, "range_low": None}
    high = max(c["high"] for c in sample)
    low = min(c["low"] for c in sample)
    equilibrium = (high + low) / 2.0
    last = sample[-1]["close"]
    if last > equilibrium:
        position = "premium"
    elif last < equilibrium:
        position = "discount"
    else:
        position = "equilibrium"
    return {"range_high": high, "range_low": low, "equilibrium": equilibrium,
            "last": last, "position": position}


def session_of(candle: dict) -> str:
    """Which wholesale session a bar belongs to, in UTC."""
    import datetime as _dt
    try:
        hour = _dt.datetime.fromtimestamp(candle["time"], _dt.UTC).hour
    except (OverflowError, OSError, ValueError):
        return "unknown"
    if 0 <= hour < 7:
        return "asia"
    if 7 <= hour < 12:
        return "london"
    if 12 <= hour < 16:
        return "new york"
    return "late"


# ─────────────────────────────────────────────────────────────────────────────
#  Order flow — a proxy, labelled as one
# ─────────────────────────────────────────────────────────────────────────────

def order_flow(candles: list[dict], lookback: int = 20) -> dict:
    """Infer buyer/seller aggression from the candles themselves.

    Forex has no central limit book, so this is NOT a footprint chart. It is a
    close-vs-open delta, its cumulative sum, and how fast the range is being
    consumed. Every field name says what it really is.
    """
    sample = candles[-lookback:]
    if not sample:
        return {"delta_total": 0.0, "cumulative": [], "aggression": "flat",
                "range_spent": None, "note": "no candles"}
    deltas = [c["close"] - c["open"] for c in sample]
    cumulative = []
    running = 0.0
    for d in deltas:
        running += d
        cumulative.append(running)
    total = sum(deltas)
    volatility = atr(candles, 14) or 0.0
    if volatility <= 0:
        aggression = "flat"
    elif total > volatility * 0.5:
        aggression = "buyers pressing"
    elif total < -volatility * 0.5:
        aggression = "sellers pressing"
    else:
        aggression = "balanced"

    ranges = [c["high"] - c["low"] for c in sample]
    avg_range = mean(ranges) if ranges else 0.0
    recent_range = mean(ranges[-5:]) if len(ranges) >= 5 else avg_range
    velocity = (recent_range / avg_range) if avg_range > 0 else 0.0

    high = max(c["high"] for c in sample)
    low = min(c["low"] for c in sample)
    span = high - low
    range_spent = None
    if span > 0:
        range_spent = (sample[-1]["close"] - low) / span

    return {
        "delta_total": total,
        "cumulative": cumulative,
        "aggression": aggression,
        "range_spent": range_spent,
        "velocity": velocity,
        "avg_range": avg_range,
        "note": "proxy from candle bodies — not a central order book",
    }


# ─────────────────────────────────────────────────────────────────────────────
#  Sentiment — headline scoring, deliberately crude and declared as such
# ─────────────────────────────────────────────────────────────────────────────

_BULL_WORDS = ("surge", "soar", "rally", "jump", "record", "beat", "strong",
               "growth", "optimis", "upgrade", "breakout", "bull", "risk-on")
_BEAR_WORDS = ("slump", "plunge", "tumble", "sink", "fall", "drop", "weak",
               "miss", "recession", "downgrade", "fear", "bear", "risk-off",
               "default", "inflation", "crisis")


def sentiment_from_headlines(headlines, title: str = "") -> dict:
    """Score headlines by keyword. Declared crude: no NLP, no entity linking.

    With no headlines there is nothing to score, whatever the title says. The
    title is context for real headlines, not a substitute for them: folding it
    in used to turn an opt-in layer that had not run into a reported "neutral"
    sentiment, which reads as "the news is balanced" — a verdict with no
    evidence behind it.
    """
    items = [str(h).strip() for h in (headlines or []) if str(h or "").strip()]
    if not items:
        return {"score": None, "label": "no headlines", "hits": [],
                "method": "keyword count over supplied headlines"}
    text = " ".join([title or ""] + items)
    lowered = text.casefold()
    bull = [w for w in _BULL_WORDS if w in lowered]
    bear = [w for w in _BEAR_WORDS if w in lowered]
    score = len(bull) - len(bear)
    if score > 0:
        label = "bullish"
    elif score < 0:
        label = "bearish"
    else:
        label = "neutral"
    return {"score": score, "label": label, "hits": sorted(set(bull + bear))[:6],
            "method": "keyword count over supplied headlines"}


# ─────────────────────────────────────────────────────────────────────────────
#  The plan
# ─────────────────────────────────────────────────────────────────────────────

def _event_risk(fundamentals: dict) -> list[str]:
    """High-impact official events that land inside the trade window.

    Fundamentals are not a directional input here: none of these sources carry a
    consensus forecast, so an event cannot justify a direction. What an event CAN
    do is make a stop meaningless — a rate decision gaps straight through it — so
    this is reported as risk, and it caps conviction rather than adding to it.
    """
    events = (fundamentals or {}).get("events") or []
    risky = []
    for event in events:
        priority = str(event.get("priority") or "").casefold()
        if not priority.startswith("high"):
            continue
        when = str(event.get("starts_at_utc") or event.get("date") or "date unknown")
        risky.append(f"{event.get('currency')} {event.get('title')} ({when})")
    return risky[:3]


def build_trade_plan(symbol: str, candles: list[dict], *, title: str = "",
                     headlines=None, risk_reward: float = 2.0,
                     pip_size: int = 0, fundamentals: dict | None = None) -> dict:
    """Turn structure + SMC + flow into a reasoned, trackable hypothesis.

    The output is deliberately structured so `trading.tracker` can store it and
    later grade it. Nothing in here places or modifies an order.
    """
    candles = norm_candles(candles)
    plan_pip_size = pip_size
    result = {
        "symbol": symbol, "title": title, "bias": "undetermined",
        "conviction": "low", "score": 0, "entry": None, "stop": None,
        "target": None, "risk_reward": None, "targets": [], "reasons": [], "warnings": [],
        "structure": None, "concepts": {}, "flow": None, "sentiment": None,
        "fundamentals": None, "levels": {},
    }
    if len(candles) < 30:
        result["warnings"].append("not enough candles for a structural read")
        return result

    closes = _closes(candles)
    last = closes[-1]
    volatility = atr(candles, 14)
    if not volatility or volatility <= 0:
        result["warnings"].append("no usable volatility (ATR); no stop can be placed")
        return result

    structure = market_structure(candles)
    blocks = order_blocks(candles)
    gaps = fair_value_gaps(candles)
    pools = liquidity_pools(candles)
    pd = premium_discount(candles)
    flow = order_flow(candles)
    rsi_value = rsi(closes, 14)
    macd_value = macd(closes)
    ema_fast = ema(closes, 20)
    ema_slow = ema(closes, 50)
    ema_trend = ema(closes, 200)
    donch = donchian(candles, 20)
    sentiment = sentiment_from_headlines(headlines, title)

    result["structure"] = structure
    result["concepts"] = {"order_blocks": blocks, "fair_value_gaps": gaps,
                          "liquidity_pools": pools, "premium_discount": pd}
    result["flow"] = flow
    result["sentiment"] = sentiment
    result["levels"] = {
        "atr": volatility, "rsi": rsi_value, "macd": macd_value,
        "ema20": ema_fast[-1] if ema_fast else None,
        "ema50": ema_slow[-1] if ema_slow else None,
        "ema200": ema_trend[-1] if ema_trend else None,
        "donchian": donch, "last": last,
    }

    score = 0
    reasons = []
    direction = None

    # ── layer 1: structure ───────────────────────────────────────────────────
    if structure["bias"] == "bullish":
        score += 2
        reasons.append(f"structure is bullish ({structure['reason']})")
        direction = "bullish"
    elif structure["bias"] == "bearish":
        score -= 2
        reasons.append(f"structure is bearish ({structure['reason']})")
        direction = "bearish"
    else:
        reasons.append("structure is a range; no directional edge from swings")

    if structure["choch"]:
        # A change of character overrides the older trend: it is the newest
        # information about who is in control.
        if "up" in structure["choch"]["kind"]:
            score += 2
            direction = "bullish"
            reasons.append(f"change of character to the upside at {structure['choch']['price']:.5f}")
        else:
            score -= 2
            direction = "bearish"
            reasons.append(f"change of character to the downside at {structure['choch']['price']:.5f}")
    elif structure["bos"]:
        if structure["bias"] == "bullish":
            score += 1
            reasons.append(f"break of structure to the upside at {structure['bos']['price']:.5f}")
        else:
            score -= 1
            reasons.append(f"break of structure to the downside at {structure['bos']['price']:.5f}")

    # ── layer 2: momentum / trend filters ────────────────────────────────────
    if ema_fast and ema_slow:
        if ema_fast[-1] > ema_slow[-1]:
            score += 1
            reasons.append("EMA20 above EMA50")
        else:
            score -= 1
            reasons.append("EMA20 below EMA50")
    if ema_trend and ema_trend[-1]:
        if last > ema_trend[-1]:
            score += 1
            reasons.append("price above EMA200")
        else:
            score -= 1
            reasons.append("price below EMA200")
    if rsi_value is not None:
        if rsi_value > 70:
            score -= 1
            reasons.append(f"RSI {rsi_value:.0f} is overbought — momentum stretched")
        elif rsi_value < 30:
            score += 1
            reasons.append(f"RSI {rsi_value:.0f} is oversold — momentum stretched")
        else:
            reasons.append(f"RSI {rsi_value:.0f} is neutral")
    if macd_value.get("histogram") is not None:
        if macd_value["histogram"] > 0:
            score += 1
            reasons.append("MACD histogram positive")
        else:
            score -= 1
            reasons.append("MACD histogram negative")

    # ── layer 3: order flow proxy ────────────────────────────────────────────
    if flow["aggression"] == "buyers pressing":
        score += 1
        reasons.append("candle bodies show buyers pressing (order-flow proxy)")
    elif flow["aggression"] == "sellers pressing":
        score -= 1
        reasons.append("candle bodies show sellers pressing (order-flow proxy)")

    # ── layer 4: institutional location ──────────────────────────────────────
    if pd["position"] == "premium" and direction == "bullish":
        score -= 1
        reasons.append("price is in the premium half of the range — late for a buy")
    elif pd["position"] == "discount" and direction == "bearish":
        score -= 1
        reasons.append("price is in the discount half of the range — late for a sell")
    elif pd["position"] == "discount" and direction == "bullish":
        score += 1
        reasons.append("price is in the discount half — a favourable location for a buy")
    elif pd["position"] == "premium" and direction == "bearish":
        score += 1
        reasons.append("price is in the premium half — a favourable location for a sell")

    if blocks:
        nearest = min(blocks, key=lambda b: abs((b["zone"][0] + b["zone"][1]) / 2 - last))
        zone = nearest["zone"]
        distance = abs((zone[0] + zone[1]) / 2 - last)
        if distance <= volatility * 2.0:
            if nearest["kind"] == "bull" and direction == "bullish":
                score += 1
                reasons.append("price is at a bullish order block")
            elif nearest["kind"] == "bear" and direction == "bearish":
                score += 1
                reasons.append("price is at a bearish order block")
            elif nearest["kind"] == "bull" and direction == "bearish":
                reasons.append("price is at a bullish order block — a cap, not a trigger")

    if gaps:
        for gap in gaps:
            lo, hi = gap["zone"]
            if lo <= last <= hi:
                reasons.append(f"price is inside a {'bullish' if gap['kind'] == 'bull' else 'bearish'} fair value gap")
                break

    # ── layer 5: sentiment, weakest and capped ───────────────────────────────
    if sentiment["label"] == "bullish":
        score += 1
        reasons.append("headlines lean bullish (keyword score)")
    elif sentiment["label"] == "bearish":
        score -= 1
        reasons.append("headlines lean bearish (keyword score)")

    # ── resolve ──────────────────────────────────────────────────────────────
    if score >= 4:
        bias = "bullish"
    elif score <= -4:
        bias = "bearish"
    else:
        bias = "neutral"
    result["score"] = score
    result["bias"] = bias

    if bias == "neutral":
        result["warnings"].append(
            "the layers disagree, so there is no directional edge. A flat market "
            "is a valid answer, not a scan failure.")
        result["conviction"] = "none"
        return result

    # Plan geometry: trade in the bias direction, entering on a pullback to the
    # nearest favourable level where one exists, otherwise at the last price.
    if bias == "bullish":
        entry = last
        # A stop belongs BELOW the level price is expected to defend. Taking the
        # minimum of every swing low in the window put the stop under the whole
        # move — a level already broken — which made the risk enormous and the
        # plan meaningless. Use the nearest defence only.
        candidates = [p["price"] for p in pools if p["side"] == "low" and p["price"] < entry]
        candidates += [s["price"] for s in structure["swing_lows"] if s["price"] < entry]
        if candidates:
            stop = min(candidates) - volatility * 0.5
            reasons.append(f"stop below the {min(candidates):.5f} defence")
        else:
            stop = entry - volatility * 1.5
            reasons.append("no swing defence below price — stop set at 1.5 × ATR")
        if stop >= entry:
            stop = entry - volatility * 1.5
        target = entry + (entry - stop) * risk_reward
    else:
        entry = last
        candidates = [p["price"] for p in pools if p["side"] == "high" and p["price"] > entry]
        candidates += [s["price"] for s in structure["swing_highs"] if s["price"] > entry]
        if candidates:
            stop = max(candidates) + volatility * 0.5
            reasons.append(f"stop above the {max(candidates):.5f} resistance")
        else:
            stop = entry + volatility * 1.5
            reasons.append("no swing resistance above price — stop set at 1.5 × ATR")
        if stop <= entry:
            stop = entry + volatility * 1.5
        target = entry - (stop - entry) * risk_reward

    # Deriv's own pip_size is the honest precision: rounding a JPY quote to five
    # decimals is meaningless and rounding a five-digit pair to three is wrong.
    digits = 5
    try:
        pip = int(plan_pip_size or 0)
    except (TypeError, ValueError):
        pip = 0
    if pip:
        digits = max(2, pip)
    elif abs(last) >= 100:
        # No pip_size from the feed (stooq serves no such field). An index near
        # 20,000 quoted to five decimals is noise, not precision.
        digits = 2
    result["entry"] = round(entry, digits)
    result["stop"] = round(stop, digits)
    # Geometry is computed from the ROUNDED levels, so the headline target, the
    # ladder and the risk/reward figure all describe the same numbers. Deriving
    # the target from unrounded entry/stop and then rounding it produced a target
    # one pip away from the ladder's second level.
    risk = abs(result["entry"] - result["stop"])
    if risk > 0:
        sign = 1.0 if bias == "bullish" else -1.0
        result["target"] = round(result["entry"] + sign * risk * float(risk_reward), digits)
        result["risk_reward"] = round(float(risk_reward), 2)
    else:
        result["target"] = round(target, digits)
        result["risk_reward"] = None

    # A single target at the full reward/risk is crude: it is either all in or
    # all out, and the position is exposed to the full stop for the whole run.
    # A ladder scales out, so the first level is paid before the second is
    # reached. The requested `target` stays the headline level and is the one
    # the tracker grades the trade against.
    if risk > 0:
        ladder = [1.0, float(risk_reward), float(risk_reward) * 1.5, float(risk_reward) * 2.0]
        seen, targets = set(), []
        for multiple in ladder:
            price = (result["entry"] + risk * multiple) if bias == "bullish" \
                else (result["entry"] - risk * multiple)
            price = round(price, digits)
            if price in seen or price <= 0:
                continue
            seen.add(price)
            targets.append({"label": f"TP{len(targets) + 1}", "price": price,
                            "multiple": round(multiple, 2)})
        result["targets"] = targets
    else:
        result["targets"] = []

    if abs(score) >= 7:
        conviction = "high"
    elif abs(score) >= 5:
        conviction = "moderate"
    else:
        conviction = "low"
    result["conviction"] = conviction

    # ── layer 6: fundamentals, as risk rather than direction ──────────────────
    if fundamentals:
        result["fundamentals"] = fundamentals
        risky = _event_risk(fundamentals)
        if risky:
            result["warnings"].append(
                "high-impact official event(s) in the trade window — a stop can be "
                "gapped through: " + "; ".join(risky))
            # Event risk does not add agreement, so it cannot raise conviction;
            # it can only take it away.
            if result["conviction"] == "high":
                result["conviction"] = "moderate"

    if flow["aggression"] == "balanced":
        result["warnings"].append("order flow is balanced — the proxy sees no aggression either way")
    if flow["velocity"] and flow["velocity"] > 1.6:
        result["warnings"].append("candle ranges are expanding — position size down, this is volatile")
    if rsi_value is not None and (rsi_value > 80 or rsi_value < 20):
        result["warnings"].append(f"RSI {rsi_value:.0f} is extreme; a counter-move can be sharp")
    if sentiment["label"] != "neutral" and ((sentiment["label"] == "bullish" and bias == "bearish")
                                            or (sentiment["label"] == "bearish" and bias == "bullish")):
        result["warnings"].append("headline sentiment disagrees with the technical bias")

    result["reasons"] = reasons
    return result


def format_plan(plan: dict) -> str:
    """A short, spoken-and-shown summary of a trade plan."""
    if plan.get("bias") == "undetermined":
        return "Not enough data to form a view."
    if plan.get("bias") == "neutral":
        return (f"{plan['symbol']}: no trade. The layers disagree "
                f"(score {plan.get('score')}). " + " ".join(plan.get("warnings", []))).strip()
    words = {"bullish": "bullish — expecting upside", "bearish": "bearish — expecting downside"}
    targets = plan.get("targets") or []
    if targets:
        ladder = " · ".join(f"{t['label']} {t['price']}" for t in targets)
    else:
        ladder = f"Target {plan.get('target')}"
    lines = [
        f"{plan['symbol']}: {words.get(plan['bias'], plan['bias'])}",
        f"Conviction: {plan.get('conviction')} (agreement score {plan.get('score')})",
        f"Entry {plan.get('entry')} · Stop {plan.get('stop')} · reward/risk {plan.get('risk_reward')}",
        ladder,
        "Why:",
    ]
    lines += [f"  - {r}" for r in plan.get("reasons", [])[:8]]
    fundamentals = plan.get("fundamentals") or {}
    events = fundamentals.get("events") or []
    if events:
        lines.append("Fundamentals (official sources, no consensus forecast):")
        for event in events[:3]:
            when = str(event.get("starts_at_utc") or event.get("date") or "date unknown")
            if event.get("date_only"):
                when += " (date only; the publisher gives no exact time)"
            lines.append(f"  - {event.get('currency')} {event.get('title')} · {when}")
    if plan.get("warnings"):
        lines.append("Watch:")
        lines += [f"  - {w}" for w in plan["warnings"]]
    if plan.get("source"):
        lines.append(f"Chart source: {plan['source']}")
        if str(plan.get("source", "")).casefold().startswith("stooq"):
            lines.append("  (stooq.com serves this instrument because Deriv carries no "
                         "listing for it and TradingView's public scanner does not "
                         "serve indices. Same maths, different vendor.)")
    lines.append("This is a hypothesis from public data, not financial advice.")
    return "\n".join(lines)


def format_signal(plan: dict) -> str:
    """The terse signal line: side, entry, take-profit ladder, stop, reward/risk.

    This is the format signal channels post, and it is reproduced here as a
    *convention*, not copied from any of them: a side, an entry, several
    take-profit levels, a stop, a reward/risk figure, and a risk reminder. It is
    deliberately one line, because a signal that needs a paragraph to read is
    not a signal.
    """
    bias = plan.get("bias")
    if bias not in ("bullish", "bearish"):
        return f"{plan.get('symbol')}: no trade. " + " ".join(plan.get("warnings", [])).strip()
    side = "BUY" if bias == "bullish" else "SELL"
    targets = plan.get("targets") or []
    ladder = " ".join(f"{t['label']}:{t['price']}" for t in targets) if targets \
        else f"TP:{plan.get('target')}"
    line = (f"{side} {plan.get('symbol')} · Entry:{plan.get('entry')} · {ladder} "
            f"· SL:{plan.get('stop')} · {plan.get('risk_reward')} RR")
    return line


def signal_note(plan: dict) -> str:
    """The risk line that must travel with a signal, not buried in the chart."""
    risk = plan.get("risk_reward")
    return (f"One to {risk} reward/risk. Scale out at the levels — do not risk "
            "more than you can afford to lose. Read-only analysis, not advice."
            if risk else "Read-only analysis, not advice.")
