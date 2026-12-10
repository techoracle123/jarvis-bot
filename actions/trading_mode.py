"""Voice-controlled start/stop/status for the read-only quant market monitor.

The monitor's scan is unchanged: the same bounded, deterministic survey of the
Deriv universe. What changed is that entering trading mode now also produces an
institutional plan the user can act on mentally — see actions/market_plan.py —
because "switch to trading mode" that only prints an indicator table is not a
mode change.
"""
from __future__ import annotations

from core import outcome
from trading.quant_mode import monitor_status, start_monitor, stop_monitor


def trading_mode(parameters: dict, player=None, **_context) -> str:
    params = parameters or {}
    operation = str(params.get("operation") or "start").strip().casefold()
    if operation in {"start", "on", "enter", "enable"}:
        try:
            started, message = start_monitor(player, params.get("refresh_minutes", 15))
        except Exception as exc:
            return outcome.failed("trading_mode", f"could not start the read-only market monitor ({type(exc).__name__})")
        return message if started else message
    if operation in {"stop", "off", "exit", "disable"}:
        _stopped, message = stop_monitor()
        return message
    if operation in {"status", "check"}:
        return monitor_status()
    return outcome.ask("trading_mode", "whether to start, stop, or check the read-only market monitor")


TOOL = {
    "name": "trading_mode",
    "tier": "core",
    "brief": "Start or stop the continuous read-only quant scan of Deriv Forex and synthetic markets.",
    "description": (
        "Use when the user says switch to trading mode, start market monitoring, or exit/stop trading mode. "
        "Starting runs an automatic first scan over all Forex and synthetic-index instruments identified by Deriv's public active-symbol catalogue, "
        "then repeats at the requested interval (default 15 minutes; allowed 5–60). The dashboard includes trend/volatility regimes, synthetic return fingerprints, gap checks, and exploratory aligned correlations/lead-lag associations; none imply causation. It gives an initial spoken summary and later summaries when market-state aggregates change. "
        "The scanner is a deterministic quant summary of completed 1-hour candles (SMA20/SMA50 structure, RSI14, ATR14). It is descriptive, not predictive, not financial advice, and not a trade signal. "
        "Its directional reads use the same institutional layer as market_plan — market structure, order blocks, fair-value gaps, liquidity pools, order-flow proxy, sentiment — so a scan speaks the same language as a plan. "
        "It uses Deriv public read-only data only: no account authorization, proposals, order placement, or trade management. "
        "For a directional call with entry, stop and target, use the market_plan tool instead of this one; this tool only surveys conditions. "
        "Use operation=status to report whether monitoring is active, and operation=stop when the user exits trading mode."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": "start | stop | status. Default start."},
            "refresh_minutes": {"type": "INTEGER", "description": "Full-scan interval, 5–60 minutes. Default 15."},
        },
        "required": [],
    },
    "handler": trading_mode,
}
