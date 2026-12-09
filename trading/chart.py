"""Create a self-contained, offline SVG chart from validated candles."""
from __future__ import annotations

import html
import math
import re
from pathlib import Path
from datetime import datetime, timezone


def _safe_name(text: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", str(text).casefold()).strip("-")[:40] or "market"


def build_svg(result: dict, width: int = 1040, height: int = 560) -> str:
    candles = list(result.get("candles") or [])[-160:]
    if not candles:
        raise ValueError("Cannot draw a chart without candles.")
    pad = {"left": 76, "right": 24, "top": 96, "bottom": 58}
    plot_w = width - pad["left"] - pad["right"]
    plot_h = height - pad["top"] - pad["bottom"]
    raw_lows = [float(c["low"]) for c in candles]
    raw_highs = [float(c["high"]) for c in candles]
    levels = raw_lows + raw_highs
    for key in ("nearest_support", "nearest_resistance"):
        if result.get(key) is not None:
            levels.append(float(result[key]))
    if result.get("quote_fresh") and result.get("current_quote") is not None:
        levels.append(float(result["current_quote"]))
    scenario = result.get("scenario")
    if scenario:
        for value in (scenario.target, scenario.invalidation):
            if value is not None:
                levels.append(float(value))
    lo, hi = min(levels), max(levels)
    span = hi - lo or max(abs(hi) * 0.001, 1e-6)
    lo -= span * 0.08
    hi += span * 0.08

    def y(value: float) -> float:
        return pad["top"] + (hi - value) / (hi - lo) * plot_h

    step = plot_w / max(len(candles), 1)
    body_w = max(2.0, min(9.0, step * 0.62))
    start_epoch = int(candles[0].get("epoch") or 0)
    end_epoch = int(candles[-1].get("epoch") or start_epoch)
    chunks = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Interactive candlestick chart" data-price-min="{lo:.12g}" data-price-max="{hi:.12g}" data-time-start="{start_epoch}" data-time-end="{end_epoch}" data-plot-left="{pad["left"]}" data-plot-right="{width-pad["right"]}" data-plot-top="{pad["top"]}" data-plot-bottom="{height-pad["bottom"]}">']
    chunks.append('<rect width="100%" height="100%" fill="#07101d"/>')
    for tick in range(6):
        value = lo + (hi - lo) * tick / 5
        yy = y(value)
        chunks.append(f'<line x1="{pad["left"]}" y1="{yy:.2f}" x2="{width-pad["right"]}" y2="{yy:.2f}" stroke="#243449" stroke-width="1"/>')
        chunks.append(f'<text x="{pad["left"]-10}" y="{yy+4:.2f}" text-anchor="end" fill="#a9b8c9" font-size="12">{value:.{int(result.get("digits",5))}f}</text>')

    legend: list[tuple[str, str, float]] = []

    def horizontal(value: float | None, color: str, label: str, dash: str = "6 5") -> None:
        if value is None or not lo <= float(value) <= hi:
            return
        value = float(value)
        yy = y(value)
        chunks.append(f'<line x1="{pad["left"]}" y1="{yy:.2f}" x2="{width-pad["right"]}" y2="{yy:.2f}" stroke="{color}" stroke-width="1.5" stroke-dasharray="{dash}" opacity="0.9"/>')
        legend.append((label, color, value))

    horizontal(result.get("nearest_support"), "#55b8ff", "support")
    horizontal(result.get("nearest_resistance"), "#b58cff", "resistance")
    if scenario:
        horizontal(scenario.target, "#57dfae", "scenario target")
        horizontal(scenario.invalidation, "#ff6b78", "invalidation")
    if result.get("quote_fresh") and result.get("current_quote") is not None:
        horizontal(float(result["current_quote"]), "#ffd166", "live quote", "3 4")

    for index, candle in enumerate(candles):
        x = pad["left"] + (index + 0.5) * step
        yo, yc, yh, yl = (y(float(candle[k])) for k in ("open", "close", "high", "low"))
        color = "#46d6a3" if candle["close"] >= candle["open"] else "#ff6677"
        chunks.append(f'<line x1="{x:.2f}" y1="{yh:.2f}" x2="{x:.2f}" y2="{yl:.2f}" stroke="{color}" stroke-width="1.2"/>')
        top = min(yo, yc)
        body_h = max(1.0, abs(yc - yo))
        epoch = int(candle.get("epoch") or 0)
        timestamp = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if epoch else "time unavailable"
        tip = html.escape(f"{timestamp} · O {candle['open']} H {candle['high']} L {candle['low']} C {candle['close']}")
        chunks.append(f'<rect x="{x-body_w/2:.2f}" y="{top:.2f}" width="{body_w:.2f}" height="{body_h:.2f}" fill="{color}"><title>{tip}</title></rect>')

    pattern_epoch = result.get("pattern_marker_epoch")
    patterns = list(result.get("patterns") or [])
    if pattern_epoch and patterns and not any(str(item).startswith(("No supported", "Insufficient")) for item in patterns):
        marker_index = next((i for i, row in enumerate(candles)
                             if int(row.get("epoch") or 0) == int(pattern_epoch)), None)
        if marker_index is not None:
            marked = candles[marker_index]
            mx = pad["left"] + (marker_index + 0.5) * step
            my = max(pad["top"] + 10, y(float(marked["high"])) - 8)
            joined = " · ".join(str(item) for item in patterns[:4])
            color = "#57dfae" if any("bullish" in str(item).casefold() for item in patterns) else (
                "#ff7886" if any("bearish" in str(item).casefold() for item in patterns) else "#55b8ff")
            chip_w = 86
            chip_x = min(max(pad["left"] + 4, mx + 9), width - pad["right"] - chip_w)
            chunks.append(f'<circle cx="{mx:.2f}" cy="{my:.2f}" r="4.5" fill="{color}" stroke="#07101d" stroke-width="2"><title>{html.escape(joined)}</title></circle>')
            chunks.append(f'<rect x="{chip_x:.2f}" y="{my-21:.2f}" width="{chip_w}" height="16" rx="5" fill="#0b1727" stroke="{color}" stroke-width="1"/>')
            chunks.append(f'<text x="{chip_x+chip_w/2:.2f}" y="{my-10:.2f}" text-anchor="middle" fill="{color}" font-size="9">PATTERN · {min(4, len(patterns))}</text>')

    close_values = [float(c["close"]) for c in candles]
    for period, color, label in ((20, "#59c7ff", "SMA 20"), (50, "#c39cff", "SMA 50")):
        if len(close_values) < period:
            continue
        points = []
        for i in range(period - 1, len(close_values)):
            avg = sum(close_values[i - period + 1:i + 1]) / period
            x = pad["left"] + (i + 0.5) * step
            points.append(f"{x:.2f},{y(avg):.2f}")
        chunks.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="1.8" opacity="0.9"/>')
        lx = pad["left"] + 120 + (period == 50) * 80
        chunks.append(f'<text x="{lx}" y="26" fill="{color}" font-size="11">{label}</text>')

    title = html.escape(str(result.get("instrument") or result.get("symbol") or "Market"))
    subtitle = html.escape(f"{result.get('timeframe','')} · {result.get('source','')} · latest candle {result.get('last_candle_utc','')}")
    chunks.append(f'<text x="{pad["left"]}" y="26" fill="#eef5ff" font-size="18" font-weight="700">{title}</text>')
    chunks.append(f'<text x="{pad["left"]}" y="44" fill="#93a7bb" font-size="11">{subtitle}</text>')
    lx = pad["left"]
    for label, color, value in legend:
        text = f"{label} {value:.{int(result.get('digits', 5))}f}"
        chunks.append(f'<line x1="{lx}" y1="68" x2="{lx+14}" y2="68" stroke="{color}" stroke-width="2"/>')
        chunks.append(f'<text x="{lx+19}" y="72" fill="{color}" font-size="10">{html.escape(text)}</text>')
        lx += max(112, 25 + len(text) * 5.8)
    for i in range(5):
        idx = round(i * (len(candles) - 1) / 4)
        ts = datetime.fromtimestamp(int(candles[idx]["epoch"]), tz=timezone.utc).strftime("%m-%d %H:%M")
        x = pad["left"] + (idx + 0.5) * step
        chunks.append(f'<text x="{x:.2f}" y="{height-20}" text-anchor="middle" fill="#93a7bb" font-size="10">{ts} UTC</text>')
    chunks.append('</svg>')
    return "\n".join(chunks)


def build_backtest_svg(market: dict, trades: list[dict], width: int = 1040, height: int = 560) -> str:
    """Candlestick playback snapshot with simulated entry and exit markers."""
    candles = list(market.get("candles") or [])[-160:]
    if not candles:
        raise ValueError("Cannot draw a backtest chart without candles.")
    pad = {"left": 76, "right": 24, "top": 54, "bottom": 58}
    plot_w = width - pad["left"] - pad["right"]
    plot_h = height - pad["top"] - pad["bottom"]
    lo = min(float(row["low"]) for row in candles)
    hi = max(float(row["high"]) for row in candles)
    span = hi - lo or max(abs(hi) * .001, 1e-6)
    lo -= span * .08
    hi += span * .08

    def y(value: float) -> float:
        return pad["top"] + (hi - value) / (hi - lo) * plot_h

    step = plot_w / len(candles)
    body_w = max(2.0, min(9.0, step * .62))
    chunks = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="Backtest candles with simulated trade markers">',
              '<rect width="100%" height="100%" fill="#07101d"/>']
    for tick in range(6):
        value = lo + (hi - lo) * tick / 5
        yy = y(value)
        chunks.append(f'<line x1="{pad["left"]}" y1="{yy:.2f}" x2="{width-pad["right"]}" y2="{yy:.2f}" stroke="#243449"/>')
        chunks.append(f'<text x="{pad["left"]-8}" y="{yy+4:.2f}" text-anchor="end" fill="#a9b8c9" font-size="11">{value:.6g}</text>')
    for index, candle in enumerate(candles):
        x = pad["left"] + (index + .5) * step
        yo, yc, yh, yl = (y(float(candle[k])) for k in ("open", "close", "high", "low"))
        color = "#46d6a3" if candle["close"] >= candle["open"] else "#ff6677"
        chunks.append(f'<line x1="{x:.2f}" y1="{yh:.2f}" x2="{x:.2f}" y2="{yl:.2f}" stroke="{color}"/>')
        chunks.append(f'<rect x="{x-body_w/2:.2f}" y="{min(yo,yc):.2f}" width="{body_w:.2f}" height="{max(1.0,abs(yc-yo)):.2f}" fill="{color}"/>')
    epochs = [int(row.get("epoch") or 0) for row in candles]
    for trade in trades:
        for key, label, color in (("entry_epoch", "L" if trade["side"] == "long" else "S", "#57dfae" if trade["side"] == "long" else "#ff6677"),
                                  ("exit_epoch", "×", "#ffd166")):
            target_epoch = int(trade.get(key) or 0)
            if not epochs or not target_epoch:
                continue
            index = min(range(len(epochs)), key=lambda pos: abs(epochs[pos] - target_epoch))
            if abs(epochs[index] - target_epoch) > 7200:
                continue
            x = pad["left"] + (index + .5) * step
            value = float(trade["entry_price"] if key == "entry_epoch" else trade["exit_price"])
            yy = y(value) + (-11 if label != "×" else 0)
            chunks.append(f'<text x="{x:.2f}" y="{yy:.2f}" text-anchor="middle" fill="{color}" font-size="14" font-weight="700">{html.escape(label)}</text>')
    title = html.escape(str(market.get("display_name") or market.get("symbol") or "Backtest"))
    subtitle = html.escape(f"{market.get('timeframe','')} · Deriv public historical candles · simulated entries/exits")
    chunks.append(f'<text x="{pad["left"]}" y="25" fill="#eef5ff" font-size="17" font-weight="700">Backtest playback — {title}</text>')
    chunks.append(f'<text x="{pad["left"]}" y="43" fill="#93a7bb" font-size="11">{subtitle} · ▲ L long · S short · × exit</text>')
    chunks.append('</svg>')
    return "\n".join(chunks)


def write_chart(result: dict, directory: Path | None = None) -> Path:
    root = directory or Path(__file__).resolve().parents[1] / "memory" / "trading" / "charts"
    root.mkdir(parents=True, exist_ok=True)
    symbol = _safe_name(result.get("symbol") or result.get("instrument") or "market")
    stamp = int(result.get("received_epoch") or 0)
    name = f"{symbol}-{stamp or 'latest'}.html"
    svg = build_svg(result)
    scenario = result.get("scenario")
    target_line = (f"Target {scenario.target} · invalidation {scenario.invalidation}" if scenario else "No directional scenario")
    page = f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(str(result.get("instrument", "Market")))} — JARVIS</title><style>html,body{{margin:0;background:#07101d;color:#e8f1fb;font:14px system-ui,sans-serif}}main{{max-width:1100px;margin:24px auto;padding:0 16px}}.card{{border:1px solid #243449;border-radius:14px;background:#0b1727;padding:12px;overflow:auto}}svg{{width:100%;height:auto;display:block;min-width:680px}}small{{color:#9aacc0}}h1{{font-size:20px;margin:8px 0}}</style><main><h1>JARVIS market chart</h1><small>{html.escape(str(result.get("source", "")))} · {html.escape(str(result.get("timeframe", "")))} · {html.escape(str(target_line))}</small><section class="card">{svg}</section><p><small>Read-only chart. Scenario lines are conditional analysis, not trade instructions. Verify current prices with your provider.</small></p></main></html>'''
    path = root / name
    path.write_text(page, encoding="utf-8")
    return path
