import asyncio
from unittest.mock import AsyncMock, Mock

from core.audio_output import prioritize_speech
from core.listen_notes import ListenNotes
from core.voice_commands import parse_voice_command
from providers.engine_pipeline import PipelineEngine
from trading.backtest import backtest


def test_barge_in_queue_replaces_backlog_and_keeps_onset_order():
    queue = asyncio.Queue(maxsize=2)
    queue.put_nowait({'data': b'old1'})
    queue.put_nowait({'data': b'old2'})
    assert prioritize_speech(queue, [b'first', b'second']) == (2, 2)
    assert [queue.get_nowait()['data'] for _ in range(2)] == [b'first', b'second']


def test_recap_is_opt_in_expires_and_can_be_cleared():
    now = [1]
    notes = ListenNotes(lambda: now[0])
    notes.add('not collected')
    assert not notes.recap()
    notes.start()
    for i in range(20):
        notes.add(f'{i} ' + 'x' * 450)
    assert notes.recap().startswith('8 ')
    assert len(notes.recap().splitlines()) == 12
    assert max(map(len, notes.recap().splitlines())) == 350
    now[0] += 300
    assert not notes.recap()
    notes.start()
    notes.add('example')
    notes.clear()
    assert not notes.recap()


def test_mode_commands_are_local_and_exact():
    for phrase, action in [('enter listen-only mode', 'listen_only_on'),
                           ('switch to teaching mode', 'teaching_mode_on'),
                           ('clear classroom recap', 'clear_listen_notes'),
                           ('switch to trading mode', 'trading_overview'),
                           ('show paper trading review', 'trading_paper')]:
        assert parse_voice_command(f'Adesuwa, {phrase}!').action == action
    assert parse_voice_command('Should I switch to trading mode?') is None


def test_pipeline_quiet_transcript_never_reaches_language_model():
    engine = PipelineEngine.__new__(PipelineEngine)
    engine._mic = [b'\0\0' * 100]
    engine._stt = Mock(transcribe=AsyncMock(return_value='classroom speech'))
    engine.consume_transcript = Mock(return_value=True)
    engine.send_client_content = AsyncMock()
    assert asyncio.run(engine.flush_microphone()) == ''
    engine.consume_transcript.assert_called_once_with('classroom speech')
    engine.send_client_content.assert_not_called()


def test_passive_benchmark_starts_after_warmup_and_includes_costs():
    prices = [50] * 20 + [100] * 8 + [120, 110]
    candles = [dict(open=p, high=p, low=p, close=p, epoch=i) for i, p in enumerate(prices)]
    benchmark = backtest(candles, 'sma_crossover', {'spread_bps': 10}, evaluation_start=20)['benchmark']
    assert abs(benchmark['buy_hold_net_pct'] - 9.8) < 1e-9
    assert benchmark['buy_hold_drawdown_pct'] > 8
    assert benchmark['cash_return_pct'] == 0


def test_pipeline_interrupt_enqueues_turn_boundary_before_next_reply():
    engine = PipelineEngine.__new__(PipelineEngine)
    engine._queue = asyncio.Queue()
    engine._gen = Mock()
    engine._gen.done.return_value = False
    engine._followup = True
    engine.interrupt()
    engine._gen.cancel.assert_called_once()
    assert not engine._followup
    assert engine._queue.get_nowait().server_content.turn_complete


def test_project_commands_require_desktop_confirmation(tmp_path, monkeypatch):
    from actions import dev_agent
    from core import confirm

    start = Mock()
    gate = Mock(return_value='awaiting user approval')
    monkeypatch.setattr(dev_agent, '_start_improve', start)
    monkeypatch.setattr(confirm, 'request', gate)
    result = dev_agent.dev_agent(dict(mode='preview', folder=str(tmp_path), description='change a label'))
    assert result == 'awaiting user approval'
    start.assert_not_called()
    gate.call_args.args[3]()
    assert start.call_args.kwargs['preview'] is True
