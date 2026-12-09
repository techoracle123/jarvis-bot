"""A concise, deterministic glossary for terms used in Adesuwa's quant reports."""
from __future__ import annotations

_GLOSSARY = {
    "sma": "A simple moving average is the arithmetic mean of recent candle closes. A fast/slow cross describes a lagging price relationship; it is not a forecast.",
    "rsi": "RSI14 summarizes recent up versus down closes on a 0–100 scale. High/low thresholds describe momentum conditions; they do not guarantee reversal.",
    "atr": "ATR14 estimates recent candle range/volatility in price units. It is not a direction indicator and does not define a guaranteed stop distance.",
    "drawdown": "Maximum drawdown is the largest peak-to-trough decline in the simulated equity path. Candle-close estimates can miss intrabar moves and costs can make it worse.",
    "walk forward": "Walk-forward testing evaluates fixed rules on chronological later segments after earlier history is used as indicator warm-up. It is not proof of future performance, and the current tool does not optimize rules on training data.",
    "monte carlo": "The report resamples observed trade returns in random order. Its ranges show sensitivity to trade sequencing under that sample, not the probability that future returns will fall in that range.",
    "profit factor": "Profit factor is gross winning P&L divided by absolute losing P&L, using the tool's normalized exposure. Costs are included only when you supplied flat cost estimates.",
    "correlation": "Correlation measures how two historical return series moved together over aligned samples. It can change, may be spurious, and does not establish causation.",
    "lead lag": "A lead–lag association checks whether one series was correlated with another one candle later in this sample. It is exploratory and not a causal signal.",
    "regime": "The market regime label summarizes recent moving-average structure and relative volatility. It is a compact description of recent data, not a stable market state.",
    "autocorrelation": "Lag-1 return autocorrelation compares each return with the prior return. A short-sample estimate can be noisy and does not reveal a synthetic index's hidden generator.",
    "slippage": "Slippage is the difference between an assumed and actual execution price. A flat basis-point estimate is only a user-supplied approximation; historical candle data does not reconstruct it.",
    "backtest": "A backtest applies explicit rules to past candles. This app executes a signal at the next candle open, ignores unconfigured costs, and does not establish that a strategy will work live.",
}


def quant_tutor(parameters: dict, **_context) -> str:
    params = parameters or {}
    topic = " ".join(str(params.get("topic") or "").casefold().split())
    if not topic:
        return "Which quant term should I explain? Try SMA, RSI, ATR, drawdown, walk-forward, Monte Carlo, correlation, lead-lag, or slippage."
    matches = [(name, explanation) for name, explanation in _GLOSSARY.items()
               if name in topic or topic in name]
    if not matches:
        return ("I don't have a vetted explanation for that term in the quant glossary. "
                "Ask me to explain a report field or one of: SMA, RSI, ATR, drawdown, walk-forward, "
                "Monte Carlo, profit factor, correlation, lead-lag, regime, autocorrelation, or slippage.")
    return "\n".join(f"{name.upper()}: {text}" for name, text in matches)


TOOL = {
    "name": "quant_tutor",
    "tier": "core",
    "brief": "Explain quant-report terms and the limits of their interpretation.",
    "description": (
        "Use when the user asks what a Trading Mode or backtest metric means. Give a concise, plain-language explanation grounded in the glossary; "
        "do not turn historical metrics into a buy/sell recommendation or imply predictive certainty."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {"topic": {"type": "STRING", "description": "Quant concept or metric to explain."}},
        "required": ["topic"],
    },
    "handler": quant_tutor,
}
