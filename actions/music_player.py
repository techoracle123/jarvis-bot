"""Background playback for audio files in the user's own Music library.

Playback stays on its own Qt audio channel, never takes the HUD and never mutes
or pauses the microphone. Online search returns public internet-radio stations;
local on-demand tracks are selected from the user's own Music folder.
"""
from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from urllib.parse import urlparse

from core import outcome
from core.user_dirs import find as find_user_dir

_AUDIO = {".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a", ".opus"}
_STOP = {"play", "play me", "music", "song", "songs", "some", "a", "the", "please",
         "for", "me", "on", "in", "background", "put", "start", "open"}


def _music_root() -> Path | None:
    root = find_user_dir("music")
    if root and root.is_dir():
        return root
    fallback = Path.home() / "Music"
    return fallback if fallback.is_dir() else None


def _tokens(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9]+", str(text or "").casefold())
            if word not in _STOP]


def find_track(query: str) -> Path | None:
    """Find an exact local path or the best filename match in Music/."""
    raw = str(query or "").strip().strip('"').strip("'")
    if not raw:
        return None
    direct = Path(raw).expanduser()
    if direct.is_file() and direct.suffix.casefold() in _AUDIO:
        return direct.resolve()
    root = _music_root()
    wanted = _tokens(raw)
    if root is None or not wanted:
        return None
    candidates = []
    try:
        for index, path in enumerate(root.rglob("*")):
            if index >= 10000:
                break
            if not path.is_file() or path.suffix.casefold() not in _AUDIO:
                continue
            words = set(_tokens(path.stem + " " + path.parent.name))
            score = sum(token in words for token in wanted)
            if score:
                candidates.append((score, len(words & set(wanted)), path))
    except OSError:
        return None
    if not candidates:
        return None
    candidates.sort(key=lambda row: (-row[0], row[2].name.casefold(), str(row[2]).casefold()))
    return candidates[0][2].resolve()


def _safe_stream_url(value: str) -> str | None:
    """Allow ordinary public HTTP(S) media URLs, never local/private hosts."""
    try:
        parsed = urlparse(str(value or "").strip())
        host = (parsed.hostname or "").casefold().rstrip(".")
        if parsed.scheme.casefold() not in {"http", "https"} or not host or parsed.username or parsed.password:
            return None
        if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
            return None
        try:
            address = ipaddress.ip_address(host)
            if not address.is_global:
                return None
        except ValueError:
            pass  # A normal DNS hostname; Qt's media backend resolves the stream.
        return parsed.geturl()
    except (TypeError, ValueError):
        return None


def find_radio_station(query: str) -> tuple[str, str] | None:
    """Find a public internet-radio station matching a genre/name query.

    Radio Browser is used only as a station directory; the app streams the
    station directly and never records or downloads the audio.
    """
    search = " ".join(str(query or "").split())[:100]
    if not search:
        return None
    try:
        import requests
    except ImportError:
        return None
    endpoint = "https://de1.api.radio-browser.info/json/stations/search"
    headers = {"User-Agent": "Adesuwa-Desktop/1.0 (internet radio station lookup)"}
    for field in ("tag", "name"):
        try:
            response = requests.get(
                endpoint,
                params={field: search, "limit": 12, "hidebroken": "true",
                        "order": "clickcount", "reverse": "true"},
                headers=headers, timeout=(2.5, 4.0),
            )
            response.raise_for_status()
            rows = response.json()
        except Exception:
            continue
        if not isinstance(rows, list):
            continue
        terms = set(_tokens(search))
        candidates = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            codec = str(row.get("codec") or "").casefold()
            if codec and codec not in {"mp3", "aac", "ogg", "opus", "flac", "wav", "wma"}:
                continue
            stream_url = _safe_stream_url(row.get("url_resolved") or row.get("url"))
            if not stream_url:
                continue
            name = str(row.get("name") or "Internet radio").strip()
            tags = str(row.get("tags") or "")
            found = set(_tokens(name + " " + tags))
            score = len(terms & found)
            candidates.append((score, name, stream_url))
        if candidates:
            candidates.sort(key=lambda item: (-item[0], item[1].casefold()))
            return candidates[0][1][:100], candidates[0][2]
    return None


def music_player(parameters: dict, player=None, **_context) -> str:
    params = parameters or {}
    action = str(params.get("action") or "play").strip().casefold()
    if player is None:
        return outcome.failed("music_player", "background playback needs the desktop audio player")
    if action in {"stop", "close"}:
        player.stop_music()
        return outcome.done("music_player", action="stop", source="local background player")
    if action in {"pause", "resume"}:
        player.pause_music(action == "pause")
        return outcome.done("music_player", action=action, source="local background player")
    if action != "play":
        return outcome.ask("music_player", "choose play, pause, resume, or stop")
    direct_url = str(params.get("source_url") or "").strip()
    if direct_url:
        stream = _safe_stream_url(direct_url)
        if not stream:
            return outcome.failed("music_player", "the stream URL must be a public HTTP or HTTPS media URL")
        player.play_music_stream(stream, "Internet radio")
        return outcome.done("music_player", action="play", source="direct internet radio stream",
                            playback="background; microphone remains active; volume ducks while Adesuwa speaks")

    query = str(params.get("query") or params.get("source") or params.get("path") or "").strip()
    if not query:
        return outcome.ask("music_player", "which track or music style should I play?")
    track = find_track(query)
    if track is not None:
        player.play_music(str(track), track.stem)
        return outcome.done(
            "music_player", action="play", track=track.stem,
            playback="background; microphone remains active; music ducks while Adesuwa speaks",
            source="local Music library",
        )
    station = find_radio_station(query)
    if station is not None:
        title, stream = station
        player.play_music_stream(stream, title)
        return outcome.done(
            "music_player", action="play", station=title,
            playback="background internet radio; microphone remains active; volume ducks while Adesuwa speaks",
            source="Radio Browser station directory",
        )
    root = _music_root()
    location = str(root) if root else "your configured Music folder"
    return outcome.failed(
        "music_player",
        f"I could not find a local track in {location} or a matching internet-radio station. "
        "Check your connection, try a broader genre, or give me a direct public radio-stream URL.",
        query=query,
    )


TOOL = {
    "name": "music_player",
    "tier": "core",
    "brief": "Play, pause, resume, or stop local background music without muting the microphone.",
    "description": (
        "Control background audio: play local tracks, find internet-radio stations by genre/name through the "
        "public Radio Browser directory, or play a user-supplied public HTTP(S) radio-stream URL; pause, "
        "resume, or stop. Playback uses a separate audio channel, keeps the microphone open, and ducks music "
        "while Adesuwa speaks. This is radio/local-file playback, not on-demand music-service streaming, "
        "recording, or downloading."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "play | pause | resume | stop"},
            "query": {"type": "STRING", "description": "Track/style to search for in the local Music folder, e.g. soft jazz."},
            "source": {"type": "STRING", "description": "Optional exact local audio file path."},
            "source_url": {"type": "STRING", "description": "Optional direct public HTTP(S) internet-radio audio stream URL."},
        },
        "required": ["action"],
    },
    "handler": music_player,
}
