# Adesuwa Quant Mode — feature guide

Trading Mode is a read-only research and monitoring cockpit. It uses public Deriv candles and quotes. It has no broker/account authorization, proposal, order, or position-management path.

## Voice commands

- “Switch to trading mode” starts a catalogue scan and refreshes every 15 minutes by default (5–60 minutes configurable).
- “Stop trading mode” requests a stop after the current bounded public-data request.
- “What do you think happens next on EURUSD?” / “Give me a plan for EURUSD, 4-hour candles.” produces a directional plan with entry, stop, target, reward/risk and the reasons.
- “How many of your market calls were right?” reports the prediction tracker. “Clear the prediction history” deletes it.
- “Backtest a 20/50 SMA crossover long-only on EURUSD, one-hour candles, last 300 bars.”
- “Paper monitor a 14-period RSI reversal on Volatility 75, both directions.”
- “What does maximum drawdown mean?” uses the quant glossary.

## What it reports

- Dashboard: bullish/bearish/mixed technical structure, 20/50 SMA context, RSI14, quote freshness, regime and relative-volatility labels.
- Synthetic profile: lag-one return autocorrelation and large-return counts; these are descriptive statistics, not claims about a provider's hidden generator.
- Cross-market view: timestamp-aligned historical return correlations and exploratory next-sample lead/lag associations. They are not causal or predictive evidence.
- Backtest playback chart: historical candle view with simulated long/short entry and exit markers.
- Backtest templates: SMA crossover, RSI14 threshold reversion, and prior-N-candle breakout. Unsupported clauses are not silently discarded; the assistant should ask for simpler rules.
- Research checks: fixed-rule chronological walk-forward folds, deterministic trade-order bootstrap, nearby-parameter sensitivity grid, direction counterfactuals, and a rule-based bull/bear/risk review.
- Data checks: timestamp duplicates/order, estimated gaps, sample window, feed source, and candle/quote freshness where available.
- Optional Forex macro context: `include_macro=true` adds official calendar/news context separately from the strategy rules.
- Research card: exact candle sample, SHA-256, strategy inputs, result, assumptions, and diagnostics saved under `memory/trading/research_cards/`.
- Paper shadow: one selected instrument/strategy, forward-only simulated closes saved under `memory/trading/paper_sessions/`; it never places a real order.
- Institutional plan: ICT structure (swings, break of structure, change of character), SMC concepts (order blocks, fair value gaps, liquidity pools, premium/discount against the range equilibrium), EMA20/50/200, RSI, MACD, a candle-based order-flow proxy, and optional headline keywords. Each layer can disagree; conviction is how many agree. A flat market is reported as “no trade”, not forced into a direction. Levels are rounded to the feed's own `pip_size`.
- Prediction tracker: every plan is written to `config/trading_predictions.json` (gitignored) and later graded against real price — targets hit, stops hit, still open, hit rate, net result in risk units. No hit rate is quoted when nothing has resolved, and a plan whose feed fails stays open rather than being guessed.
- TradingView alternative: `market_view` reads TradingView's public technical screen for the major FX pairs. It is a screen of indicators, not a forecast. If the `tradingview-ta` package or the network is unavailable, the tool says so rather than substituting another feed silently. Historical candles for plans still come from Deriv, because TradingView's public endpoints do not expose account-free history.
- Plan chart: one price pane, one thin volume strip (omitted when the feed has no volume), three labelled trade levels, and at most four labelled structure levels.

## Interpretation limits

- The first backtest defaults to 300 candles (bounded 60–500); Trading Mode's monitor uses one-hour candles.
- Signals on a completed candle execute at the following candle's open. Costs are zero unless flat per-side spread/commission/slippage basis points are supplied; financing, liquidity impact, and rejected orders are not modeled.
- Returns use normalized 1x price exposure, not a personalized position size. The historical sample is not out-of-sample proof of future performance.
- Walk-forward uses fixed rules and chronological test folds; it does not claim to optimize or validate a strategy for future deployment.
- Monte Carlo resamples the observed trade-return sequence. Its percentiles are not probabilities of future profit.
- Nearby-parameter sensitivity is not a strategy optimizer. The bull/bear/risk panel is a deterministic evidence summary, not three independent AI agents.
- Ordinary stocks need a separate public historical-data provider and are not included in this Deriv implementation.
