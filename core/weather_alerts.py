"""Official, read-only CAP severe-weather warnings with explicit coverage status."""
from __future__ import annotations

import html
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

NIMET_CAP_RSS = "https://cap-sources.s3.amazonaws.com/ng-nimet-en/rss.xml"
NIMET_SOURCE = "NiMet Nigeria CAP feed (listed by WMO Register of Alerting Authorities)"
_ALLOWED_CAP_HOSTS = {"cap-sources.s3.amazonaws.com"}
_CACHE_LOCK = threading.Lock()
_CACHE: tuple[float, bytes] | None = None
_MAX_FEED_BYTES = 1_000_000
_MAX_ALERTS = 20


def _tag(element, wanted: str):
    for child in list(element):
        if child.tag.rsplit("}", 1)[-1].casefold() == wanted.casefold():
            return child
    return None


def _text(element, wanted: str) -> str:
    child = _tag(element, wanted)
    return " ".join("".join(child.itertext()).split()) if child is not None else ""


def _parse_time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _now() -> datetime:
    """The clock the expiry checks read.

    Isolated because an alert is dropped once its `expires` passes: a test that
    hard-codes a December date is a test that fails every January. Patching this
    makes the expiry rule testable without pretending the calendar stands still
    in production.
    """
    return datetime.now(timezone.utc)


def _fetch_feed() -> bytes:
    global _CACHE
    now = time.monotonic()
    with _CACHE_LOCK:
        if _CACHE and now - _CACHE[0] < 300:
            return _CACHE[1]
    request = urllib.request.Request(
        NIMET_CAP_RSS,
        headers={"User-Agent": "Adesuwa-weather-alerts/1.0", "Accept": "application/rss+xml, application/xml, text/xml"},
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        status = int(getattr(response, "status", 200))
        if status != 200:
            raise RuntimeError(f"NiMet alert feed returned HTTP {status}")
        body = response.read(_MAX_FEED_BYTES + 1)
    if len(body) > _MAX_FEED_BYTES:
        raise RuntimeError("NiMet alert feed was too large")
    with _CACHE_LOCK:
        _CACHE = (time.monotonic(), body)
    return body


class _AllowlistedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if parts.scheme != "https" or parts.hostname not in _ALLOWED_CAP_HOSTS:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _linked_cap(link: str) -> list[dict]:
    parts = urllib.parse.urlsplit(str(link or ""))
    if (parts.scheme != "https" or parts.hostname not in _ALLOWED_CAP_HOSTS
            or parts.username or parts.password):
        return []
    request = urllib.request.Request(link, headers={"User-Agent": "Adesuwa-weather-alerts/1.0"})
    opener = urllib.request.build_opener(_AllowlistedRedirectHandler())
    try:
        with opener.open(request, timeout=3) as response:
            final = urllib.parse.urlsplit(response.geturl())
            if final.scheme != "https" or final.hostname not in _ALLOWED_CAP_HOSTS:
                return []
            body = response.read(256 * 1024 + 1)
        if len(body) > 256 * 1024:
            return []
        return _cap_alerts(ET.fromstring(body))
    except Exception:
        return []


def _cap_alerts(root: ET.Element) -> list[dict]:
    """Read embedded CAP 1.2 Alert elements, when a feed includes them."""
    candidates = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1].casefold() == "alert"]
    result = []
    now = _now()
    for alert in candidates[:_MAX_ALERTS]:
        status = _text(alert, "status").casefold()
        msg_type = _text(alert, "msgType").casefold()
        scope = _text(alert, "scope").casefold()
        if status != "actual" or msg_type in {"cancel", "ack", "error"} or scope != "public":
            continue
        infos = [node for node in list(alert) if node.tag.rsplit("}", 1)[-1].casefold() == "info"]
        if not infos:
            continue
        info = infos[0]
        expires = _parse_time(_text(info, "expires"))
        effective = _parse_time(_text(info, "effective")) or _parse_time(_text(alert, "sent"))
        if expires and expires <= now:
            continue
        if effective and effective > now:
            continue
        areas = []
        for area in list(info):
            if area.tag.rsplit("}", 1)[-1].casefold() == "area":
                areas.extend(_text(area, "areaDesc").split(";"))
        result.append({
            "headline": _text(info, "headline") or _text(info, "event") or "Weather alert",
            "description": _text(info, "description"),
            "instruction": _text(info, "instruction"),
            "severity": _text(info, "severity") or "Unknown",
            "urgency": _text(info, "urgency") or "Unknown",
            "expires": expires.isoformat() if expires else "",
            "areas": [" ".join(x.split()) for x in areas if x.strip()],
            "web": _text(info, "web"),
            "identifier": _text(alert, "identifier"),
        })
    return result


def _rss_items(root: ET.Element) -> list[dict]:
    items = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1].casefold() not in {"item", "entry"}:
            continue
        title = _text(node, "title")
        description = _text(node, "description") or _text(node, "summary") or _text(node, "content")
        link = _text(node, "link")
        if not link:
            child = _tag(node, "link")
            link = child.attrib.get("href", "") if child is not None else ""
        items.append({"headline": html.unescape(title), "description": html.unescape(description),
                      "link": link, "areas": []})
    return items[:_MAX_ALERTS]


def _matches(alert: dict, city: str, region: str) -> bool:
    text = " ".join([alert.get("headline", ""), alert.get("description", ""),
                      " ".join(alert.get("areas", []))]).casefold()
    city = " ".join(str(city or "").casefold().split())
    region = " ".join(str(region or "").casefold().split())
    if "nigeria" in text and ("all nigeria" in text or "nationwide" in text):
        return True
    import re
    return bool((city and re.search(r"(?<![a-z0-9])" + re.escape(city) + r"(?![a-z0-9])", text))
                or (region and re.search(r"(?<![a-z0-9])" + re.escape(region) + r"(?![a-z0-9])", text)))


def get_weather_alerts(country_code: str, city: str = "", region: str = "") -> dict:
    """Return active/matching warnings or a clear `unknown/unsupported` state.

    NiMet is the configured official public warning source for Nigeria. A feed
    item with only RSS summary text is labelled unverified rather than silently
    upgraded to a CAP-valid active alert.
    """
    if str(country_code or "").upper() != "NG":
        return {"status": "unsupported", "source": "", "alerts": [],
                "message": "No official alert feed is configured for this country's location."}
    try:
        root = ET.fromstring(_fetch_feed())
        cap = _cap_alerts(root)
        rss = _rss_items(root)
        if not cap and rss:
            # Some CAP syndicators put a stable link to each alert XML in RSS
            # instead of embedding the CAP document in the feed itself.
            for item in rss[:5]:
                linked = _linked_cap(item.get("link", ""))
                for alert in linked:
                    alert.setdefault("link", item.get("link", ""))
                cap.extend(linked)
        if cap:
            selected = [item for item in cap if _matches(item, city, region)]
            return {"status": "active" if selected else "no_matching_alerts",
                    "source": NIMET_SOURCE, "alerts": selected,
                    "message": ("Active NiMet alerts matched this area." if selected else
                                "The successful NiMet feed contained active CAP alerts, but none matched the city or state text. This is not proof of no local hazard.")}
        if rss:
            return {"status": "unverified_items", "source": NIMET_SOURCE, "alerts": [],
                    "message": "NiMet feed items were returned, but no machine-readable active CAP alert could be verified. Check the linked NiMet advisory directly."}
        return {"status": "none_listed", "source": NIMET_SOURCE, "alerts": [],
                "message": "The NiMet CAP feed was reachable and lists no active alert items. This is not a guarantee that no local hazard exists."}
    except Exception as exc:
        return {"status": "unknown", "source": NIMET_SOURCE, "alerts": [],
                "message": f"NiMet alert status could not be verified ({type(exc).__name__}); check official local advisories."}
