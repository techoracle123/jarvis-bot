# Adesuwa — desktop assistant

Adesuwa is a Python/Qt desktop assistant with a HUD-style animated centrepiece, a
transparent floating hologram, hands-free voice modes, a read-only trading
research workspace, and a bounded project builder. Heavy work runs on worker
threads; Qt widgets are touched only on the Qt thread through signals.

> Status: implemented and unit-tested. Live microphone, speaker output, and
> on-screen Qt rendering could not be runtime-verified in the build sandbox
> (no audio devices, and `QtGui`/`QtWidgets` system libraries were missing).
> See **Verification status** below. No claim is made that Windows or live-audio
> behaviour works without testing on real hardware.

## Architecture

```
jarvis_bot/
  main.py                 entry point; builds runtime, starts QThreads
  runtime.py              shared state container
  config.py               settings + JSON persistence (news opt-in)
  core/                   Qt-free logic (importable and testable headless)
    audio_input.py        mic sources, VAD wiring, echo guard, interruption path
    audio_output.py       output queue + speech-priority interruption
    vad.py                energy VAD with hysteresis and hold
    voice_commands.py     phrase parser for voice commands
    session.py            mode state machine (normal/listen-only/teaching/trading/project)
    listen_notes.py       RAM-only transcript recap + clear
    memory.py             categorized, inspectable, deletable memory (secrets refused)
    routines.py           multi-step routines, reminders, focus timer
    tasks.py              task controls + activity history
    safety.py             action risk classification and approval policy
    teaching.py           classroom Q&A / acronym knowledge base
    trading.py            read-only backtests, costs, risk, benchmarks, paper journal
    project_builder.py    workspace inspect/plan/preview/approve/execute/verify/rollback
    news.py               opt-in news
    speech.py             speech queue, interruption, provider-transmission state
    diagnostics.py        environment/config report
  gui/                    Qt layer
    signals.py            worker -> UI signals
    workers.py            Audio/Speech/Command/Routine/Trading/Builder workers (QtCore only)
    centrepiece.py        face / arc reactor / deck core animated renderers
    floating_face.py      transparent floating hologram (drag/resize/persist)
    panels.py             notes, memories, tasks, trading, project, diagnostics panels
    window.py             main HUD and command dispatch
tests/                    pytest suite
```

Thread contract: workers (`gui/workers.py`) never touch widgets. They emit
signals from `gui/signals.py`; `MainWindow` connects those signals to slots that
run on the Qt main thread. Speech playback and microphone capture are owned by
their workers; the GUI asks them to act via signals.

## Install and run

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[audio,dev]"   # or: pip install -e .
.venv/bin/adesuwa                         # or: python -m jarvis_bot.main
```

Optional capture backends: `sounddevice` (preferred) or `PyAudio`. If neither is
installed, the app starts without a microphone worker and says so in diagnostics.

Speech recognition is provider-pluggable. Install `vosk` and set
`stt_model_path` in the settings file (or rely on the bundled model name) to get
offline recognition; otherwise voice commands are unavailable and `--diagnostics`
says so. `--demo-stt` feeds a scripted utterance through the real audio/STT
pipeline so the wiring can be exercised without a recognizer.

Headless checks (no display required):

```bash
.venv/bin/python -m jarvis_bot.main --version
.venv/bin/python -m jarvis_bot.main --diagnostics
.venv/bin/python -m pytest
```

## Voice commands

Wake word: `Adesuwa` (optional `hey`/`ok`/`hi`).

| Command | Effect |
| --- | --- |
| `listen only` / `stop talking` | Enter listen-only: silent, tools blocked, keeps transcribing |
| `stop listening` / `talk to me` | Leave listen-only |
| `what did you hear` / `recap` | Temporary bounded recap of what was heard (RAM only) |
| `clear notes` / `forget that` | Clear the recap; nothing is persisted |
| `teaching mode` / `start teaching` | Answer spoken questions aloud |
| `stop teaching` / `back to listening` | Return to quiet listening |
| `switch to trading mode` | Open the read-only trading workspace |
| `run a backtest`, `show paper trades`, `open a paper trade` | Trading research actions |
| `project builder` | Open the bounded project workflow |
| `start <name> routine`, `stop routine` | Multi-step routines |
| `remind me to ...` | Reminder (e.g. `remind me to call in 10 minutes`) |
| `start focus` / `stop focus` | Focus timer |
| `show memories`, `delete a memory` | Memory inspection/deletion (deletion confirms in the UI) |
| `tasks` / `activity` | Task controls and activity history |
| `news` | News on explicit request |
| `enable news` / `turn off the news` | Opt in/out |
| `show diagnostics` | Environment and configuration report |
| `help` | List commands |

Buttons in the HUD are fallbacks; the voice commands above do not require them.

## Mode behaviour

- **Listen-only**: Adesuwa stays silent and blocks tools, but keeps transcribing.
  The provider badge reads `BLOCKED`. A recap is bounded and temporary; `clear
  notes` erases it. Nothing is written to disk.
- **Teaching**: spoken questions are answered naturally and audibly from a small
  explicit knowledge base (e.g. `OSR`). After the answer, the assistant returns to
  quiet listening.
- **Trading**: read-only. No order placement exists in the code path; attempting
  it raises. Backtests charge commission, slippage and spread on both sides,
  report drawdown/Sharpe/Sortino/win rate/profit factor, compare against a
  buy-and-hold benchmark, and show a non-guarantee disclaimer.
- **Project builder**: select a workspace, inspect, plan, preview edits/diffs,
  approve consequential commands, execute with progress/cancel, run tests,
  verify, and roll back from backups.

## Opening behaviour

New installs have `news_enabled: false`. Startup briefings never volunteer news.
News is delivered when requested (`news`) or after `enable news`.

## Verification status

Verified in the build sandbox (Linux, Python 3.11, no audio devices):

- `169` pytest tests pass (`python -m pytest`): VAD, interruption queue
  prioritization, synthetic-mic interruption flow, listen notes, voice command
  parsing, session transitions, memory, routines, focus, reminders, tasks,
  safety classification, teaching, trading metrics/costs/benchmarks/paper
  journal, project builder, news opt-in, speech queue, diagnostics.
- A QtCore-level test starts a real `QThread`, runs the `AudioWorker` capture
  loop with a synthetic mic and a scripted STT engine, and asserts the
  interruption signal is delivered, queued TTS is dropped, and final
  transcripts are emitted.
- `--version` and `--diagnostics` run headless.

Not verified here (and not claimed):

- Live microphone capture and speaker playback: no `/dev/snd`, no capture
  backend. The interruption path is verified with `SyntheticMicSource`, not real
  room audio/echo.
- The floating hologram, main HUD, and panels were not runtime-tested: this
  sandbox lacks `libxkbcommon.so.0`/`libGL.so.1`, so `QtGui`/`QtWidgets` cannot
  load. The code is syntax-checked and the worker/signal layer it depends on is
  tested, but on-screen transparency/drag/resize need a real desktop to confirm.
- Windows behaviour was not tested.

## Safety notes

- `core/safety.py` is a conservative pattern matcher and approval gate, not a
  sandbox. Destructive commands require explicit approval.
- Memory refuses anything that looks like a credential unless explicitly allowed.
- The echo guard is a timing heuristic, not acoustic echo cancellation.
- Backtest results are educational and are never presented as guaranteed or
  professionally validated.
