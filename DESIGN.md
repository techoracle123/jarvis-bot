# Adesuwa desktop + market co-pilot — product contract and implementation status

## Product contract

One Windows-first desktop assistant named Adesuwa, built on MARK LVIII 58. General voice-driven desktop assistance remains available; market analysis is a read-only specialist skill that opens a chart and narrates only what the selected data supports. Its original holographic face uses a real face mesh with timed mouth articulation, animated lip corners, brows, lids, and gaze for explicit happy, sad, anxious, concerned, surprised, curious, and neutral cues.

### Never in scope for the market skill

- Placing, editing, or closing orders, or accessing account credentials, balances, or trade history.
- Claims of guaranteed or calibrated profitability.
- Treating a provider-specific quote as a consolidated Forex price or feed depth as a global order book.
- Treating Deriv synthetic-index ticks as real-world Forex/news flow or assigning synthetic indices currency-event narratives.

## Implemented market path

`actions/trading_assistant.py` is discovered by the existing action loader. It uses `trading.market_data.DerivPublicData` for public active-symbol, candle, and one-shot quote data; `trading.analysis` computes deterministic indicators and conditional scenarios; `trading.chart` writes a standalone SVG/HTML chart; and thread-safe Qt signals present the report/chart in an Adesuwa-owned market window. A local-browser fallback is available if the market window cannot be shown.

The connector uses Deriv public market-data operations only. It has no account token field or trade operation. The action can cross-check selected higher timeframes against the same validated symbol. An unavailable timeframe is reported as unavailable, never inferred. A forming candle is excluded from the technical calculations.

## Source-grounded macro context

`trading/macro.py` reads public official BLS, BEA, Eurostat, Federal Reserve, and ECB calendars/release feeds/pages. It limits requests and redirects to an official-host allowlist, parses feeds without executing page scripts, caches source responses, reports freshness/coverage warnings, and preserves links and provenance. A small number of major releases can be summarized from BEA pages linked by its official current-release index. Parser/network failures are isolated per source.

Coverage is not global: official central-bank release/news feeds are configured for USD, EUR, GBP, JPY, CHF, CAD, AUD, and NZD, but upcoming-event calendars are currently parsed only for USD, EUR, and CHF. Other currencies receive source-linked official news feeds plus a warning that calendar coverage is absent. Do not treat an empty result as proof that no relevant event exists. Calendars generally do not provide consensus values, and actual/forecast/previous fields remain unset rather than fabricated. Macro text is passed to the language model as untrusted source content. Synthetic symbols skip the macro collector.

The avatar's temporary expression cue is selected only from explicit phrases in Adesuwa's own spoken transcript; it neither infers nor stores the user's emotional state. Plugins/UI code may set a known expression directly. The existing bundled wake detector is still the pretrained “Hey Jarvis” model; it is disclosed in the wake control because renaming the persona does not retrain the acoustic model.

## Accuracy and safety contract

- Show instrument/provider/timeframe and timestamps or quote-age details when supplied; do not claim freshness if it cannot be verified.
- Compute indicators and levels deterministically. The model narrates returned facts and source context; it must not manufacture missing values.
- Return a neutral/no-scenario result when rules do not align.
- Mark ATR fallback levels as estimates. Do not attach probabilities.
- Explicitly state when macro or order-flow data is unavailable or incomplete.
- Keep analysis separate from any order action; the tool has no trading/account authorization.

## Remaining limitations / possible next layers

1. Add user-selectable market-data providers and compare provider-specific quotes with explicit source labels.
2. Add upcoming-event calendars for currencies beyond USD/EUR/CHF, with individually maintained parsers and source coverage disclosure.
3. Add venue-specific order-flow/depth only if a provider documents and supplies genuine data; never imply global Forex depth.
4. Further integrate the market window with the broader desktop workspace and test on supported Windows/Qt/audio hardware.
5. Continue verifying permission tiers, routines, memory consent, undo, and activity history against the full upstream assistant experience.
6. Replace the legacy wake-word model with a validated custom Adesuwa phrase model if the user wants “Hey Adesuwa” activation; do not simply relabel “Hey Jarvis.”
7. Consider any numeric forecast feature only after documented out-of-sample/walk-forward evaluation and calibration.

## Local personal-use deployment

Keep `config/trading.json`, `memory/trading/`, API configuration, and personal memory out of Git. Use a Deriv App ID only for public market data; do not use or request an account token for this connector. Cloud AI requests follow the user-configured provider's terms and privacy policy.
