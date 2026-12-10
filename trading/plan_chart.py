"""A clean, readable SVG chart for a trade plan.

The earlier chart packed candles, averages, a scenario band and a volume pane
into 1040×560. When the user asked for a chart that is "clean and well
structured, not jam-packed", this is the response: one price pane, one thin
volume strip, at most four labelled levels, and everything else dropped.

Design rules, deliberate:
* The trade geometry (entry, stop, target) is drawn as three labelled zones,
  because that is what the user is deciding on.
* Structure levels (swing points, order blocks, liquidity pools) are drawn only
  if they sit near the visible range, and only the four most relevant.
* No volume histogram bars when the feed has no volume — an empty pane is a lie.
"""
from __future__ import annotations

from html import escape
from typing import Any

from trading.intelligence import norm_candles

_WIDTH = 1080
_HEIGHT = 560
_PAD = {"left": 78, "right": 26, "top": 74, "bottom": 40}
_PRICE_H = _HEIGHT - _PAD["top"] - _PAD["bottom"] - 66   # 66 reserved for volume
_VOL_H = 52


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _fmt(value: float) -> str:
    text = f"{value:.5f}".rstrip("0")
    return text if text else "0"


def build_plan_svg(plan: dict, candles: list[dict], *, width: int = _WIDTH,
                   height: int = _HEIGHT) -> str:
    """Render a plan as a self-contained SVG string (no external assets)."""
    candles = norm_candles(candles)[-140:]
    if len(candles) < 5:
        raise ValueError("Cannot draw a plan chart without enough candles.")

    levels = [_num(c["low"]) for c in candles] + [_num(c["high"]) for c in candles]
    levels = [v for v in levels if v is not None]
    for key in ("entry", "stop", "target"):
        value = _num(plan.get(key))
        if value is not None:
            levels.append(value)
    for point in ((plan.get("structure") or {}).get("swing_highs") or [])[-4:]:
        value = _num(point.get("price"))
        if value is not None:
            levels.append(value)
    for point in ((plan.get("structure") or {}).get("swing_lows") or [])[-4:]:
        value = _num(point.get("price"))
        if value is not None:
            levels.append(value)

    lo, hi = min(levels), max(levels)
    span = (hi - lo) or max(abs(hi) * 0.002, 1e-6)
    lo -= span * 0.10
    hi += span * 0.10
    span = hi - lo
    plot_w = width - _PAD["left"] - _PAD["right"]

    def y(value: float) -> float:
        return _PAD["top"] + (hi - value) / span * _PRICE_H

    def x(index: int) -> float:
        step = plot_w / max(len(candles) - 1, 1)
        return _PAD["left"] + index * step

    parts: list[str] = []
    parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
                 f'viewBox="0 0 {width} {height}" font-family="monospace">')
    parts.append(f'<rect width="{width}" height="{height}" fill="#080b10"/>')
    parts.append(f'<text x="{_PAD["left"]}" y="26" fill="#8fa3b8" font-size="13">'
                 f'{escape(str(plan.get("symbol") or "market"))} · '
                 f'{escape(str(plan.get("bias") or "undetermined"))} · '
                 f'conviction {escape(str(plan.get("conviction") or "n/a"))}</text>')
    parts.append(f'<text x="{_PAD["left"]}" y="44" fill="#5d7285" font-size="11">'
                 f'last {_fmt(_num(candles[-1]["close"]) or 0)} · '
                 f'hypothesis, not financial advice</text>')

    # ── horizontal grid: five lines, labelled on the left ──────────────────
    for step in range(5):
        value = hi - span * step / 4
        py = y(value)
        parts.append(f'<line x1="{_PAD["left"]}" y1="{py:.1f}" x2="{width - _PAD["right"]}" '
                     f'y2="{py:.1f}" stroke="#16202c" stroke-width="1"/>')
        parts.append(f'<text x="{_PAD["left"] - 8}" y="{py + 3:.1f}" fill="#5d7285" '
                     f'font-size="10" text-anchor="end">{_fmt(value)}</text>')

    # ── volume strip, only where the feed actually carries volume ─────────
    volumes = [_num(c.get("volume")) for c in candles]
    has_volume = any(v and v > 0 for v in volumes)
    vol_top = _PAD["top"] + _PRICE_H + 14
    if has_volume:
        peak = max(v for v in volumes if v) or 1.0
        for index, volume in enumerate(volumes):
            if not volume:
                continue
            bar_h = volume / peak * _VOL_H
            parts.append(f'<rect x="{x(index) - plot_w / len(candles) * 0.3:.1f}" '
                         f'y="{vol_top + _VOL_H - bar_h:.1f}" '
                         f'width="{plot_w / len(candles) * 0.6:.1f}" height="{bar_h:.1f}" '
                         f'fill="#1b2836"/>')
        parts.append(f'<line x1="{_PAD["left"]}" y1="{vol_top - 4:.1f}" '
                     f'x2="{width - _PAD["right"]}" y2="{vol_top - 4:.1f}" stroke="#16202c"/>')

    # ── candles ────────────────────────────────────────────────────────────
    step = plot_w / max(len(candles) - 1, 1)
    body_w = max(1.5, step * 0.62)
    for index, candle in enumerate(candles):
        open_v = _num(candle["open"])
        close_v = _num(candle["close"])
        high_v = _num(candle["high"])
        low_v = _num(candle["low"])
        if None in (open_v, close_v, high_v, low_v):
            continue
        up = close_v >= open_v
        colour = "#2ea88a" if up else "#d1596a"
        cx = x(index)
        parts.append(f'<line x1="{cx:.1f}" y1="{y(high_v):.1f}" x2="{cx:.1f}" '
                     f'y2="{y(low_v):.1f}" stroke="{colour}" stroke-width="1"/>')
        top, bottom = y(max(open_v, close_v)), y(min(open_v, close_v))
        parts.append(f'<rect x="{cx - body_w / 2:.1f}" y="{top:.1f}" width="{body_w:.1f}" '
                     f'height="{max(bottom - top, 1.0):.1f}" fill="{colour}"/>')

    # ── trade geometry zones: stop below/at top, target opposite ───────────
    entry = _num(plan.get("entry"))
    stop = _num(plan.get("stop"))
    target = _num(plan.get("target"))
    if entry and stop and target:
        risk_zone_colour = "#d1596a"
        reward_zone_colour = "#2ea88a"
        if target > entry:                      # long
            parts.append(f'<rect x="{_PAD["left"]}" y="{y(target):.1f}" width="{plot_w}" '
                         f'height="{y(entry) - y(target):.1f}" fill="{reward_zone_colour}" opacity="0.10"/>')
            parts.append(f'<rect x="{_PAD["left"]}" y="{y(entry):.1f}" width="{plot_w}" '
                         f'height="{y(stop) - y(entry):.1f}" fill="{risk_zone_colour}" opacity="0.12"/>')
        else:                                   # short
            parts.append(f'<rect x="{_PAD["left"]}" y="{y(entry):.1f}" width="{plot_w}" '
                         f'height="{y(target) - y(entry):.1f}" fill="{reward_zone_colour}" opacity="0.10"/>')
            parts.append(f'<rect x="{_PAD["left"]}" y="{y(stop):.1f}" width="{plot_w}" '
                         f'height="{y(entry) - y(stop):.1f}" fill="{risk_zone_colour}" opacity="0.12"/>')
        for value, colour, label in ((entry, "#e8eef5", "entry"),
                                     (stop, risk_zone_colour, "stop"),
                                     (target, reward_zone_colour, "target")):
            parts.append(f'<line x1="{_PAD["left"]}" y1="{y(value):.1f}" '
                         f'x2="{width - _PAD["right"]}" y2="{y(value):.1f}" '
                         f'stroke="{colour}" stroke-width="1.2" stroke-dasharray="5 4"/>')
            parts.append(f'<text x="{width - _PAD["right"] + 4}" y="{y(value) + 3:.1f}" '
                         f'fill="{colour}" font-size="10">{label} {_fmt(value)}</text>')

    # ── structure levels, at most four, labelled with what they are ────────
    drawn = 0
    for point in ((plan.get("structure") or {}).get("swing_highs") or [])[::-1]:
        if drawn >= 2:
            break
        value = _num(point.get("price"))
        if value is None or not (lo <= value <= hi):
            continue
        parts.append(f'<line x1="{_PAD["left"]}" y1="{y(value):.1f}" '
                     f'x2="{width - _PAD["right"]}" y2="{y(value):.1f}" '
                     f'stroke="#3a4a5c" stroke-width="1" stroke-dasharray="2 4"/>')
        parts.append(f'<text x="{_PAD["left"] + 6}" y="{y(value) - 4:.1f}" fill="#6d8296" '
                     f'font-size="9">swing high {_fmt(value)}</text>')
        drawn += 1
    drawn = 0
    for point in ((plan.get("structure") or {}).get("swing_lows") or [])[::-1]:
        if drawn >= 2:
            break
        value = _num(point.get("price"))
        if value is None or not (lo <= value <= hi):
            continue
        parts.append(f'<line x1="{_PAD["left"]}" y1="{y(value):.1f}" '
                     f'x2="{width - _PAD["right"]}" y2="{y(value):.1f}" '
                     f'stroke="#3a4a5c" stroke-width="1" stroke-dasharray="2 4"/>')
        parts.append(f'<text x="{_PAD["left"] + 6}" y="{y(value) + 12:.1f}" fill="#6d8296" '
                     f'font-size="9">swing low {_fmt(value)}</text>')
        drawn += 1

    parts.append('</svg>')
    return "".join(parts)


def write_plan_chart(plan: dict, candles: list[dict], path) -> str:
    """Write the plan chart to disk and return the path."""
    from pathlib import Path
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build_plan_svg(plan, candles), encoding="utf-8")
    return str(target)
