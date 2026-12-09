# Adesuwa — Mark LVIII desktop assistant with read-only market analysis

Adesuwa is the assistant's display name, built on **FatihMakes/Mark-LVIII**. The Windows-first voice assistant, animated holographic HUD, desktop actions, routines, memory, providers, and plugins remain intact. The face uses a measured human mesh with a restrained tapered-jaw/brow morph and a swept holographic hairline to read as Adesuwa, plus audio/text-timed lip-sync and subtle smiling, sad, anxious, concerned, curious, and surprised expressions. The market tool is read-only and never places or manages trades.

## What is implemented

- Voice-driven general desktop assistance through the existing Mark LVIII action, provider, routine, plugin, and memory architecture.
- The Mark LVIII animated face/HUD and appearance controls.
- `market_assistant`: open/analyze supported Forex symbols or Deriv synthetic indices using the public Deriv market-data feed.
- Public candle snapshots, deterministic SMA 20/50, RSI 14, ATR 14, swing levels, conditional target/invalidation scenarios, and no numeric probability claims. A still-forming candle is excluded from calculations. When the in-app chart is open, a read-only Deriv tick subscription updates its quote marker; candle history and technical levels remain the fetched snapshot. Set `live_updates=false` for a one-time view. The feed stops when the chart closes; a browser fallback remains a static snapshot.
- Optional higher-timeframe cross-checks from the same Deriv feed (off by default to keep the first response fast). A failed timeframe is identified as unavailable; it is never filled in by inference.
- A standalone SVG chart with scenario levels, displayed in an Adesuwa-owned market window, with a local-browser fallback.
- For Forex, opt-in macro context (off by default for faster chart responses) from official public sources: BLS iCalendar/RSS, BEA release schedule/current-release pages, Eurostat iCalendar, Federal Reserve calendar/RSS, ECB calendar/RSS, Bank of England, RBA, Bank of Canada, RBNZ, Bank of Japan, and SNB RSS; SNB also provides a dynamically discovered iCalendar. Requests are bounded, cached, and source links and coverage warnings are returned. Recent BEA pages are sampled only from its official release index.
- For synthetic symbols, macro/news collection is skipped and the report explicitly warns against applying currency-event narratives.
- Weather uses the remembered city; if none is saved, Adesuwa asks rather than silently querying GPS or sending an IP address to a geolocation service. No device location permission flow is implemented. The forecast provider is not an official emergency-alert feed, and an absent alert status must not be read as “no hazard.” News and job openings use live web search and return source links; they are search results, not a guaranteed complete feed or job board.

## Boundaries and data limitations

- Read-only market analysis only. The Deriv adapter has no account token, account data, buy/sell, order, edit, or close operation.
- Deriv quotes and candles are provider-specific; they are not universal Forex prices.
- Official central-bank release/news feeds are configured for the major currencies (USD, EUR, GBP, JPY, CHF, CAD, AUD, NZD). Dedicated upcoming-event calendars are currently available only for USD, EUR, and CHF; other currencies receive official news context, with the missing calendar coverage disclosed. Missing coverage is not evidence of no event.
- The calendars do not provide a universal consensus forecast. Actual/forecast/previous values are not invented.
- No consolidated Forex order book or market-wide order flow is available. Synthetic-index ticks are not interpreted as real-world news or Forex flow.
- Technical levels describe conditional scenarios from historical candles, not predictions, recommendations, or guarantees. This is a personal research tool, not financial advice.
- Network/source availability, Deriv symbol availability, and provider terms may change. A source failure should be read with the surfaced coverage warning.
- The avatar follows explicit wording in Adesuwa's speech for short-lived expression cues; it does not infer or store the user's emotional state. Expressions can also be set directly through the UI API.
- Hands-free barge-in: the microphone locally separates likely user speech from Adesuwa's speaker echo and stops playback after several consecutive speech blocks. Room acoustics still affect detection; the ESC interrupt remains available.
- Voice controls include “Hey Adesuwa, stop listening for five minutes” (temporary privacy mute), “pause listening,” “go to sleep for ten minutes,” “resume listening” (when the mic is not currently muted), “be quiet for two minutes” (suppress audio replies without muting the mic), “resume speaking” (end timed quiet early), and “stop speaking.” A timed mic mute automatically resumes; use the on-screen mute button to unmute early. Manually toggling the mic cancels any pending voice-mute timer.
- The controls panel can pin the Adesuwa window above other windows.
- Offline conversation is supported by the existing local-provider pipeline: select a local LLM endpoint (for example, Ollama with a model downloaded), **Whisper on this computer** for recognition, and a local system voice or downloaded Piper voice for speech. Install/download provider dependencies and models while online first; Gemini Live is online-only. Once the local stack is ready, ordinary conversation and local desktop actions can run without cloud AI, but web search, live prices/candles, charts, and other network-backed actions still need internet. Public market data uses Deriv's unauthenticated WebSocket endpoint and needs no App ID; the market connector currently covers Deriv Forex and synthetic symbols, not every stock or broker.
- The optional bundled wake-word model is pretrained for “Hey Jarvis”; changing the assistant's name does not retrain that model. The wake control tooltip discloses this limitation. A custom “Hey Adesuwa” model remains future work.

## Setup on Windows

1. Use the Python installation that successfully ran setup on your laptop (Python 3.13 worked in the reported setup). In PowerShell, verify it with `py -0p`, then run `py -3.13 setup.py` from this directory. Setup installs the declared requirements and Playwright browsers.
2. Market data defaults to `wss://api.derivws.com/trading/v1/options/ws/public`; this public read-only endpoint requires no App ID or account token. If Deriv provides you a different secure public endpoint, set `$env:DERIV_WS = "wss://..."` before launching.
3. Launch with `py -3.13 main.py` and complete Adesuwa's AI/provider setup. Market narration uses the already-configured assistant provider.
4. Try: “Open EURUSD on the one-hour chart and analyze it.” Supported chart frames: `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, and `1d`.

Keep `config/trading.json`, API configuration, user memory, and generated runtime data private. These paths are ignored by Git.

## Verification

Run the offline test suite:

```powershell
py -3.13 -m unittest discover -s tests -v
```

Parser and action tests use fixtures/mocks so they do not require the live sources. The full assistant, Qt windowing, audio stack, and Windows automation need a Windows desktop to verify end-to-end.

## Source and license

This repository incorporates and adapts MARK LVIII (58). The upstream repository states **CC BY-NC 4.0**; see [`NOTICE.md`](NOTICE.md) and [`LICENSE`](LICENSE). Personal use is the intended scope; redistribution or commercial use needs careful license review and may require permission. No endorsement by the upstream author is implied. Upstream feature notes are preserved in [`readme.md`](readme.md). Design scope and known limitations are in [`DESIGN.md`](DESIGN.md).
