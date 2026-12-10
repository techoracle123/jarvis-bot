"""Static navigation for the read-only market workspace."""
PAGES = {
    "overview": ("Trading workspace", "Read-only research · no broker connection or live orders",
                 "Say ‘show trading research’, ‘show trading backtests’, or ‘show paper trading review’.\n"
                 "Ask Adesuwa to research a symbol or start the read-only market monitor."),
    "research": ("Market research", "Public market data · check source and timeframe",
                 "Ask for a symbol and timeframe, or request a cross-market comparison. "
                 "Regimes and correlations are descriptive, not trade signals."),
    "backtests": ("Strategy evaluation", "Historical simulation · not professional validation",
                  "Specify the instrument, timeframe, strategy and assumed spread, commission and slippage. "
                  "Compare net returns, drawdown, and the passive benchmark. Ask for a chronological holdout."),
    "paper": ("Paper trading review", "Simulated records only · no orders are routed",
              "Ask to review your paper trades, including open risk, realized results and missing assumptions."),
}
