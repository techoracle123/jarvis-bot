"""Read-only trading research: backtests, risk, and paper-trade review.

Hard guarantees enforced here:

* There is **no order placement** anywhere in this module. The only write-ish
  operations are recording paper trades in memory.
* Every report carries a disclaimer and never states or implies guaranteed
  performance or professional validation.

Costs are explicit: commission, slippage and spread are charged on both entry
and exit, so a backtest cannot quietly assume frictionless trading. Benchmark
comparison is buy-and-hold over the same window.
"""

from __future__ import annotations

import csv
import math
import statistics
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol, Sequence

DISCLAIMER = (
    "Educational, read-only analysis. Past performance does not guarantee "
    "future results. This is not investment advice and has not been validated "
    "by a licensed professional."
)


class TradingReadOnlyError(PermissionError):
    """Raised if anything attempts to place a live order."""


def _require_read_only(method):
    """Decorator that makes accidental order placement impossible."""

    def wrapper(*args, **kwargs):
        raise TradingReadOnlyError(
            "live order placement is disabled; Adesuwa trading mode is read-only"
        )

    wrapper.__name__ = method.__name__
    return wrapper


@dataclass
class CostModel:
    """Round-trip frictions, in basis points of notional."""

    commission_bps: float = 5.0
    slippage_bps: float = 2.0
    spread_bps: float = 1.0
    min_commission: float = 0.0

    def per_side_bps(self) -> float:
        return self.commission_bps + self.slippage_bps + self.spread_bps / 2.0

    def charge(self, notional: float) -> float:
        if notional <= 0:
            return 0.0
        return max(self.min_commission, notional * self.per_side_bps() / 10_000.0)

    def round_trip(self, notional: float) -> float:
        return 2.0 * self.charge(notional)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Bar:
    timestamp: float
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass
class Signal:
    index: int
    side: int  # 1 long, 0 flat, -1 short (short treated as flat by long-only engine)
    reason: str = ""


class Strategy(Protocol):
    name: str

    def generate(self, bars: Sequence[Bar]) -> list[Signal]: ...


class MovingAverageCross:
    """Long when the fast MA is above the slow MA, flat otherwise."""

    name = "ma_cross"

    def __init__(self, fast: int = 10, slow: int = 30):
        if fast <= 0 or slow <= 0:
            raise ValueError("windows must be positive")
        if fast >= slow:
            raise ValueError("fast window must be smaller than slow window")
        self.fast = fast
        self.slow = slow

    def _ma(self, bars: Sequence[Bar], window: int, i: int) -> float | None:
        if i + 1 < window:
            return None
        return statistics.fmean(b.close for b in bars[i + 1 - window : i + 1])

    def generate(self, bars: Sequence[Bar]) -> list[Signal]:
        signals: list[Signal] = []
        for i in range(len(bars)):
            f = self._ma(bars, self.fast, i)
            s = self._ma(bars, self.slow, i)
            if f is None or s is None:
                signals.append(Signal(i, 0, "warming up"))
                continue
            side = 1 if f > s else 0
            signals.append(Signal(i, side, "fast>slow" if side else "fast<=slow"))
        return signals


@dataclass
class Trade:
    entry_time: float
    exit_time: float | None
    entry_price: float
    exit_price: float | None
    units: float
    pnl: float
    costs: float
    reason: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Metrics:
    total_return: float
    benchmark_return: float
    alpha: float
    cagr: float | None
    annualized_vol: float | None
    sharpe: float | None
    sortino: float | None
    max_drawdown: float
    calmar: float | None
    win_rate: float | None
    profit_factor: float | None
    num_trades: int
    exposure: float
    total_costs: float
    cost_drag: float

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class BacktestResult:
    strategy: str
    symbol: str
    bars: int
    equity: list[float]
    benchmark_equity: list[float]
    trades: list[Trade]
    metrics: Metrics
    costs: CostModel
    timestamps: list[float]
    disclaimer: str = DISCLAIMER

    def summary(self) -> dict:
        return {
            "strategy": self.strategy,
            "symbol": self.symbol,
            "bars": self.bars,
            "metrics": self.metrics.as_dict(),
            "costs": self.costs.as_dict(),
            "disclaimer": self.disclaimer,
        }

    def format_report(self) -> str:
        m = self.metrics
        lines = [
            f"Backtest: {self.strategy} on {self.symbol} ({self.bars} bars)",
            f"  total return: {m.total_return:+.2%}",
            f"  benchmark (buy & hold): {m.benchmark_return:+.2%}",
            f"  alpha vs benchmark: {m.alpha:+.2%}",
            f"  CAGR: {_pct(m.cagr)}",
            f"  annualized volatility: {_pct(m.annualized_vol)}",
            f"  Sharpe: {_num(m.sharpe)}",
            f"  Sortino: {_num(m.sortino)}",
            f"  max drawdown: {m.max_drawdown:.2%}",
            f"  Calmar: {_num(m.calmar)}",
            f"  win rate: {_pct(m.win_rate)}",
            f"  profit factor: {_num(m.profit_factor)}",
            f"  trades: {m.num_trades}  exposure: {m.exposure:.1%}",
            f"  total costs: {m.total_costs:.2f}  cost drag: {m.cost_drag:.2%}",
            f"  {self.disclaimer}",
        ]
        return "\n".join(lines)


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.2%}"


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _max_drawdown(equity: Sequence[float]) -> float:
    if not equity:
        return 0.0
    peak = equity[0]
    worst = 0.0
    for v in equity:
        peak = max(peak, v)
        if peak > 0:
            worst = min(worst, (v - peak) / peak)
    return abs(worst)


def _years(timestamps: Sequence[float]) -> float:
    if len(timestamps) < 2:
        return 0.0
    span = timestamps[-1] - timestamps[0]
    if span <= 0:
        return 0.0
    # Treat timestamps as epoch seconds; fall back to trading days if the
    # caller supplied a synthetic increasing index.
    if span > 1_000_000:  # seconds
        return span / (365.25 * 24 * 3600)
    return span / 252.0


def _returns(equity: Sequence[float]) -> list[float]:
    out = []
    for a, b in zip(equity, equity[1:]):
        if a > 0:
            out.append(b / a - 1.0)
    return out


class BacktestEngine:
    """Long-only backtester with no lookahead and explicit costs."""

    def __init__(self, costs: CostModel | None = None, initial_equity: float = 10_000.0):
        self.costs = costs or CostModel()
        self.initial_equity = float(initial_equity)
        if self.initial_equity <= 0:
            raise ValueError("initial_equity must be positive")

    def run(
        self,
        bars: Sequence[Bar],
        strategy: Strategy,
        symbol: str = "SYM",
    ) -> BacktestResult:
        if len(bars) < 2:
            raise ValueError("need at least two bars")
        signals = strategy.generate(bars)
        cash = self.initial_equity
        units = 0.0
        equity: list[float] = []
        benchmark_equity: list[float] = []
        trades: list[Trade] = []
        open_trade: Trade | None = None
        total_costs = 0.0

        first_open = bars[0].open
        for i, bar in enumerate(bars):
            # Execute the previous bar's signal at this bar's open (no lookahead).
            if i > 0:
                desired = signals[i - 1].side
                if desired <= 0 and units > 0:
                    notional = units * bar.open
                    cost = self.costs.charge(notional)
                    cash += notional - cost
                    total_costs += cost
                    assert open_trade is not None
                    open_trade.exit_time = bar.timestamp
                    open_trade.exit_price = bar.open
                    open_trade.pnl = (bar.open - open_trade.entry_price) * open_trade.units - open_trade.costs - cost
                    open_trade.costs += cost
                    trades.append(open_trade)
                    open_trade = None
                    units = 0.0
                elif desired > 0 and units == 0:
                    cost = self.costs.charge(cash)
                    invested = cash - cost
                    if invested > 0:
                        units = invested / bar.open
                        total_costs += cost
                        open_trade = Trade(
                            entry_time=bar.timestamp,
                            exit_time=None,
                            entry_price=bar.open,
                            exit_price=None,
                            units=units,
                            pnl=0.0,
                            costs=cost,
                            reason=signals[i - 1].reason,
                        )
                        cash = 0.0
            equity.append(cash + units * bar.close)
            benchmark_equity.append(self.initial_equity * (bar.close / first_open))

        # Close any open position at the last close for honest reporting.
        if units > 0 and open_trade is not None:
            last = bars[-1]
            notional = units * last.close
            cost = self.costs.charge(notional)
            cash += notional - cost
            total_costs += cost
            open_trade.exit_time = last.timestamp
            open_trade.exit_price = last.close
            open_trade.pnl = (last.close - open_trade.entry_price) * open_trade.units - open_trade.costs - cost
            open_trade.costs += cost
            trades.append(open_trade)
            equity[-1] = cash

        final = equity[-1]
        total_return = final / self.initial_equity - 1.0
        bench_return = benchmark_equity[-1] / self.initial_equity - 1.0
        rets = _returns(equity)
        vol = None
        sharpe = None
        sortino = None
        if len(rets) > 1:
            sd = statistics.pstdev(rets)
            if sd > 0:
                vol = sd * math.sqrt(252)
                sharpe = statistics.fmean(rets) / sd * math.sqrt(252)
                downside = [r for r in rets if r < 0]
                dsd = statistics.pstdev(downside) if len(downside) > 1 else 0.0
                if dsd > 0:
                    sortino = statistics.fmean(rets) / dsd * math.sqrt(252)
        years = _years([b.timestamp for b in bars])
        cagr = None
        if years > 0 and final > 0:
            cagr = (final / self.initial_equity) ** (1.0 / years) - 1.0
        mdd = _max_drawdown(equity)
        calmar = (cagr / mdd) if (cagr is not None and mdd > 0) else None
        wins = [t for t in trades if t.pnl > 0]
        losses = [t for t in trades if t.pnl <= 0]
        gross_profit = sum(t.pnl for t in wins)
        gross_loss = abs(sum(t.pnl for t in losses))
        metrics = Metrics(
            total_return=total_return,
            benchmark_return=bench_return,
            alpha=total_return - bench_return,
            cagr=cagr,
            annualized_vol=vol,
            sharpe=sharpe,
            sortino=sortino,
            max_drawdown=mdd,
            calmar=calmar,
            win_rate=(len(wins) / len(trades)) if trades else None,
            profit_factor=(gross_profit / gross_loss) if gross_loss > 0 else None,
            num_trades=len(trades),
            exposure=(sum(1 for e in equity if e > 0) / len(equity)) if equity else 0.0,
            total_costs=total_costs,
            cost_drag=(total_costs / self.initial_equity) if self.initial_equity else 0.0,
        )
        return BacktestResult(
            strategy=getattr(strategy, "name", type(strategy).__name__),
            symbol=symbol,
            bars=len(bars),
            equity=equity,
            benchmark_equity=benchmark_equity,
            trades=trades,
            metrics=metrics,
            costs=self.costs,
            timestamps=[b.timestamp for b in bars],
        )


@dataclass
class PaperTrade:
    id: str
    symbol: str
    side: str
    qty: float
    entry_price: float
    entry_time: float
    exit_price: float | None = None
    exit_time: float | None = None
    pnl: float = 0.0
    costs: float = 0.0
    rationale: str = ""
    review: str = ""
    status: str = "open"

    def as_dict(self) -> dict:
        return asdict(self)


class PaperJournal:
    """In-memory paper-trade log. Never places a real order."""

    def __init__(self, costs: CostModel | None = None, clock=time.time):
        self.costs = costs or CostModel()
        self._clock = clock
        self._trades: list[PaperTrade] = []

    def open(self, symbol: str, side: str, qty: float, price: float, rationale: str = "") -> PaperTrade:
        if side not in ("long", "short"):
            raise ValueError("side must be long or short")
        if qty <= 0 or price <= 0:
            raise ValueError("qty and price must be positive")
        trade = PaperTrade(
            id=uuid.uuid4().hex,
            symbol=symbol,
            side=side,
            qty=float(qty),
            entry_price=float(price),
            entry_time=self._clock(),
            rationale=rationale,
        )
        self._trades.append(trade)
        return trade

    def close(self, trade_id: str, price: float) -> PaperTrade | None:
        for t in self._trades:
            if t.id == trade_id and t.status == "open":
                notional = t.qty * price
                cost = self.costs.charge(notional)
                gross = (price - t.entry_price) * t.qty * (1 if t.side == "long" else -1)
                t.exit_price = price
                t.exit_time = self._clock()
                t.costs += cost
                t.pnl = gross - t.costs
                t.status = "closed"
                return t
        return None

    def review(self, trade_id: str, notes: str, rating: str = "") -> PaperTrade | None:
        for t in self._trades:
            if t.id == trade_id:
                t.review = notes
                if rating:
                    t.review = f"[{rating}] {notes}".strip()
                return t
        return None

    def trades(self, status: str | None = None) -> list[PaperTrade]:
        items = self._trades
        if status:
            items = [t for t in items if t.status == status]
        return list(items)

    def summary(self) -> dict:
        closed = [t for t in self._trades if t.status == "closed"]
        wins = [t for t in closed if t.pnl > 0]
        total_pnl = sum(t.pnl for t in closed)
        return {
            "open": len([t for t in self._trades if t.status == "open"]),
            "closed": len(closed),
            "wins": len(wins),
            "losses": len(closed) - len(wins),
            "total_pnl": round(total_pnl, 4),
            "total_costs": round(sum(t.costs for t in closed), 4),
        }

    # Order placement is intentionally impossible.
    @_require_read_only
    def place_order(self, *args, **kwargs):  # pragma: no cover - defensive
        pass


class CsvBarSource:
    """Load OHLCV bars from a CSV with columns timestamp,open,high,low,close,volume."""

    def __init__(self, path: Path | str):
        self.path = Path(path)

    def load(self) -> list[Bar]:
        bars: list[Bar] = []
        with self.path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                try:
                    bars.append(
                        Bar(
                            timestamp=float(row["timestamp"]),
                            open=float(row["open"]),
                            high=float(row["high"]),
                            low=float(row["low"]),
                            close=float(row["close"]),
                            volume=float(row.get("volume") or 0.0),
                        )
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"bad bar row: {row!r}") from exc
        bars.sort(key=lambda b: b.timestamp)
        return bars


class SyntheticBarSource:
    """Deterministic geometric-random-walk bars for tests and demos."""

    def __init__(self, n: int = 200, start: float = 100.0, drift: float = 0.0002, vol: float = 0.01, seed: int = 42):
        self.n = n
        self.start = start
        self.drift = drift
        self.vol = vol
        self.seed = seed

    def load(self) -> list[Bar]:
        import random

        rng = random.Random(self.seed)
        bars: list[Bar] = []
        price = self.start
        t = 1_700_000_000.0
        for _ in range(self.n):
            open_ = price
            change = rng.gauss(self.drift, self.vol)
            close = max(0.01, open_ * (1 + change))
            high = max(open_, close) * (1 + abs(rng.gauss(0, self.vol / 2)))
            low = min(open_, close) * (1 - abs(rng.gauss(0, self.vol / 2)))
            bars.append(Bar(t, open_, high, low, close, rng.random() * 1000))
            price = close
            t += 86400.0
        return bars


class NetworkBarSource:
    """Placeholder that refuses to fetch, keeping the read-only guarantee honest."""

    def __init__(self, provider: str = ""):
        self.provider = provider

    def load(self) -> list[Bar]:
        raise TradingReadOnlyError(
            "live market data is not configured; provide a CSV or use synthetic bars"
        )


@dataclass
class ResearchReport:
    symbol: str
    generated_at: float
    backtest: BacktestResult | None = None
    paper: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    disclaimer: str = DISCLAIMER

    def format(self) -> str:
        lines = [f"Trading research: {self.symbol}", f"  {self.disclaimer}"]
        if self.backtest is not None:
            lines.append(self.backtest.format_report())
        if self.paper:
            lines.append("  paper journal: " + ", ".join(f"{k}={v}" for k, v in self.paper.items()))
        for note in self.notes:
            lines.append(f"  note: {note}")
        return "\n".join(lines)
