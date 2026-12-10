# ADESUWA — the whole project, feature by feature

MARK LVIII · Python 3.11 + PyQt6 · no Electron · worker threads do the work, Qt
widgets are touched only on the Qt thread through signals.

This is an inventory, not a brochure: every feature, where it lives, and whether
it is proven. **"Proven" means covered by an automated test that runs green on
this machine. "Unverified" means the code is written but cannot be exercised
here** (no audio hardware, no `libGL`/`libxkbcommon`, no live network from the
sandbox) — it must not be assumed to work.

---

## 1. At a glance

| Area | Files | Lines | State |
|---|---|---|---|
| `main.py` (session, tools, loops) | 1 | 3,619 | proven logic, UI unverified |
| `core/` | 77 | 24,412 | mostly proven |
| `actions/` | 33 | 16,379 | 30 live actions |
| `trading/` | 16 | 5,652 | proven on synthetic data, live unverified |
| `gui/` | 14 | 12,628 | **unverified at runtime** |
| `providers/` | 12 | 5,942 | proven |
| `dashboard/` | 2 | 1,325 | firewall proven, server unverified |
| `memory/` | 3 | 1,278 | proven |
| `core/tasks/` | 9 | ~2,500 | proven logic |
| `core/routines/` | 3 | ~600 | proven |
| `tests/` | 48 | 5,542 | **466 passed / 96 subtests** |

---

## 2. The assistant's own tools

### 2.1 Core tools (declared in `main.py`, always present)

| Tool | What it does |
|---|---|
| `system_status` | Real CPU, RAM, GPU load, CPU temperature, uptime, process count. |
| `screen_process` | Captures the screen or the webcam and sends the image to the model. This is the assistant's only eyes. |
| `close_camera` | Closes the live camera view. |
| `manage_monitor` | Add / remove / list background topic watches. Crypto and finance topics are refused. |
| `shutdown_jarvis` | Quits the assistant. Explicitly refuses thanks and "bye". |
| `save_memory` | Stores a personal fact. Silent by design. |
| `recall_memory` | Reads stored facts back. |
| `undo` | Reverses the last reversible action (`core/undo.py`, depth 10). |

### 2.2 Actions (30 live, discovered from `actions/*.py`)

Each is a module with a `TOOL` (or `TOOL_<NAME>`) declaration and a handler.
`core/action_loader.py` finds every `TOOL`/`TOOL_<NAME>` dict at module level and
validates name, description, parameters and handler.

**Work and code**
| Action | What it does |
|---|---|
| `dev_agent` | The Project Builder: pick a workspace, inspect and plan, preview edits, approve consequential commands, progress/cancel, run tests, verify, roll back. `mode='improve'` edits an existing project. |
| `code_helper` | Write, edit, explain, run or build code files. |
| `background_tasks` | Long work on a background thread: research, many-source comparison, long builds. |
| `file_controller` | List, create, delete, move, copy, rename, read, write, find, disk usage. |
| `file_processor` | Act on a file the user uploaded or dropped on the window. |

**Desktop control**
| Action | What it does |
|---|---|
| `open_app` | Opens one application, matched against what is actually installed. |
| `computer_control` | Type, click, hotkeys, scroll, mouse move, screenshots, find on-screen elements, close an app. |
| `computer_settings` | Volume, mute, brightness, media playback, window management, shortcuts, typing. |
| `desktop_control` | Wallpaper (file, URL, slideshow) and desktop tidy-up. |
| `window_control` | An application's windows by the app's name: minimise, maximise, restore, snap left/right, focus, move, resize, close. |
| `send_message` | WhatsApp / Telegram / other messaging. |

**Media**
| Action | What it does |
|---|---|
| `music_player` | Local tracks and internet radio via the Radio Browser directory. |
| `video_player` | Video or picture on the assistant's own display, plus close/mute/unmute. |
| `youtube_video` | Play, summarise, info, trending. |
| `flight_finder` | Google Flights search, spoken options. |
| `game_updater` | The only Steam/Epic tool: install, download, update, list, status. |
| `browser_control` | Playwright browsing. **Not loaded unless `playwright` is installed.** |

**Trading (read-only — no account, no order, no execution anywhere)**
| Action | What it does |
|---|---|
| `trading_mode` | Switch trading mode on/off; on, runs a first scan over all supported markets. |
| `market_assistant` | Open, inspect, analyse, or train/retrain the quant model for a pair or synthetic index. |
| `market_plan` | The institutional plan: ICT structure, SMC, momentum, order-flow proxy, headline keywords, official event risk, **plus** higher-timeframe confluence, session timing, a geometry sample and a risk/size line. Entry, stop and target with reasons. |
| `market_plan_status` | Re-grade every open plan against public candles; the tracker. |
| `market_analytics` | Expectancy, profit factor, average win/loss, streaks, per-instrument breakdown. |
| `market_plan_clear` | Delete the prediction history (irreversible, asks first). |
| `market_view` | TradingView's public technical screen as an alternative feed. |
| `strategy_backtest` | Transparent backtest of one of the supported rule templates. |
| `paper_trading` | Forward-only paper shadow tracking; review the ledger. |
| `quant_tutor` | Plain-language explanation of any Trading Mode or backtest metric. |

**Information**
| Action | What it does |
|---|---|
| `web_search` | Web search, and news mode (world / country / Nigeria). |
| `weather_report` | Real weather: now, today, coming days. |
| `reminder` | Timed reminder. |
| `routines` | Create and manage routines — things the assistant does on its own. |

---

## 3. Trading engine (`trading/`, 16 modules)

| Module | Role |
|---|---|
| `market_data.py` | Read-only Deriv public WebSocket adapter. No account, proposal, buy, sell or order code. Fetches candles and quote concurrently. |
| `feed.py` | `MarketFeed` with a Deriv primary and TradingView alternative; `StooqFeed` fallback for indices Deriv has no listing for. 28 tests. |
| `intelligence.py` | The core read: SMA/EMA/RSI(Wilder)/MACD/ATR/Bollinger/Donchian/VWAP, swing points, market structure (BOS/CHoCH), order blocks, fair value gaps, liquidity pools, premium/discount, session, order-flow proxy, headline sentiment, `build_trade_plan`. 45 tests. |
| `confluence.py` | The layers one chart cannot give: timeframe ladder 1m→1d, higher-timeframe agreement (a disagreement caps conviction, never reverses), session/liquidity timing, geometry sampler. 23 tests. |
| `sizing.py` | Position size from equity, risk % and stop distance. `Decimal`, always rounded down, refuses with a reason. 11 tests. |
| `tracker.py` | Writes every plan down and grades what price did. `canon_symbol`, `has_geometry` gate, `update_tracked`, `summary`, `analytics`, streaks. 29 tests. |
| `plan_chart.py` | Clean SVG chart: one price pane, one thin volume strip, at most four labelled levels. 7 tests. |
| `quant_mode.py` | Background read-only scan of all supported markets, ranked by conviction. |
| `analysis.py` | Chart summaries, conditional scenarios, experimental projections. |
| `backtest.py` | Small transparent OHLC backtester; signals on completed closes, execution at the next open, before costs. |
| `chart.py` | Self-contained offline SVG chart from validated candles. |
| `forecast.py` | Small-sample projections with a rolling historical audit against a naive baseline. |
| `paper.py` | Forward-only paper shadow tracker. |
| `macro.py` | No-key official economic calendar and news (BLS, BEA, Eurostat, Fed, ECB, BoE, RBA, BoC, RBNZ, BoJ, SNB). |
| `research.py` | Deterministic diagnostics and backtest robustness helpers. |
| `QUANT_GUIDE.md` | The glossary `quant_tutor` answers from. |

**Honest by construction:** every module says what it is not. The plan ends
"This is a hypothesis from public data, not financial advice." The geometry
sample says "NOT a hit rate for this signal". Expectancy says a handful of
trades is noise. Nothing places an order.

---

## 4. Voice, hearing and interruption

| Module | Role |
|---|---|
| `core/echo.py` | Echo cancellation / voice detection. Band energies, adaptive echo floor, 3–4 blocks of evidence. |
| `core/barge.py` | Barge-in gate: energy breakout against the room's echo. |
| `core/stt.py` | Speech to text (Whisper). |
| `core/tts.py` + `providers/tts_*.py` | Piper, ElevenLabs, system TTS. |
| `core/viseme.py` | Lip-sync visemes for the avatar. |
| `core/audio_output.py` | Playback. |
| `core/audio_devices.py` | Device enumeration and choice. |
| `core/speech_languages.py` | Language table, names, BCP-47. |
| `core/language.py` | Detects the language actually being spoken, per utterance. |
| `core/wake_word.py` | Optional wake word (`hey_jarvis`). **Plain "wake up"/"go to sleep" also work — wake-word-only is deliberately not the behaviour.** |
| `core/hotkey.py` | Push-to-talk chord (Ctrl+Space). |
| `core/voice_commands.py` | Parses mode and control phrases in many languages. |

**Barge-in during a spoken reply:** `main.py` watches for user speech while
`_is_speaking`, and on a candidate drains the input queue, aborts and restarts
audio, clears the speaking flag, resets visemes and interrupts the engine. The
reply does not have to finish. *Proven on the synthetic session path
(`tests/test_interrupt_live.py`, 6 tests); the real microphone is unverified
here because there is no audio hardware.*

---

## 5. Modes — real switches, not announcements

`core/mode_state.py` is the single source of truth: `new_state`, `apply`,
`Transition`, `describe`. Actions `TEACHING_ON/OFF`, `LISTEN_ONLY_ON`,
`RESUME_OUTPUT`, `SLEEP`, `WAKE_UP`.

- **Sleep** sets sleeping + listen-only. **Wake** clears them.
- **Listen-only** keeps listening and transcribing, says nothing, blocks tools
  that would speak, and never persists classroom speech.
- **Teaching** is distinguishable in the HUD, answers classroom questions
  naturally and audibly, and is silent unless addressed (`core/teaching.py`
  decides whether the speech was addressed to the assistant).
- **Trading** transforms the interface (QUANT overlay + TRADE switch).

All four are mirrored from the header buttons through `_apply_mode_state`, so
the button, the chip and the state can never disagree. 13 + 9 + 10 tests.

---

## 6. The interface (`gui/`, 14 modules, **unverified at runtime**)

| Module | Role |
|---|---|
| `window.py` | ~3,650 lines. Header bar (58 px) with FACE / LISTEN / TEACH / TRADE, state chip, clock; side panels; content panel; log. |
| `floating_face.py` | The draggable, resizable desktop companion. Shows no "listening" caption while listening. |
| `hud.py` | `HudCanvas` — the one living HUD screen. |
| `overlays.py` | ~2,250 lines, 11 overlays: setup, customise, plugin manager, confirm banner, audio devices, memory, plugin settings, remote key, **trading mode**, and the HUD ticker. All inset by `HEADER_H = 58` so mode changes never cover the header buttons. |
| `providers_panel.py` | Engine/voice/LLM/STT/TTS choice, live-model ladder, slots, background requests, coding model, autostart, UI scale. |
| `market_chart.py` | The clean plan/backtest chart surface. |
| `metrics.py` | Gauges. |
| `lock_screen.py` | Face Lock with PIN. |
| `theme.py` / `style.py` / `look.py` | Theme, CSS, accents and face tones. |
| `reactor.py` | The Arc Reactor centrepiece. |
| `widgets.py` | Shared widgets. |

**HUD styles:** `deck`, `face`, `core` — user-switchable, remembered.
**Face colour:** user-selectable (natural / amber / deep / custom).
**Floating companion:** the active centrepiece (face *or* Arc Reactor), drag,
resize, position and always-on-top all remembered.

---

## 7. Memory

`memory/memory_manager.py` — categorised long-term memory: `identity`,
`preferences`, `projects`, `relationships`, `wishes`, `notes`. Searchable,
inspectable through the memory overlay, deletable. Trimmed to a limit with a
notifier. Session summaries saved and replayed as the next briefing's opening.

`memory/config_manager.py` — the whole settings surface: API keys, assistant and
user name, voice, wake word, push-to-talk, HUD style, avatar colour, floating
companion, UI scale, thinking, turn tuning, proactive audio, media resolution,
briefing, news, devices, plugins, providers, live models.

---

## 8. Routines, reminders and background work

`core/routines/` — `rules.py` (when a time rule fires), `engine.py` (the store,
the scheduler, grace, quiet hours), `desktop.py` (where they live, the defaults).

Three triggers: **time** (once, weekly, monthly, every N minutes), **startup**,
**idle** (user quiet for N minutes, at most every M). Four kinds: `say`,
`prompt`, `task`, `builtin`.

Built-ins: **Opening briefing** (startup), **Check-in** (idle 15 min, every 20),
**News watch** (every 30 min).

### The announcement gate (`core/announce.py`)

Nothing the assistant decides to say on its own is said until you say yes.
Before any unprompted announcement it **asks** — one short spoken question plus
a **yes/no banner** (`🔔 HEAR IT? / ▸ YES, TELL ME / NOT NOW`) — and only says
the thing after a yes. Saying "no" costs nothing and is forgotten, so it asks
again next time; a routine that is sometimes welcome is never silenced.

- Gated by default: **everything** — check-in, news watch, monitor alerts,
  weather/system alerts, the startup briefing, and reminders you set yourself.
- Answer by voice (`yes` / `no` / `not now`, and the same in Turkish, German,
  French, Spanish, Portuguese, Arabic, Yoruba, Igbo, Hausa) or by clicking.
- One offer at a time; a newer one replaces an unanswered older one.
- An unanswered offer expires after 90 s and the banner goes away.
- Turn it off by voice — "just tell me", "stop asking me" — and back on with
  "ask before you speak". Per-source `ask` / `always` / `never` is stored in
  the config under `announce_policy`.
- A user pressing **run now** in the panel is not asked again — they just asked.

Proven: `tests/test_announce.py` (28 tests), including the whole loop
(routine fires → nothing said → no → nothing said → asks again → yes → said).
Unverified: the banner itself, which needs Qt.

`core/tasks/` — `agents.py` (agent profiles), `brain.py` (model access),
`engine.py` (`TaskEngine`), `research.py` (multi-source research with citations),
`store.py`, `tools.py`, `web.py`, `desktop.py`. Background tasks with progress,
cancel and delivery.

---

## 9. Cloud and phone

`core/cloud.py` — the remote relay: WhatsApp/Telegram-style messaging, scheduled
jobs, device pairing, task delivery to phone and desk. ~2,700 lines.

`dashboard/server.py` — the remote dashboard: FastAPI, `/api/device-login`,
`/api/revoke-devices`, `/api/command`, `/api/wake`, `/api/upload`, `/api/files`,
phone audio relay. Host firewall fixing per port, per OS
(`tests/test_dashboard_firewall.py`, 5 tests).

---

## 10. Providers and plugins

`providers/` — Gemini Live (`core/gemini.py`), OpenAI-compatible LLM, Whisper
STT, Piper / ElevenLabs / system TTS. `schema.py` holds the tool budget:
`CORE_TOOLS` in priority order, `budget()` ranks, compacts to `brief`, fills by
characters, caps by count. `engine_pipeline.py` runs a local model.

`plugins/` — the plugin loader and a template. Plugins get tools, speech and a
settings surface.

---

## 11. Safety

| Module | Role |
|---|---|
| `core/confirm.py` | Approval banner with a 90 s timeout; a consequential command does nothing until accepted. |
| `core/undo.py` | Reversible actions, depth 10. |
| `core/inputlock.py` | Face Lock: nothing is said to whoever sits at the computer. |
| `core/secretstore.py` | Credential storage. |
| `core/screenact.py` | Screen actions that read back from the system, with a self-keyboard check. |
| `core/screenview.py` | Foreground-window detection, one dispatcher per platform. |
| `core/outcome.py` | The vocabulary every tool answers in: `ask`, `failed`, `started`, `done`, `silent`. A plain "it failed" sentence is not one of them. |
| `core/code_checks.py` | AST-level guards. |
| `core/tls.py`, `core/platform_support.py`, `core/paths.py`, `core/user_dirs.py` | Platform plumbing. |

---

## 12. What is proven, and what is not

**Proven green on this machine:** 466 tests / 96 subtests, `compileall` clean,
`ruff --select F811,F821,E9` clean. That covers the trading maths, the tracker,
sizing, confluence, sessions, geometry, feeds, the tool registry and its budget,
mode state and toggles, barge-in on the synthetic session path, memory, weather
alert parsing, the dashboard firewall, and the Project Builder's file/run path.

**Written but unverified here — do not assume it works:**
- Every Qt behaviour: transparency, drag/resize, overlays, header layout,
  face colour, trading-mode visuals.
- Live microphone + echo cancellation + real barge-in, real STT/TTS.
- Windows behaviour of any kind.
- All trading modules against **live** data (the sandbox cannot reach
  TradingView, Deriv, stooq or the macro feeds — `SSLError` /
  `ConnectionResetError`).
- The live-model ladder against a real connection.
- Project Builder edits against a live model.
- Teaching mode with a real microphone.

**Known gaps / open items:**
- `t.me/thedaxbrand` returns no post text, so the signal format is unverified.
- 17 action modules have no direct test file.
- `providers/_tests.py` is a standalone async script needing `google.genai`; it
  is not part of `pytest`.
- `actions/browser_control.py` does not load without Playwright.
