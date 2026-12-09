"""One-shot, consent-gated approximate location via public-IP geolocation.

This is not GPS. The selected geolocation service receives the caller's public
IP address; the helper returns only a city/region/country label and keeps no
location cache or saved permission.
"""
from __future__ import annotations

import json
import urllib.request

_ENDPOINT = "https://ipapi.co/json/"


def approximate_city_from_ip(timeout: float = 6.0) -> str:
    request = urllib.request.Request(
        _ENDPOINT,
        headers={"User-Agent": "Adesuwa-weather/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=max(1.0, min(float(timeout), 10.0))) as response:
        if int(getattr(response, "status", 200)) != 200:
            raise RuntimeError(f"location provider returned HTTP {response.status}")
        raw = response.read(64 * 1024 + 1)
    if len(raw) > 64 * 1024:
        raise RuntimeError("location provider response was too large")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or data.get("error"):
        raise RuntimeError("location provider could not estimate a city")
    pieces = [data.get("city"), data.get("region"), data.get("country_name")]
    label = ", ".join(dict.fromkeys(
        " ".join(str(part).split()) for part in pieces if part and str(part).strip()
    ))
    if not data.get("country_code") or not label:
        raise RuntimeError("location provider returned no usable city")
    return label[:180]
