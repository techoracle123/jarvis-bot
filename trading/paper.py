"""Forward-only paper shadow tracker using public historical candles; never trades."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time

from trading.backtest import backtest, strategy_rules
from trading.market_data import DerivPublicData
from trading.quant_mode import classify_deriv_symbol

_LOCK = threading.RLock()
_PAPER: "PaperMonitor | None" = None


def _path(session_id: str) -> Path:
    root = Path(__file__).resolve().parents[1] / "memory" / "trading" / "paper_sessions"
    root.mkdir(parents=True, exist_ok=True)
    return root / f"{session_id}.json"


def _utc(epoch) -> str:
    try:
        return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError, OverflowError, OSError):
        return "unknown time"


class PaperMonitor:
    def __init__(self, player, symbol: str, strategy_type: str, params: dict,
                 timeframe: str, poll_seconds: int):
        self.player = player
        self.requested_symbol = symbol
        self.strategy_type = strategy_type
        self.params = dict(params)
        self.timeframe = timeframe
        self.poll_seconds = poll_seconds
        self.stop_event = threading.Event()
        self.session_id = f"paper-{time.time_ns()}"
        self.session_path = _path(self.session_id)
        self.thread = threading.Thread(target=self._run, name="PaperShadowMonitor", daemon=True)
        self.last_error = ""
        self.session: dict = {}

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _save(self):
        temp = self.session_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.session, indent=2, sort_keys=True, allow_nan=False), encoding="utf-8")
        temp.replace(self.session_path)

    def _publish(self, message: str, speak: bool = False):
        if self.player is None:
            return
        try:
            self.player.show_content(f"PAPER SHADOW — {self.session.get('display_name', self.requested_symbol)}", message)
            self.player.write_log("SYS: Paper shadow status updated; no orders were placed.")
        except Exception:
            pass
        if speak:
            try:
                request_say = getattr(self.player, "request_say", None)
                if callable(request_say):
                    request_say("Paper shadow update: " + message[:700] +
                                " Summarize briefly in the user's language and stress that no real orders were placed.")
            except Exception:
                pass

    def _dashboard(self, current=None) -> str:
        trades = self.session.get("trades", [])
        equity = gross_equity = 1.0
        for trade in trades:
            equity *= max(0.0, 1.0 + float(trade["return_pct"]) / 100.0)
            gross_equity *= max(0.0, 1.0 + float(trade.get("gross_return_pct", trade["return_pct"])) / 100.0)
        lines = [
            "PAPER SHADOW — ACTIVE · NO BROKER ORDERS",
            f"{self.session.get('display_name', self.requested_symbol)} · {self.timeframe} · {self.session.get('instrument_kind', 'Deriv')}",
            f"Rules: {self.session.get('rules', '')}",
            f"Started {_utc(self.session.get('started_epoch', 0))} · monitoring new completed candles every {self.poll_seconds}s",
            f"Closed simulated trades since start: {len(trades)} · gross {(gross_equity-1)*100:+.2f}% · net after configured costs {(equity-1)*100:+.2f}%",
            "Costs: only configured flat per-side estimates are applied; historical spread/fees and slippage are unknown unless entered.",
        ]
        if current:
            lines.append(f"Current shadow position: {current['side']} from {_utc(current['entry_epoch'])}, marked at {_utc(current['exit_epoch'])}; gross mark {current.get('gross_return_pct', current['return_pct']):+.2f}% · net estimate {current['return_pct']:+.2f}% using the configured round-trip cost model.")
        elif self.session.get("last_epoch"):
            lines.append(f"Latest completed candle: {_utc(self.session['last_epoch'])}; no open shadow position detected.")
        if trades:
            lines.append("Recent simulated closes:")
            for trade in trades[-6:]:
                lines.append(f"  {trade['side']} {_utc(trade['entry_epoch'])} → {_utc(trade['exit_epoch'])}: {trade['return_pct']:+.2f}%")
        lines.append("This is forward paper observation on public data, not a live position, not advice, and not a promise of performance.")
        return "\n".join(lines)

    @staticmethod
    def _completed(market: dict) -> list[dict]:
        rows = list(market.get("candles") or [])
        granularity = int(market.get("granularity") or 0)
        if rows and granularity and int(rows[-1].get("epoch") or 0) + granularity > time.time():
            rows = rows[:-1]
        return rows

    def _run(self):
        global _PAPER
        try:
            provider = DerivPublicData()
            symbol, display = provider.resolve_symbol(self.requested_symbol)
            metadata = next((row for row in provider.active_symbols()
                             if str(row.get("symbol") or "") == symbol), {"symbol": symbol})
            kind = classify_deriv_symbol(metadata)
            if kind not in {"forex", "synthetic"}:
                raise ValueError("Only Deriv Forex and synthetic indices are supported by this paper monitor.")
            self.session = {
                "schema_version": 1, "mode": "paper-shadow", "session_id": self.session_id,
                "symbol": symbol, "display_name": display, "instrument_kind": kind,
                "timeframe": self.timeframe, "strategy_type": self.strategy_type,
                "parameters": self.params, "rules": strategy_rules(self.strategy_type, self.params),
                "started_epoch": time.time(), "baseline_epoch": None, "last_epoch": None,
                "trades": [], "seen_trade_keys": [],
                "notice": "Public data only. No account authorization, broker order, proposal, or trade management.",
            }
            market = provider.candles_resolved(symbol, display, self.timeframe, 300)
            while not self.stop_event.is_set():
                rows = self._completed(market)
                if len(rows) < 30:
                    raise ValueError("Too few completed candles for paper shadow tracking.")
                last_epoch = int(rows[-1]["epoch"])
                if self.session["baseline_epoch"] is None:
                    self.session["baseline_epoch"] = last_epoch
                    self.session["last_epoch"] = last_epoch
                    self._save()
                    self._publish(self._dashboard(), speak=True)
                elif last_epoch > int(self.session["last_epoch"] or 0):
                    result = backtest(rows, self.strategy_type, self.params)
                    seen = set(self.session["seen_trade_keys"])
                    new = []
                    for trade in result["trades"]:
                        if (trade["entry_epoch"] <= self.session["baseline_epoch"]
                                or trade.get("exit_reason") == "sample_end_mark"):
                            continue
                        key = f"{trade['side']}:{trade['entry_epoch']}:{trade['exit_epoch']}"
                        if key in seen:
                            continue
                        seen.add(key)
                        normalized = {name: trade[name] for name in
                                      ("side", "entry_price", "exit_price", "entry_epoch", "exit_epoch", "return_pct", "gross_return_pct")}
                        normalized["key"] = key
                        self.session["trades"].append(normalized)
                        new.append(normalized)
                    self.session["seen_trade_keys"] = sorted(seen)
                    self.session["last_epoch"] = last_epoch
                    self.session["last_checked_utc"] = datetime.now(timezone.utc).isoformat()
                    self._save()
                    current = next((trade for trade in reversed(result["trades"])
                                    if trade["entry_epoch"] > self.session["baseline_epoch"]
                                    and trade.get("exit_reason") == "sample_end_mark"), None)
                    self._publish(self._dashboard(current), speak=bool(new))
                if self.stop_event.wait(self.poll_seconds):
                    break
                market = provider.candles_resolved(symbol, display, self.timeframe, 300)
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self._publish("PAPER SHADOW could not verify the public feed. No paper signal was inferred. " + self.last_error, speak=True)
        finally:
            with _LOCK:
                if _PAPER is self:
                    _PAPER = None


def start_paper(player, symbol: str, strategy_type: str, params: dict,
                timeframe: str = "1h", poll_seconds=60) -> tuple[bool, str]:
    global _PAPER
    seconds = max(15, min(300, int(poll_seconds)))
    rules = strategy_rules(strategy_type, params)
    with _LOCK:
        if _PAPER is not None and _PAPER.thread.is_alive():
            if _PAPER.stop_event.is_set():
                return False, "The current paper monitor is stopping; wait before starting another."
            return False, f"A paper monitor is already active for {_PAPER.requested_symbol}."
        monitor = PaperMonitor(player, symbol, strategy_type, params, timeframe, seconds)
        _PAPER = monitor
        try:
            monitor.start()
        except Exception:
            _PAPER = None
            raise
    return True, f"Paper shadow started for {symbol} using {rules} No real orders will be placed."


def stop_paper() -> tuple[bool, str]:
    with _LOCK:
        monitor = _PAPER
        if monitor is None or not monitor.thread.is_alive():
            return False, "No paper shadow monitor is running."
        monitor.stop()
    return True, "Paper shadow stop requested. Any current public candle read will finish; no broker orders were placed."


def paper_status() -> str:
    with _LOCK:
        monitor = _PAPER
        if monitor is None or not monitor.thread.is_alive():
            return "No paper shadow monitor is running."
        if monitor.last_error:
            return f"Paper shadow encountered a public-data issue: {monitor.last_error}"
        return f"Paper shadow is active for {monitor.requested_symbol}; latest completed-candle results are stored locally. No live positions exist."


def recent_paper_session() -> str:
    """Read the latest local shadow ledger without contacting a market feed."""
    root = Path(__file__).resolve().parents[1] / "memory" / "trading" / "paper_sessions"
    try:
        files = sorted(root.glob("paper-*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError:
        files = []
    for path in files[:10]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            trades = data.get("trades", [])
            equity = gross = 1.0
            for trade in trades:
                equity *= max(0.0, 1.0 + float(trade.get("return_pct", 0)) / 100.0)
                gross *= max(0.0, 1.0 + float(trade.get("gross_return_pct", trade.get("return_pct", 0))) / 100.0)
            return (f"Latest paper shadow: {data.get('display_name', data.get('symbol', 'unknown'))} · "
                    f"{data.get('timeframe', 'unknown')} · {data.get('strategy_type', 'unknown')} · "
                    f"{len(trades)} closed simulated trades · gross {(gross-1)*100:+.2f}% · "
                    f"net estimate {(equity-1)*100:+.2f}%. Ledger: {path}. No real orders were placed.")
        except (OSError, ValueError, TypeError):
            continue
    return "No saved paper shadow session was found."


def shutdown_paper() -> None:
    with _LOCK:
        monitor = _PAPER
    if monitor is not None:
        monitor.stop()
