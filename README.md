# Adesuwa — Mark LVIII desktop assistant with read-only market analysis

Adesuwa is the assistant's display name, built on **FatihMakes/Mark-LVIII**. The Windows-first voice assistant, animated holographic HUD, desktop actions, routines, memory, providers, and plugins remain intact. The face uses a measured human mesh with a restrained tapered-jaw/brow morph and a swept holographic hairline to read as Adesuwa, plus audio/text-timed lip-sync and subtle smiling, amused, skeptical, sad, anxious, concerned, curious, and surprised expressions. The market tool is read-only and never places or manages trades.

## What is implemented

- Voice-driven general desktop assistance through the existing Mark LVIII action, provider, routine, plugin, and memory architecture.
- The Mark LVIII animated face/HUD and appearance controls, including short-lived amused and skeptical expressions from explicit wording.
- `market_assistant`: open/analyze supported Forex symbols or Deriv synthetic indices using the public Deriv market-data feed.
- SMA 20/50, RSI 14, ATR 14, swing levels, conditional scenarios, and rule-based pattern flags. The experimental 3-bar projection extrapolates a recent log-price trend and shows an ATR-scaled scenario envelope (not a confidence interval). A deterministic L2 logistic classifier is also fit to up to 500 completed candles using return/momentum/RSI/volatility/body features, then evaluated on a purged chronological holdout against majority and momentum baselines. Its displayed up-score is uncalibrated, not a real-world probability; the model is refit per analysis and does not persist state or self-train on live ticks.
- The in-app chart streams public ticks into the live quote and current candle OHLC; indicators, pattern flags, and projection use completed candles only. Missing bars are not fabricated. Wheel zoom, drag pan, reset, crosshair price/time inspection, and non-overlapping legend labels are available. Live updates stop when the chart closes. The local-browser fallback is still a static snapshot.
- Optional higher-timeframe cross-checks from the same Deriv feed (off by default to keep the first response fast). A failed timeframe is identified as unavailable; it is never filled in by inference.
- `music_player`: plays local files or finds public internet-radio stations by genre/name through Radio Browser; direct public HTTP(S) radio-stream URLs are also supported. Audio runs on a separate background channel, leaves the mic open, and ducks while Adesuwa speaks; voice controls pause/resume/stop. This is radio streaming, not on-demand catalog streaming from a subscription music service.
- For Forex, opt-in macro context (off by default for faster chart responses) from official public sources: BLS iCalendar/RSS, BEA release schedule/current-release pages, Eurostat iCalendar, Federal Reserve calendar/RSS, ECB calendar/RSS, Bank of England, RBA, Bank of Canada, RBNZ, Bank of Japan, and SNB RSS; SNB also provides a dynamically discovered iCalendar. Requests are bounded, cached, and source links and coverage warnings are returned. Recent BEA pages are sampled only from its official release index.
- For synthetic symbols, macro/news collection is skipped and the report explicitly warns against applying currency-event narratives.
- Weather uses the remembered city; if none is saved, Adesuwa asks rather than silently querying GPS or sending an IP address to a geolocation service. No device location permission flow is implemented. The forecast provider is not an official emergency-alert feed, and an absent alert status must not be read as “no hazard.” News and job openings use live web search and return source links; they are search results, not a guaranteed complete feed or job board.

## Boundaries and data limitations

- Read-only market analysis only. The Deriv adapter has no account token, account data, buy/sell, order, edit, or close operation.
- Deriv quotes and candles are provider-specific; they are not universal Forex prices.
- Official central-bank release/news feeds are configured for the major currencies (USD, EUR, GBP, JPY, CHF, CAD, AUD, NZD). Dedicated upcoming-event calendars are currently available only for USD, EUR, and CHF; other currencies receive official news context, with the missing calendar coverage disclosed. Missing coverage is not evidence of no event.
- The calendars do not provide a universal consensus forecast. Actual/forecast/previous values are not invented.
- No consolidated Forex order book or market-wide order flow is available. Synthetic-index ticks are not interpreted as real-world news or Forex flow.
- The supervised classifier is fit independently for one symbol/timeframe from up to 500 candles. Its chronological holdout and baselines are a small research check, not professional validation; there is no portfolio optimizer, persistent learning, or fundamentals/news input in the model. Its displayed score is uncalibrated, and the trend-projection range is not a confidence interval. Neither model metrics nor chart patterns establish future accuracy or personalized suitability.
- Network/source availability, Deriv symbol availability, and provider terms may change. A source failure should be read with the surfaced coverage warning.
- The avatar follows explicit wording in Adesuwa's speech for short-lived expression cues (including amused and skeptical); it does not infer or store the user's emotional state. These are facial cues, not generated laugh/scoff sound effects. Expressions can also be set directly through the UI API.
- Hands-free barge-in: the microphone locally separates likely user speech from Adesuwa's speaker echo and stops queued and device-buffered playback after several consecutive speech blocks (capped at about 256 ms in difficult rooms). Room acoustics and background audio still affect detection; the ESC interrupt remains available. Audio Devices also offers live Fast, Balanced (default), and Echo-resistant sensitivity modes, with higher echo risk disclosed for Fast mode.
- `FLOAT FACE` opens a separate draggable, always-on-top, transparent companion: no card or square background, a warmer skin/hair palette with restrained mesh lines, remembered size/position, edge snapping, resize controls, and hover-only mic/quiet/interrupt/open controls. It reflects listening/thinking/speaking/mic-muted state and can reopen the full HUD.
- Live input/output captions appear in the HUD during speech. `TEACH` / “teaching mode on” applies classroom-friendly explanations with plain-language definitions and examples; “teaching mode off” returns to normal style. The preference is saved between launches.
- Voice controls include “Hey Adesuwa, stop listening for five minutes” (temporary mic privacy mute), “pause listening,” “go to sleep for ten minutes,” “resume listening,” “be quiet for two minutes” (timed output suppression), and “stop speaking.” Persistent “listen quietly,” “listen without talking,” or “stay in listening mode” suppresses spoken answers and blocks tools until “Adesuwa, what's up” or “you can talk now.” The `QUIET LISTEN` / `RESUME VOICE` button provides the same mode without relying on speech recognition. IMPORTANT: listen-only still sends microphone audio to the configured assistant provider so it can recognize the exit phrase; use the mic mute control for a true input pause. A timed mic mute automatically resumes; use the on-screen mute button to unmute early. Manually toggling the mic cancels any pending voice-mute timer.
- Background local music or a direct internet-radio station continues underneath the conversation and is ducked while the assistant speaks. On-demand music-service catalogs are not integrated.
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

This repository incorporates and adapts MARK LVIII (58). The upstream repository states **CC BY-NC 4.0**; see [`NOTICE.md`](NOTICE.md) and [`LICENSE`](LICENSE). Personal use is the intended scope; redistribution or commercial use needs careful license review and may require permission. No endorsement by the upstream author is implied. Upstream feature notes are preserved in [`UPSTREAM.md`](UPSTREAM.md). Design scope and known limitations are in [`DESIGN.md`](DESIGN.md).

## Adesuwa mode controls

- Say **“enter listen-only mode”** or **“exit listen-only mode.”** This is not a microphone mute: Gemini Live still receives microphone audio; with the modular pipeline the configured STT provider receives it, but quiet transcripts do not go to the language model. The app suppresses spoken responses and new tool calls; previously started jobs are not cancelled.
- While listening quietly, **“start classroom recap”** opts into keeping up to 12 short transcript excerpts in RAM for five minutes. **“Show classroom recap”** displays those excerpts without a model call; **“clear classroom recap”** stops capture and clears the display and buffer. Leaving listen-only also clears them. This does not change the provider’s handling or retention of audio it has received.
- Say **“switch to teaching mode”** to allow audible explanations, then ask your question naturally. **“Exit teaching mode”** restores the normal response style; **“enter listen-only mode”** explicitly restores silence. Opening headlines are off unless explicitly enabled in the opening routine.
- Say **“switch to trading mode”**, then **“show trading research”**, **“show trading backtests”**, or **“show paper trading review.”** Ask for a specific market analysis or simulation. These are research and paper records only, not broker orders or validated predictions.
- For an existing project, ask for a **project edit preview** and provide a folder. Approving the preview allows source excerpts to go to the configured coding provider but does not write files or run commands. A separate **edit and test** approval allows the existing coding agent to generate a fresh plan, modify files and run project tests. The approved job is not an application of the exact draft diff; approve only a trusted workspace. The existing undo covers agent-tracked file edits, not arbitrary test or install side effects.
