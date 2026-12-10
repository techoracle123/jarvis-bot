"""Run a bounded historical simulation on one Deriv Forex/synthetic market."""
from __future__ import annotations

from datetime import datetime, timezone
import time

from core import outcome
from trading.backtest import backtest, strategy_rules
from trading.chart import build_backtest_svg
from trading.market_data import DerivPublicData, MarketDataError
from trading.quant_mode import classify_deriv_symbol
from trading.research import (adversarial_review, directional_counterfactuals,
                              market_profile, monte_carlo, parameter_sensitivity,
                              quality_report, save_research_card, walk_forward)


def _utc(epoch: int) -> str:
    try:
        return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError, OverflowError, OSError):
        return "unknown time"


def _format_report(result: dict, market: dict, instrument_kind: str,
                   diagnostics: dict, research_card: str = "not saved") -> str:
    candles = market["candles"]
    first, last = candles[0], candles[-1]
    win_rate = "n/a" if result["win_rate_pct"] is None else f"{result['win_rate_pct']:.1f}%"
    factor = result["profit_factor"]
    factor_text = "n/a" if factor is None else ("unbounded (no losing trades)" if factor == float("inf") else f"{factor:.2f}")
    lines = [
        f"HISTORICAL BACKTEST — {market['display_name']} [{market['symbol']}] · {instrument_kind}",
        f"Data: {market.get('source', 'Deriv public market-data API')} · {market['timeframe']} · {result['bars_used']} completed candles · {_utc(first['epoch'])} to {_utc(last['epoch'])}",
        f"Interpreted rules: {result['rules']}",
        "",
        f"Trades: {result['trade_count']} · Win rate: {win_rate} · Profit factor after configured costs: {factor_text}",
        f"Gross return: {result['gross_return_pct']:+.2f}% · Net after configured flat costs: {result['total_return_pct']:+.2f}% · Max drawdown: {result['max_drawdown_pct']:.2f}%",
        f"Baseline (same evaluation window): buy and hold {result['benchmark']['buy_hold_net_pct']:+.2f}% net "
        f"with {result['benchmark']['buy_hold_drawdown_pct']:.2f}% close-mark drawdown; cash 0.00% (no yield).",
        "",
        (f"Configured costs per side (bps): spread {result['cost_assumptions_bps_per_side']['spread_bps']:g}, commission {result['cost_assumptions_bps_per_side']['commission_bps']:g}, slippage {result['cost_assumptions_bps_per_side']['slippage_bps']:g}. "
         if result['costs_included'] else "COSTS NOT INCLUDED: no spread, commission, or slippage estimate was supplied; net equals gross. Financing, liquidity impact, and rejected orders are not modeled. "),
        "Returns use normalized 1x price exposure, not a personalized position size; configured costs are flat estimates, not historical quotes.",
        "",
        result["limitations"],
        "",
        f"Data quality: {diagnostics['quality']['candle_count']} candles, {diagnostics['quality']['duplicate_timestamps']} duplicate timestamps, {diagnostics['quality']['gap_count']} time gaps, estimated {diagnostics['quality']['estimated_missing_candles']} missing bars. Gaps may include normal market closures.",
        f"Regime at sample end: {diagnostics['profile']['regime']} · relative volatility {diagnostics['profile']['volatility']} · lag-1 return autocorrelation {diagnostics['profile']['lag1_autocorrelation'] if diagnostics['profile']['lag1_autocorrelation'] is not None else 'n/a'}.",
    ]
    walk = diagnostics["walk_forward"]
    if walk.get("total_return_pct") is None:
        lines.append(f"Walk-forward: {walk['note']}")
    else:
        fold_text = "; ".join(f"fold {row['fold']} {row['return_pct']:+.1f}% ({row['trades']} trades)" for row in walk["folds"])
        lines.append(f"Walk-forward fixed-rule net-after-configured-cost return: {walk['total_return_pct']:+.2f}% · {fold_text}")
    mc = diagnostics["monte_carlo"]
    if mc.get("median_return_pct") is None:
        lines.append(f"Monte Carlo: {mc['note']}")
    else:
        lines.append(f"Monte Carlo order-bootstrap return (5th/median/95th percentile): {mc['p05_return_pct']:+.1f}% / {mc['median_return_pct']:+.1f}% / {mc['p95_return_pct']:+.1f}%; 95th-percentile drawdown {mc['p95_drawdown_pct']:.1f}%. {mc['note']}")
    sensitivity = diagnostics["sensitivity"]
    if sensitivity.get("spread_pct_points") is not None:
        lines.append(f"Nearby-parameter sensitivity: net-after-configured-cost return span {sensitivity['min_return_pct']:+.1f}% to {sensitivity['max_return_pct']:+.1f}% ({len(sensitivity['results'])} variants). {sensitivity['note']}")
        grid = " | ".join(f"{row['parameters']} → {row['return_pct']:+.1f}% / DD {row['drawdown_pct']:.1f}% / {row['trades']} trades"
                            for row in sensitivity["results"])
        lines.append("Sensitivity grid (parameters → net return / drawdown / trades): " + grid)
    else:
        lines.append("Nearby-parameter sensitivity: no valid variants available.")
    counterfactuals = diagnostics.get("counterfactuals", [])
    if counterfactuals:
        lines.append("Direction counterfactuals (same rules/data; no parameter change): " + " · ".join(
            f"{row['direction']} {row['return_pct']:+.1f}% net/{row['drawdown_pct']:.1f}% DD ({row['trades']} trades)"
            for row in counterfactuals))
    review = diagnostics["review"]
    lines.extend(["", "BULL / BEAR / RISK REVIEW (rule-based, not three independent AI models):",
                  f"Bull case: {review['bull_case']}", f"Bear case: {review['bear_case']}",
                  f"Risk case: {review['risk_case']}",
                  f"Reproducibility card: {research_card}"])
    if result["trades"]:
        lines.extend(["", "Most recent simulated trades:"])
        for trade in result["trades"][-8:]:
            lines.append(
                f"{trade['side'].upper()} {_utc(trade['entry_epoch'])} → {_utc(trade['exit_epoch'])}: "
                f"{trade['entry_price']:.8g} → {trade['exit_price']:.8g}, {trade['return_pct']:+.2f}% gross"
            )
    else:
        lines.extend(["", "No completed trades were generated by these rules in this sample; this is not evidence the strategy will or will not work later."])
    return "\n".join(lines)


def strategy_backtest(parameters: dict, player=None, **_context) -> str:
    """Translate a supported explicit rule template into a historical simulation."""
    params = parameters or {}
    requested = str(params.get("symbol") or "").strip()
    strategy_type = str(params.get("strategy_type") or "").strip().casefold()
    timeframe = str(params.get("timeframe") or "1h").strip().lower()
    if not requested:
        return outcome.ask("strategy_backtest", "which one Forex or Deriv synthetic instrument to backtest")
    if not strategy_type:
        return outcome.ask("strategy_backtest", "which supported strategy rule to simulate")
    try:
        bars = max(60, min(500, int(params.get("bars", 300))))
        rule_params = {
            "direction": params.get("direction", "both"),
            "fast_period": params.get("fast_period", 20),
            "slow_period": params.get("slow_period", 50),
            "oversold": params.get("oversold", 30),
            "overbought": params.get("overbought", 70),
            "lookback": params.get("lookback", 20),
            "spread_bps": params.get("spread_bps", 0),
            "commission_bps": params.get("commission_bps", 0),
            "slippage_bps": params.get("slippage_bps", 0),
        }
        # Fail on an unsupported/invalid rule before touching the network.
        try:
            rules = strategy_rules(strategy_type, rule_params)
        except ValueError as exc:
            return outcome.ask("strategy_backtest", str(exc))
        provider = DerivPublicData()
        symbol, display = provider.resolve_symbol(requested)
        metadata = next((row for row in provider.active_symbols()
                         if str(row.get("symbol") or "") == symbol), {"symbol": symbol})
        kind = classify_deriv_symbol(metadata)
        if kind not in {"forex", "synthetic"}:
            return outcome.failed(
                "strategy_backtest",
                "this instrument is not identified as Forex or a synthetic index in Deriv's public catalogue; no backtest was run",
                symbol=requested,
            )
        market = provider.candles_resolved(symbol, display, timeframe, bars)
        received = time.time()
        rows = list(market.get("candles") or [])
        granularity = int(market.get("granularity") or 0)
        # Ignore a candle that had not closed when the feed response was received.
        if rows and granularity and int(rows[-1].get("epoch") or 0) + granularity > received:
            rows = rows[:-1]
        if len(rows) < 30:
            return outcome.failed("strategy_backtest", "the public feed returned too few completed historical candles")
        market["candles"] = rows
        market["received_epoch"] = received
        result = backtest(rows, strategy_type, rule_params)
        quality = quality_report(rows, granularity)
        profile = market_profile(rows)
        walk = walk_forward(rows, strategy_type, rule_params)
        monte = monte_carlo(result["trades"], f"{symbol}:{timeframe}:{strategy_type}:{rows[-1].get('epoch')}")
        sensitivity = parameter_sensitivity(rows, strategy_type, rule_params)
        counterfactuals = directional_counterfactuals(rows, strategy_type, rule_params)
        review = adversarial_review(result, walk, sensitivity)
        diagnostics = {"quality": quality, "profile": profile, "walk_forward": walk,
                       "monte_carlo": monte, "sensitivity": sensitivity,
                       "counterfactuals": counterfactuals, "review": review}
        research_card = "not saved"
        try:
            research_card = str(save_research_card(symbol, timeframe, strategy_type,
                                                   rule_params, rows, result, diagnostics))
        except Exception as exc:
            research_card = f"not saved ({type(exc).__name__})"
        report = _format_report(result, market, kind, diagnostics, research_card)
        if params.get("include_macro") is True and kind == "forex":
            try:
                from trading.macro import format_context, get_context
                macro = format_context(get_context(symbol))
                report += ("\n\nOFFICIAL EVENT/NEWS CONTEXT (separate from the technical backtest; not used by its rules):\n"
                           + outcome.untrusted("official-macro-sources", macro[:12_000]))
            except Exception as exc:
                report += f"\n\nOfficial event context unavailable ({type(exc).__name__}); no macro conclusion is included."
        elif kind == "synthetic":
            report += "\n\nOfficial macro event context is not applied to a synthetic index."
        if player:
            try:
                svg = build_backtest_svg(market, result["trades"])
                if callable(getattr(player, "show_market_chart", None)):
                    player.show_market_chart(f"BACKTEST — {display}", svg, report)
                player.show_content(f"BACKTEST — {display}", report)
                player.write_log(f"SYS: Read-only historical backtest completed for {display}; no trades were placed.")
            except Exception:
                try:
                    player.show_content(f"BACKTEST — {display}", report)
                except Exception:
                    pass
        # Include the exact selected rule text in the tool result, so the voice
        # response can explain what was tested rather than imply a vague match.
        return report
    except (ValueError, MarketDataError) as exc:
        return outcome.failed("strategy_backtest", str(exc), symbol=requested, strategy=strategy_type, timeframe=timeframe)
    except Exception as exc:
        return outcome.failed(
            "strategy_backtest",
            f"the historical simulation could not be completed ({type(exc).__name__}); no trade was placed",
            symbol=requested,
        )


TOOL = {
    "name": "strategy_backtest",
    "tier": "core",
    "brief": "Backtest a clearly described supported strategy on one Deriv Forex/synthetic instrument using public historical candles; simulation only.",
    "description": (
        "Use when the user asks to backtest a strategy in Trading Mode. The user may describe the rules naturally; map them only to one of the explicit templates below and run automatically when the mapping is unambiguous. Do not ask for confirmation if the strategy is clear. If it contains unsupported rules (such as EMA, custom stops, trailing exits, multiple indicators, or ambiguous entry/exit semantics), ask the user to simplify or clarify rather than silently dropping conditions. "
        "One instrument is required: if the user did not name one and no single instrument is clearly selected in context, ask which market. Supported templates: sma_crossover (fast/slow SMA cross), rsi_reversal (RSI14 thresholds with exits at 50), breakout (close beyond prior N-candle high/low). Directions are long_only, short_only, or both. "
        "Returns use completed historical candles; a signal at candle close executes at the next candle open. At most 500 candles are fetched. Gross results are always reported; optional flat per-side spread_bps, commission_bps, and slippage_bps estimates produce a separate net-after-configured-costs result. Default costs are zero and must be disclosed. Financing, liquidity impact, and execution constraints remain excluded. Report the exact interpreted rules and historical sample. "
        "Optional include_macro=true adds separate official Forex calendar/news context; it is never blended into the technical strategy. This is a simplified simulation, not a prediction or trade recommendation. It never accesses an account or places/manages trades. Only Deriv Forex and synthetic indices are accepted; ordinary stocks are not supported by this feed."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "symbol": {"type": "STRING", "description": "One instrument, e.g. EURUSD or Volatility 75 Index. Ask if not clear."},
            "strategy_type": {"type": "STRING", "description": "sma_crossover | rsi_reversal | breakout; select only if the user's described rules map clearly."},
            "direction": {"type": "STRING", "description": "long_only | short_only | both. Default both, unless the user specifies direction."},
            "timeframe": {"type": "STRING", "description": "1m, 5m, 15m, 30m, 1h, 4h, or 1d. Default 1h."},
            "bars": {"type": "INTEGER", "description": "Historical candles, 60–500; default 300."},
            "fast_period": {"type": "INTEGER", "description": "SMA fast period (sma_crossover only), default 20."},
            "slow_period": {"type": "INTEGER", "description": "SMA slow period (sma_crossover only), default 50."},
            "oversold": {"type": "NUMBER", "description": "RSI oversold threshold (rsi_reversal only), default 30."},
            "overbought": {"type": "NUMBER", "description": "RSI overbought threshold (rsi_reversal only), default 70."},
            "lookback": {"type": "INTEGER", "description": "Prior-candle breakout window (breakout only), default 20."},
            "spread_bps": {"type": "NUMBER", "description": "Optional estimated spread in basis points per side; default 0 (gross-only)."},
            "commission_bps": {"type": "NUMBER", "description": "Optional estimated commission in basis points per side; default 0."},
            "slippage_bps": {"type": "NUMBER", "description": "Optional estimated slippage in basis points per side; default 0."},
            "include_macro": {"type": "BOOLEAN", "description": "For Forex, add official event/news context separately from the technical backtest; default false."},
        },
        "required": ["symbol", "strategy_type"],
    },
    "handler": strategy_backtest,
}
