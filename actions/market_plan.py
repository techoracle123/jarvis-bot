"""Institutional market plan: structure, concepts, flow, sentiment — and tracking.

The older tools describe the past (SMA/RSI/ATR) or simulate a fixed rule. This
one answers the question the user actually asks: *what do you expect next, at
what level, and why* — then writes the answer down so it can be checked.

Nothing here is a probability, a signal, or an order. The plan is recorded in
the prediction tracker so the assistant can later say how many of its own
calls were right. No account is accessed and no trade is placed.
"""
from __future__ import annotations

import os
import tempfile
import time
from datetime import UTC, datetime

from core import outcome
from trading.feed import MarketFeed
from trading.intelligence import (
    build_trade_plan,
    format_plan,
    format_signal,
    signal_note,
)
from trading.confluence import (
    confluence,
    describe_confluence,
    geometry_backtest,
    higher_timeframe,
    session_read,
)
from trading.market_data import MarketDataError
from trading.plan_chart import write_plan_chart
from trading.sizing import risk_report
from trading.tracker import record_plan

_SUPPORTED_TIMEFRAMES = ("5m", "15m", "30m", "1h", "4h", "1d")

# Conviction ranks, so a cap from another layer can be applied as a comparison
# rather than as a string test that breaks the day a new level is added.
_CONVICTION_RANK = {"none": 0, "low": 1, "moderate": 2, "high": 3}
_MAX_BARS = 500


def _utc(epoch) -> str:
    try:
        return datetime.fromtimestamp(int(epoch), UTC).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError, OverflowError, OSError):
        return "unknown time"


def _clean_symbol(requested: str) -> str:
    """Uppercase, slash-free, whitespace-free — the form Deriv resolves."""
    return "".join(str(requested or "").upper().split()).replace("/", "")


def _format_report(plan: dict, market: dict, headlines=None) -> str:
    lines = [format_plan(plan)]
    # The one-line version is what the user reads at a glance; the breakdown
    # below is what makes it checkable. Both travel together.
    if plan.get("bias") in ("bullish", "bearish"):
        lines.append("")
        lines.append(f"SIGNAL: {format_signal(plan)}")
        lines.append(signal_note(plan))
    sentiment = plan.get("sentiment") or {}
    if headlines:
        lines.append("")
        lines.append("HEADLINES CONSIDERED (keyword-scored, not read by a model):")
        for item in headlines[:5]:
            lines.append(f"  - {item}")
        lines.append(f"Sentiment ({market.get('timeframe')}): {sentiment.get('label')} · "
                     f"score {sentiment.get('score')}")
    elif sentiment.get("label") == "no headlines":
        # Say the layer is absent rather than leaving a silence the user could
        # read as "no sentiment either way". It is an opt-in network read, so
        # the default plan genuinely has none.
        lines.append("")
        lines.append(f"Sentiment ({market.get('timeframe')}): not read — headline sentiment is "
                     "opt-in (include_headlines), because it is a separate network read and "
                     "the default plan is kept fast.")
    structure = plan.get("structure") or {}
    if structure.get("reason"):
        lines.append("")
        lines.append(f"Structure read: {structure['reason']}.")
    flow = plan.get("flow") or {}
    if flow:
        lines.append(
            f"Order flow: {flow.get('aggression')} · delta {flow.get('delta_total'):.5f} over the "
            f"recent window · {flow.get('note')}."
        )
    concepts = plan.get("concepts") or {}
    blocks = concepts.get("order_blocks") or []
    gaps = concepts.get("fair_value_gaps") or []
    pools = concepts.get("liquidity_pools") or []
    lines.append(
        f"Concepts: {len(blocks)} order block(s), {len(gaps)} fair value gap(s), "
        f"{len(pools)} liquidity pool(s) detected in the sample."
    )
    session = plan.get("session") or {}
    if session.get("note"):
        lines.append("")
        lines.append(f"Session: {session['note']}.")
    confluence_read = plan.get("confluence") or {}
    line = describe_confluence(confluence_read)
    if line:
        lines.append(line)
    geometry = plan.get("geometry") or {}
    if geometry.get("samples"):
        rate = geometry.get("rate")
        shown = f"{rate * 100:.0f}%" if rate is not None else "n/a"
        lines.append(
            f"Geometry sample: {shown} of {geometry['samples']} hypothetical entries "
            f"reached the target before the stop inside {geometry.get('horizon')} bars "
            f"(stop at {geometry.get('stop_atr')}×ATR). {geometry.get('note')}."
        )
    elif geometry.get("note"):
        # A sample of zero entries is a measurement that could not be taken, not
        # a 0% success rate. Say which it is.
        lines.append(f"Geometry sample: {geometry['note']}.")
    risk = plan.get("risk")
    if risk:
        lines.append("")
        lines.extend(str(risk).splitlines())
    lines.append("")
    lines.append(
        f"Data: {market.get('display_name') or market.get('symbol')} · {market.get('timeframe')} · "
        f"{len(market.get('candles') or [])} completed candles · "
        f"{_utc((market.get('candles') or [{}])[-1].get('epoch')) if market.get('candles') else 'unknown'} · "
        # The plan's source, not the raw payload's: it is the one that says which
        # feed actually served the candles.
        f"{plan.get('source') or market.get('source') or 'public feed'}"
    )
    if plan.get("source_note"):
        lines.append(plan["source_note"] + ".")
    if plan.get("source") == "stooq.com":
        # Deriv carries no listing for it and TradingView's public scanner does
        # not serve indices at all, so say why the vendor changed.
        lines.append("stooq.com supplied this chart, because Deriv has no listing for it "
                     "and TradingView's public scanner does not serve indices.")
    lines.append(
        "Layers: ICT structure (swings/BOS/CHoCH), SMC (order blocks, fair value gaps, liquidity, "
        "premium/discount), momentum (EMA/RSI/MACD), order-flow proxy, headline keywords, and official "
        "event risk. Each layer can disagree; conviction comes from how many agree."
    )
    lines.append("No account is accessed and no order is placed. This is a hypothesis, not advice.")
    return "\n".join(lines)


def market_plan(parameters: dict, player=None, **_context) -> str:
    """Build and record a directional plan for one instrument."""
    params = parameters or {}
    requested = _clean_symbol(params.get("symbol") or params.get("instrument") or "")
    timeframe = str(params.get("timeframe") or "1h").strip().lower()
    if timeframe not in _SUPPORTED_TIMEFRAMES:
        timeframe = "1h"
    if not requested:
        return outcome.ask("market_plan", "which one Forex or synthetic instrument to analyse")

    source = str(params.get("source") or "").strip().casefold()
    feed = MarketFeed("tradingview" if source.startswith("trad") else "deriv")
    bars = max(120, min(_MAX_BARS, int(params.get("bars") or 400)))
    risk_reward = float(params.get("risk_reward") or 2.0)
    risk_reward = max(1.0, min(5.0, risk_reward))

    try:
        market = feed.history(requested, timeframe, bars)
    except (ValueError, MarketDataError) as exc:
        return outcome.failed("market_plan", str(exc), symbol=requested)
    except Exception as exc:
        return outcome.failed("market_plan",
                              f"the public feed could not be read ({type(exc).__name__}); no plan was formed",
                              symbol=requested)

    rows = list(market.get("candles") or [])
    granularity = int(market.get("granularity") or 0)
    received = time.time()
    # Drop a candle that had not closed when the feed answered: it is not evidence.
    if rows and granularity and int(rows[-1].get("epoch") or 0) + granularity > received:
        rows = rows[:-1]
    if len(rows) < 60:
        return outcome.failed("market_plan", "the feed returned too few completed candles for a structural read",
                              symbol=requested)
    market["candles"] = rows

    headlines = None
    if params.get("include_headlines") is True:
        try:
            from actions.web_search import news_results
            headlines = [row.get("title") for row in news_results(f"{requested} news today", 5)
                         if row.get("title")]
        except Exception:
            headlines = None

    fundamentals = None
    if params.get("include_fundamentals") is not False:
        # Official economic calendars for the pair's currencies. Off by default
        # only because it is a network read; it never supplies a direction, only
        # event risk, so it is reported as a warning and can cap conviction.
        try:
            from trading.macro import get_context
            fundamentals = get_context(market.get("symbol") or requested)
        except Exception as exc:
            print(f"[MarketPlan] Fundamentals could not be read: {type(exc).__name__}: {exc}")

    plan = build_trade_plan(market.get("symbol") or requested, rows,
                            title=market.get("display_name") or "",
                            headlines=headlines, risk_reward=risk_reward,
                            pip_size=int((market.get("quote") or {}).get("pip_size") or 0),
                            fundamentals=fundamentals)
    plan["timeframe"] = timeframe
    # Label the candles with the feed that actually produced them. TradingView
    # has no account-free historical-candle endpoint, so asking for TradingView
    # still yields Deriv candles — and the report has to say that rather than
    # print "TradingView" over a Deriv series.
    plan["source"] = feed.history_source_name()
    if feed.preferred == "tradingview":
        plan["source_note"] = (
            "history came from the Deriv feed: TradingView's public endpoints expose a "
            "technical screen, not account-free historical candles"
        )

    # ── The three reads a single chart cannot give ────────────────────────────
    # Each is opt-out-able only by the data failing, never silently: a read that
    # could not be made is recorded as such, so the report can say so.
    plan["session"] = session_read(rows)

    higher = higher_timeframe(timeframe)
    if higher:
        try:
            htf_market = feed.history(requested, higher, bars)
            htf_rows = list(htf_market.get("candles") or [])
            if htf_rows and granularity and int(htf_rows[-1].get("epoch") or 0) + \
                    int(htf_market.get("granularity") or 0) > received:
                htf_rows = htf_rows[:-1]
            plan["confluence"] = confluence(plan, htf_rows, timeframe=higher)
        except Exception as exc:
            plan["confluence"] = {"timeframe": higher, "bias": "unknown",
                                  "agrees": None,
                                  "note": f"higher timeframe could not be read ({type(exc).__name__})"}
    else:
        plan["confluence"] = {"timeframe": "", "bias": None, "agrees": None,
                              "note": "this is the highest timeframe in the ladder"}

    # A higher timeframe that disagrees caps conviction. It never changes the
    # direction or the levels: it says the edge is smaller, not that it is
    # reversed.
    cap = (plan.get("confluence") or {}).get("cap")
    if cap and _CONVICTION_RANK.get(str(plan.get("conviction")), 0) > _CONVICTION_RANK.get(cap, 9):
        plan["conviction"] = cap
        plan["reasons"].append(f"conviction capped at {cap}: the higher timeframe disagrees")

    try:
        plan["geometry"] = geometry_backtest(
            rows, float(plan.get("risk_reward") or 2.0),
            direction=str(plan.get("bias") or "bullish"))
    except Exception as exc:
        plan["geometry"] = {"samples": 0, "rate": None,
                            "note": f"geometry sample could not be built ({type(exc).__name__})"}

    plan["risk"] = risk_report(plan,
                               equity=params.get("account_equity"),
                               risk_percent=float(params.get("risk_percent") or 1.0))
    # The epoch the call was formed at. The tracker grades only bars after this:
    # a plan built on the last bar of a rising chart must not be marked stopped
    # out by the dip that came before the call.
    try:
        plan["planned_at"] = int(rows[-1].get("time") or 0) if rows else None
    except (TypeError, ValueError):
        plan["planned_at"] = None
    # Recorded before any optional display work, so a chart failure can never
    # cost the user the record of what was called.
    record = record_plan(plan)

    report = _format_report(plan, market, headlines)
    if record:
        report += f"\n\nTRACKED as {record['id']} — it stays open until price reaches the stop or target."

    if player:
        title = f"PLAN — {market.get('display_name') or requested}"
        try:
            player.show_content(title, report)
            player.write_log(f"SYS: Read-only institutional plan recorded for {plan['symbol']}; no order placed.")
        except Exception:
            pass
        # The chart is a separate, optional step: it must never block the panel
        # or the record above, and a failure here must not be reported as a
        # failure to produce the plan.
        try:
            target = os.path.join(tempfile.gettempdir(),
                                  f"plan-{plan['symbol']}-{int(time.time())}.svg")
            write_plan_chart(plan, rows, target)
            with open(target, encoding="utf-8") as handle:
                svg = handle.read()
            if callable(getattr(player, "show_market_chart", None)):
                player.show_market_chart(title, svg, report)
        except Exception as exc:
            print(f"[MarketPlan] Chart could not be drawn: {type(exc).__name__}: {exc}")
    return report


TOOL = {
    "name": "market_plan",
    "tier": "core",
    "brief": "Form an institutional trade plan with entry, stop, target, and the reasons for each.",
    "description": (
        "Use when the user asks what you think happens next in a market, for a prediction, a trade idea, "
        "or a target and stop. Combine ICT structure (swings, BOS, CHoCH), SMC concepts (order blocks, fair "
        "value gaps, liquidity pools, premium/discount vs range equilibrium), momentum (EMA20/50/200, RSI, "
        "MACD), a candle-based order-flow proxy, optional headline keywords, and official economic-calendar "
        "event risk for the pair's currencies (a warning and a conviction cap, never a direction). Always give entry, stop and "
        "target levels with the reasons, and state conviction and which layers disagreed. A flat market is a "
        "valid answer: say 'no trade' instead of inventing a direction. It also reads the higher timeframe "
        "(a disagreement caps conviction rather than reversing the plan), the current trading session, and a "
        "sample of the stop/target geometry — which is a description of the geometry, never a hit rate for the "
        "signal. The plan is recorded in the prediction tracker so it can be graded later. Read-only: no "
        "account, no order, no trade management. Never claim certainty or imply the plan will be right."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "symbol": {"type": "STRING", "description": "Instrument, e.g. EURUSD. Required."},
            "timeframe": {"type": "STRING", "description": "5m | 15m | 30m | 1h | 4h | 1d. Default 1h."},
            "bars": {"type": "INTEGER", "description": "Candles to analyse, 120–500. Default 400."},
            "risk_reward": {"type": "NUMBER", "description": "Target distance in units of risk, 1.0–5.0. Default 2.0."},
            "include_headlines": {"type": "BOOLEAN", "description": "Include headline keyword sentiment. Default false."},
            "include_fundamentals": {"type": "BOOLEAN",
                                     "description": "Include official economic-calendar event risk. Default true."},
            "account_equity": {"type": "NUMBER",
                               "description": "Optional account equity, to derive a position size from the stop. "
                                              "Omit it and no size is computed — an invented account size is worse than none."},
            "risk_percent": {"type": "NUMBER",
                             "description": "Optional percentage of equity to risk on this plan, default 1.0. "
                                            "Only used with account_equity."},
        },
        "required": ["symbol"],
    },
    "handler": market_plan,
}
