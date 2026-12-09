from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import music_player


class FakePlayer:
    def __init__(self):
        self.calls = []
    def play_music(self, path, title):
        self.calls.append(("play", path, title))
    def play_music_stream(self, url, title):
        self.calls.append(("stream", url, title))
    def pause_music(self, paused):
        self.calls.append(("pause", paused))
    def stop_music(self):
        self.calls.append(("stop",))


class MusicPlayerTests(unittest.TestCase):
    def test_style_query_finds_local_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "Soft Jazz" / "late-night-jazz.mp3"
            target.parent.mkdir()
            target.write_bytes(b"fixture")
            with patch.object(music_player, "_music_root", return_value=root):
                self.assertEqual(music_player.find_track("soft jazz music"), target.resolve())

    def test_direct_local_path_is_supported_audio_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "track.wav"
            target.write_bytes(b"fixture")
            self.assertEqual(music_player.find_track(str(target)), target.resolve())
            image = Path(tmp) / "cover.jpg"
            image.write_bytes(b"fixture")
            self.assertIsNone(music_player.find_track(str(image)))

    def test_play_keeps_audio_in_background_via_player_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "Soft Jazz.mp3"
            target.write_bytes(b"fixture")
            player = FakePlayer()
            with patch.object(music_player, "_music_root", return_value=Path(tmp)):
                result = music_player.music_player({"action": "play", "query": "soft jazz"}, player=player)
            self.assertIn("background", result)
            self.assertEqual(player.calls[0][0], "play")
            self.assertEqual(player.calls[0][2], "Soft Jazz")

    def test_radio_directory_result_is_validated_and_played_as_stream(self):
        from unittest.mock import patch
        class Response:
            def raise_for_status(self):
                pass
            def json(self):
                return [{"name": "Smooth Jazz Radio", "tags": "soft,jazz",
                         "codec": "MP3", "url_resolved": "https://radio.example/stream.mp3"}]
        player = FakePlayer()
        from types import SimpleNamespace
        with patch.dict("sys.modules", {"requests": SimpleNamespace(get=lambda *_a, **_k: Response())}):
            result = music_player.music_player({"action": "play", "query": "soft jazz"}, player=player)
        self.assertIn("internet radio", result)
        self.assertEqual(player.calls[0], ("stream", "https://radio.example/stream.mp3", "Smooth Jazz Radio"))

    def test_private_or_non_http_stream_urls_are_rejected(self):
        self.assertIsNone(music_player._safe_stream_url("file:///etc/passwd"))
        self.assertIsNone(music_player._safe_stream_url("http://127.0.0.1/stream"))
        self.assertIsNone(music_player._safe_stream_url("http://speaker.local/stream"))
        self.assertEqual(music_player._safe_stream_url("https://radio.example/live"),
                         "https://radio.example/live")

    def test_user_supplied_public_radio_url_plays_directly(self):
        player = FakePlayer()
        result = music_player.music_player({"action": "play", "source_url": "https://radio.example/live"}, player=player)
        self.assertIn("direct internet radio", result)
        self.assertEqual(player.calls, [("stream", "https://radio.example/live", "Internet radio")])

    def test_pause_resume_and_stop(self):
        player = FakePlayer()
        music_player.music_player({"action": "pause"}, player=player)
        music_player.music_player({"action": "resume"}, player=player)
        music_player.music_player({"action": "stop"}, player=player)
        self.assertEqual(player.calls, [("pause", True), ("pause", False), ("stop",)])

    def test_missing_online_track_is_not_falsely_reported_as_playing(self):
        with patch.object(music_player, "_music_root", return_value=None):
            result = music_player.music_player({"action": "play", "query": "soft jazz"}, player=FakePlayer())
        self.assertIn("status=failed", result)
        self.assertIn("local track", result)


if __name__ == "__main__":
    unittest.main()
