"""Background, read-only scan of Deriv Forex and synthetic-index markets.

The scan uses the same public candle/quote adapter as the single-chart tool.
It has no account session and never sends trade, proposal, or order requests.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

from trading.analysis import analyze
from trading.intelligence import build_trade_plan, format_plan
from trading.market_data import DerivPublicData
from trading.tracker import record_new, summary as tracker_summary
from trading.research import cross_market_report, market_profile, quality_report

_DEFAULT_INTERVAL_MINUTES = 15
_MIN_INTERVAL_MINUTES = 5
_MAX_INTERVAL_MINUTES = 60
_WORKERS = 3
_SCAN_TIMEFRAME = "1h"
_SCAN_BARS = 120

_LOCK = threading.RLock()
_MONITOR: "QuantMonitor | None" = None


def _field_text(row: dict[str, Any]) -> str:
    values = []
    for key in ("symbol_type", "market", "submarket", "market_display_name",
                "submarket_display_name", "underlying_symbol_type", "display_name", "name"):
        value = row.get(key)
        if value is not None:
            values.append(str(value).casefold().replace("_", " ").replace("-", " "))
    return " ".join(values)


def classify_deriv_symbol(row: dict[str, Any]) -> str | None:
    """Classify only markets explicitly labelled Forex or synthetic by Deriv."""
    labels = _field_text(row)
    compact = labels.replace(" ", "")
    symbol = str(row.get("symbol") or row.get("underlying_symbol") or "").casefold()
    if "synthetic" in labels or "derived" in labels and "index" in labels:
        return "synthetic"
    if "forex" in labels or "foreign exchange" in labels or "currency pairs" in labels:
        return "forex"
    # Deriv's FX symbols use the documented frx prefix. Do not guess the class
    # of opaque symbols if the active-symbol catalogue omits its category.
    if symbol.startswith("frx"):
        return "forex"
    if "forex" in compact:
        return "forex"
    return None


def _universe(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    clean: dict[str, dict[str, str]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or row.get("underlying_symbol") or "").strip()
        display = str(row.get("display_name") or row.get("underlying_symbol_name")
                      or row.get("name") or symbol).strip()
        kind = classify_deriv_symbol(row)
        if kind and symbol and display:
            clean.setdefault(symbol, {"symbol": symbol, "display_name": display, "kind": kind})
    return sorted(clean.values(), key=lambda item: (item["kind"], item["display_name"].casefold()))


def _scan_once(provider: DerivPublicData, stop_event: threading.Event) -> tuple[list[dict], int, int]:
    instruments = _universe(provider.active_symbols())
    results: list[dict] = []
    failed = 0
    # Submit only one small batch at a time. A stop request therefore waits for
    # at most the current bounded batch, rather than draining a huge executor queue.
    with ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix="quant-scan") as pool:
        for offset in range(0, len(instruments), _WORKERS):
            if stop_event.is_set():
                break
            batch = instruments[offset:offset + _WORKERS]
            pending = {
                pool.submit(provider.candles, item["symbol"], _SCAN_TIMEFRAME, _SCAN_BARS): item
                for item in batch
            }
            for future in as_completed(pending):
                item = pending[future]
                if stop_event.is_set():
                    for other in pending:
                        if not other.done():
                            other.cancel()
                try:
                    market = future.result()
                    result = analyze(market, include_quant_model=False)
                    candles = list(market.get("candles") or [])
                    profile = market_profile(candles)
                    quality = quality_report(candles, int(market.get("granularity") or 0))
                    results.append({
                        "symbol": item["symbol"], "name": item["display_name"],
                        "kind": item["kind"], "bias": result["technical_bias"],
                        "rsi": result.get("rsi14"), "quote_fresh": result.get("quote_fresh", False),
                        "candle_time": result.get("last_candle_utc", "unknown"),
                        "profile": profile, "quality": quality, "_candles": candles,
                    })
                except Exception as exc:
                    failed += 1
                    results.append({
                        "symbol": item["symbol"], "name": item["display_name"],
                        "kind": item["kind"], "error": type(exc).__name__,
                        # The reason, not just the class: "40 failed" is not
                        # actionable, "38 had no live tick" is.
                        "error_detail": str(exc)[:160],
                    })
                if stop_event.is_set():
                    break
    series = {row["symbol"]: row["_candles"] for row in results
              if "error" not in row and row.get("_candles")}
    relations = cross_market_report(series)
    return results, len(instruments), failed, relations


def _ranked_plans(results: list[dict], limit: int = 3) -> list[dict]:
    """Every directional read in the scan, strongest agreement first.

    The dashboard is a survey; these are the survey's answer to "so what do you
    think". Only plans with real geometry are eligible, and a flat market is
    reported as flat rather than forced into a direction.
    """
    ranked = []
    for row in results:
        if row.get("error") or not row.get("_candles"):
            continue
        try:
            plan = build_trade_plan(row["symbol"], row["_candles"])
        except Exception:
            continue
        if plan.get("bias") not in {"bullish", "bearish"}:
            continue
        # The tracker grades only bars after this epoch, so a scan call is not
        # later judged by the price action that produced it.
        candles = row.get("_candles") or []
        try:
            plan["planned_at"] = int(candles[-1].get("time") or candles[-1].get("epoch") or 0)
        except (TypeError, ValueError, IndexError, KeyError):
            plan["planned_at"] = None
        ranked.append((abs(plan.get("score") or 0), plan))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [plan for _score, plan in ranked[:limit]]


def _strongest_plan(plans: list[dict]) -> dict | None:
    return plans[0] if plans else None


def record_scan_plans(plans: list[dict], limit: int = 3) -> list[dict]:
    """Write the scan's directional reads into the prediction tracker.

    The scan is a survey; the tracker is how the assistant is held to what it
    said. Recording only the strongest few keeps the tracker about calls, not
    about every instrument, and `record_new` keeps a refresh from duplicating a
    call it is already holding open.
    """
    recorded = []
    for plan in plans[:limit]:
        if plan.get("bias") not in {"bullish", "bearish"}:
            continue
        if not all(isinstance(plan.get(key), (int, float))
                   for key in ("entry", "stop", "target")):
            continue
        record = record_new(plan)
        if record:
            recorded.append(record)
    return recorded


def _recorded_line(recorded: list[dict], open_total: int) -> list[str]:
    if not recorded:
        return ["", f"TRACKED: no new directional call this scan ({open_total} already open)."]
    names = ", ".join(f"{record['symbol']} {record['bias']}" for record in recorded)
    return ["", f"TRACKED {len(recorded)} new call(s) — {names}. "
            f"{open_total} prediction(s) are now open and will be graded against price."]


def _plan_block(plans: list[dict]) -> list[str]:
    if not plans:
        return ["", "DIRECTIONAL READ: none. No instrument in this scan had enough agreeing layers "
                "for a call — the markets were mixed, which is a real result, not a scan failure."]
    lines = ["", f"DIRECTIONAL READS ({len(plans)} instrument{'s' if len(plans) != 1 else ''}, strongest first):"]
    for plan in plans:
        lines.append(f"  {format_plan(plan).replace(chr(10), chr(10) + '  ')}")
    return lines


def _bias_key(result: dict) -> str:
    bias = str(result.get("bias", ""))
    if bias.startswith("bullish"):
        return "bullish"
    if bias.startswith("bearish"):
        return "bearish"
    return "mixed"


def _render_dashboard(results: list[dict], total: int, failed: int,
                      interval_minutes: int, stopped: bool = False,
                      relations: dict | None = None,
                      plans: list[dict] | None = None,
                      recorded: list[dict] | None = None) -> tuple[str, str, tuple]:
    plans = _ranked_plans(results) if plans is None else plans
    recorded = [] if recorded is None else recorded
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    successful = [row for row in results if "error" not in row]
    counts = {key: sum(_bias_key(row) == key for row in successful)
              for key in ("bullish", "bearish", "mixed")}
    status = "STOPPED" if stopped else "ACTIVE"
    elevated_vol = sum(row.get("profile", {}).get("volatility") == "elevated" for row in successful)
    regimes = {name: sum(row.get("profile", {}).get("regime") == name for row in successful)
               for name in ("uptrend structure", "downtrend structure", "mixed/range structure")}
    lines = [
        f"QUANT TRADING MODE — {status} · READ-ONLY",
        f"Deriv public feed · {now} · timeframe {_SCAN_TIMEFRAME} · refresh every {interval_minutes} min",
        f"Universe: {total} Deriv Forex + synthetic indices · completed {len(successful)} · failed {failed}",
        (f"Conditions: bullish structure {counts['bullish']} · bearish structure {counts['bearish']} · "
         f"mixed/range/insufficient {counts['mixed']} · elevated-volatility profiles {elevated_vol}"),
        (f"Regimes: uptrend {regimes['uptrend structure']} · downtrend {regimes['downtrend structure']} · "
         f"mixed/range {regimes['mixed/range structure']}"),
    ]
    if failed:
        # "40 failed" is not actionable. Group the reasons so the user can see
        # whether the feed is down, the symbols are wrong, or the market is shut.
        reasons: dict[str, int] = {}
        for row in results:
            if not row.get("error"):
                continue
            detail = str(row.get("error_detail") or "").strip()
            key = f"{row['error']}" + (f" — {detail[:90]}" if detail else "")
            reasons[key] = reasons.get(key, 0) + 1
        ordered = sorted(reasons.items(), key=lambda item: item[1], reverse=True)
        lines.append("Failures: " + " · ".join(f"{count} × {key}" for key, count in ordered))
        lines.append("")
    else:
        lines.append("")
    for kind in ("forex", "synthetic"):
        group = [row for row in results if row.get("kind") == kind]
        lines.append("FOREX" if kind == "forex" else "SYNTHETIC INDICES")
        if not group:
            lines.append("  No instruments from this category were identified by the feed.")
            continue
        for row in group[:12]:
            if row.get("error"):
                detail = f"unavailable ({row['error']})"
            else:
                short_bias = _bias_key(row)
                freshness = "fresh quote" if row.get("quote_fresh") else "quote stale/unknown"
                rsi = row.get("rsi")
                rsi_text = f"RSI {rsi:.0f}" if isinstance(rsi, (int, float)) else "RSI n/a"
                profile = row.get("profile", {})
                quality = row.get("quality", {})
                gaps = quality.get("gap_count", 0)
                detail = f"{short_bias} · {rsi_text} · {freshness} · {profile.get('regime', 'regime n/a')} · vol {profile.get('volatility', 'n/a')} · gaps {gaps}"
                if kind == "synthetic" and profile.get("lag1_autocorrelation") is not None:
                    detail += f" · lag1 {profile['lag1_autocorrelation']:+.2f} · jumps {profile.get('jump_count', 0)}"
            lines.append(f"  {row['name'][:32]} [{row['symbol']}] — {detail}")
        if len(group) > 12:
            lines.append(f"  … {len(group) - 12} more from this category were scanned; full per-symbol list is not shown in this compact dashboard.")
    if relations and relations.get("pairs"):
        lines.extend(["", "CROSS-MARKET RELATIONSHIPS (exploratory, not causal):"])
        for pair in relations["pairs"][:6]:
            corr = pair.get("correlation")
            if corr is not None:
                lines.append(f"  {pair['left']} ↔ {pair['right']}: return correlation {corr:+.2f} ({pair['samples']} aligned candles)")
        leaders = []
        for pair in relations["pairs"]:
            for key, label in (("left_leads_right", f"{pair['left']} → {pair['right']}"),
                               ("right_leads_left", f"{pair['right']} → {pair['left']}")):
                value = pair.get(key)
                if value is not None:
                    leaders.append((abs(value), value, label, pair["samples"]))
        if leaders:
            _, value, label, samples = max(leaders)
            lines.append(f"  Largest next-aligned-sample lag association: {label} {value:+.2f} across {samples} samples; not causal evidence.")
    lines.extend(_plan_block(plans))
    lines.extend(_recorded_line(recorded, tracker_summary()["open"]))
    lines.extend([
        "",
        "Method: deterministic SMA20/SMA50 structure, RSI14 and ATR14 from completed candles; descriptive, not a prediction. "
        "The strongest read above adds ICT structure, order blocks, fair value gaps, liquidity, premium/discount and an "
        "order-flow proxy; it is a hypothesis with a stop and a target, not a signal.",
        "No broker login, account access, order placement, or trade management. Stocks are not included in this version.",
    ])
    text = "\n".join(lines)
    if len(text) > 3900:
        # Retain every scan's totals and method, but keep the UI payload bounded.
        text = text[:3700] + "\n… Dashboard list shortened for display; all eligible feed instruments were still scanned."
    strongest = _strongest_plan(plans)
    voice = (f"The read-only quant scan checked {len(successful)} of {total} Deriv Forex and synthetic markets. "
             f"It found {counts['bullish']} with bullish structure, {counts['bearish']} with bearish structure, "
             f"and {counts['mixed']} mixed or range-bound; {elevated_vol} show elevated recent volatility. "
             f"{failed} instruments were unavailable. "
             "These are descriptive indicator conditions, not trade instructions. ")
    if strongest is None:
        voice += ("No instrument had enough agreeing layers for a directional call in this scan — "
                  "the markets were mixed, and a flat answer is the honest one. ")
    else:
        voice += (f"My strongest read is {strongest['symbol']}, {strongest['bias']}, "
                  f"conviction {strongest['conviction']}: entry {strongest['entry']}, "
                  f"stop {strongest['stop']}, target {strongest['target']}. "
                  "It is a hypothesis with a stop, not a promise. ")
    if recorded:
        voice += (f"I have written {len(recorded)} directional call(s) into the prediction "
                  "tracker, so we can check later whether they were right. ")
    voice += (f"Monitoring will refresh in {interval_minutes} minutes." if not stopped else "Trading mode is stopped.")
    relation_signature = tuple((item["left"], item["right"], round(item["correlation"], 2))
                               for item in (relations or {}).get("pairs", [])[:4]
                               if item.get("correlation") is not None)
    signature = (counts["bullish"], counts["bearish"], counts["mixed"], elevated_vol, failed,
                 tuple(sorted((row["symbol"], _bias_key(row),
                               row.get("profile", {}).get("regime"),
                               row.get("profile", {}).get("volatility")) for row in successful)),
                 relation_signature,
                 (strongest["symbol"], strongest["bias"], strongest["target"])
                 if strongest else None)
    return text, voice, signature


class QuantMonitor:
    def __init__(self, player, interval_minutes: int):
        self.player = player
        self.interval_minutes = interval_minutes
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name="ReadOnlyQuantMonitor", daemon=True)
        self.last_scan_at = 0.0
        self.last_error = ""

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        _signal_mode(self.player, False)

    def _publish(self, text: str, voice: str | None = None) -> None:
        if self.player is None:
            return
        try:
            self.player.show_content("TRADING MODE — MARKET CONDITIONS", text)
        except Exception:
            pass
        try:
            self.player.write_log("SYS: Read-only quant market scan updated.")
        except Exception:
            pass
        if voice:
            try:
                request_say = getattr(self.player, "request_say", None)
                if callable(request_say):
                    request_say(
                        f"Market-monitor update: {voice}\n"
                        "Give a concise spoken summary in the user's language. Do not turn it into a trade recommendation."
                    )
            except Exception:
                pass

    def _run(self) -> None:
        global _MONITOR
        previous_signature = None
        try:
            provider = DerivPublicData()
            while not self.stop_event.is_set():
                try:
                    results, total, failed, relations = _scan_once(provider, self.stop_event)
                    if self.stop_event.is_set():
                        break
                    plans = _ranked_plans(results)
                    # The scan is only useful if its calls are checkable later.
                    recorded = record_scan_plans(plans)
                    text, voice, signature = _render_dashboard(results, total, failed,
                                                               self.interval_minutes, relations=relations,
                                                               plans=plans, recorded=recorded)
                    self.last_scan_at = time.time()
                    self.last_error = ""
                    # Initial summary is spoken; subsequent summaries are spoken
                    # only when the aggregate market condition changes, avoiding
                    # repetitive voice interruption on every quiet refresh.
                    self._publish(text, voice if previous_signature is None or signature != previous_signature else None)
                    previous_signature = signature
                except Exception as exc:
                    self.last_error = f"{type(exc).__name__}: {exc}"
                    message = (
                        "QUANT TRADING MODE — ACTIVE · READ-ONLY\n"
                        f"Market scan could not be verified ({type(exc).__name__}). No condition is inferred. "
                        f"Retrying in {self.interval_minutes} minutes.\n"
                        "No account access or trades are used."
                    )
                    self._publish(message, "The market scan could not be verified, so I have no market condition to report. I will retry later.")
                if self.stop_event.wait(self.interval_minutes * 60):
                    break
        finally:
            with _LOCK:
                if _MONITOR is self:
                    _MONITOR = None


def _clamp_interval(value: Any) -> int:
    try:
        minutes = int(value)
    except (TypeError, ValueError, OverflowError):
        minutes = _DEFAULT_INTERVAL_MINUTES
    return max(_MIN_INTERVAL_MINUTES, min(_MAX_INTERVAL_MINUTES, minutes))


def _signal_mode(player, on: bool) -> None:
    """Tell the interface trading mode changed, if it can be told.

    A monitor started from a context with no interface (a test, a headless run)
    must not fail because of it.
    """
    if player is None:
        return
    try:
        setter = getattr(player, "set_trading_mode", None)
        if callable(setter):
            setter(bool(on))
    except Exception:
        pass


def start_monitor(player=None, interval_minutes: Any = _DEFAULT_INTERVAL_MINUTES) -> tuple[bool, str]:
    global _MONITOR
    interval = _clamp_interval(interval_minutes)
    _signal_mode(player, True)
    with _LOCK:
        if _MONITOR is not None and _MONITOR.thread.is_alive():
            if _MONITOR.stop_event.is_set():
                return False, "Trading mode is stopping its current scan; wait a moment before starting it again."
            return False, f"Read-only Trading Mode is already monitoring; next full scan is scheduled every {_MONITOR.interval_minutes} minutes."
        monitor = QuantMonitor(player, interval)
        _MONITOR = monitor
        try:
            monitor.start()
        except Exception:
            _MONITOR = None
            raise
    return True, (f"Read-only Trading Mode started. It is scanning all Deriv Forex and synthetic markets now, "
                  f"then will refresh every {interval} minutes. Stocks are not included yet. "
                  "No account access or trades are used.")


def stop_monitor(player=None) -> tuple[bool, str]:
    with _LOCK:
        monitor = _MONITOR
        if monitor is None or not monitor.thread.is_alive():
            _signal_mode(player, False)
            return False, "Read-only Trading Mode is not running."
        monitor.stop()
    return True, "Trading Mode stop requested. Any in-flight public data request will finish before the monitor exits; no trades are involved."


def monitor_status() -> str:
    with _LOCK:
        monitor = _MONITOR
        if monitor is None or not monitor.thread.is_alive():
            return "Read-only Trading Mode is off."
        if monitor.stop_event.is_set():
            return "Read-only Trading Mode is stopping after its current bounded request."
        if monitor.last_error:
            return f"Read-only Trading Mode is active; last scan was not verified ({monitor.last_error})."
        if monitor.last_scan_at:
            stamp = datetime.fromtimestamp(monitor.last_scan_at, timezone.utc).strftime("%H:%M UTC")
            return (f"Read-only Trading Mode is active. Last scan completed at {stamp}; "
                    f"next scan follows the {monitor.interval_minutes}-minute refresh interval.")
        return "Read-only Trading Mode is active and its first scan is in progress."


def shutdown_monitor() -> None:
    """Request background monitor shutdown without blocking application exit."""
    with _LOCK:
        monitor = _MONITOR
    if monitor is not None:
        monitor.stop()
