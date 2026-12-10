"""No-key macro calendar and official-news scrapers for Forex context.

Sources are public calendars/RSS feeds from official statistics agencies and
central banks (BLS, BEA, Eurostat, Federal Reserve, ECB, BoE, RBA, BoC, RBNZ,
BOJ, and SNB). This module does not scrape aggregators, bypass CAPTCHAs, use a
login, or call an undocumented market-data API.

Parsing and network failures are isolated per source. Results always carry their
source URL, source timestamp where available, cache age, and coverage warnings.
"""
from __future__ import annotations

import html
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SOURCES = {
    "bls_ics": "https://www.bls.gov/schedule/news_release/bls.ics",
    "bea_schedule": "https://www.bea.gov/news/schedule",
    "bea_releases": "https://www.bea.gov/news/current-releases",
    "eurostat_ics": "https://ec.europa.eu/eurostat/o/calendars/eventsIcal?theme=&category=",
    "fed_calendar": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
    "ecb_calendar": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
    "bls_rss": "https://www.bls.gov/feed/bls_latest.rss",
    "fed_rss": "https://www.federalreserve.gov/feeds/press_monetary.xml",
    "ecb_rss": "https://www.ecb.europa.eu/rss/press.html",
    "boe_rss": "https://www.bankofengland.co.uk/rss/news",
    "rba_rss": "https://www.rba.gov.au/rss/rss-cb-media-releases.xml",
    "boc_rss": "https://www.bankofcanada.ca/content_type/press-releases/feed/",
    "rbnz_rss": "https://www.rbnz.govt.nz/feeds/news",
    "boj_rss": "https://www.boj.or.jp/en/rss/whatsnew.xml",
    "snb_rss": "https://www.snb.ch/public/rss/en/mopo",
    "snb_calendar_index": "https://www.snb.ch/en/services-events/digital-services/rss-calendar-feeds",
}
_ALLOWED_HOSTS = {
    "www.bls.gov", "www.bea.gov", "ec.europa.eu", "www.federalreserve.gov", "www.ecb.europa.eu",
    "www.bankofengland.co.uk", "www.rba.gov.au", "www.bankofcanada.ca", "www.rbnz.govt.nz",
    "www.boj.or.jp", "www.snb.ch", "snb.ch",
}
_CACHE_PATH = Path(__file__).resolve().parents[1] / "memory" / "trading" / "fundamentals_cache.json"
_CACHE_TTL = 15 * 60
_CACHE_MAX_STALE = 24 * 60 * 60
_MAX_SOURCE_BYTES = 4_000_000
_TIMEOUT = (4, 8)
_USER_AGENT = "JarvisPersonalAssistant/1.0 (read-only official calendar reader)"
_MONTHS = {name.lower(): i for i, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}


class MacroSourceError(RuntimeError):
    pass


def _host_allowed(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and (parts.hostname or "").lower() in _ALLOWED_HOSTS


def _download(url: str) -> str:
    """Fetch a fixed official source with bounded size, timeout and redirects."""
    import requests

    current = url
    for _ in range(4):
        if not _host_allowed(current):
            raise MacroSourceError("redirect left the official-source allowlist")
        try:
            host = (urlsplit(current).hostname or "").lower()
            user_agent = "RBNZ-Automated-Agent/JARVIS/JARVISPersonalAssistant" if host.endswith("rbnz.govt.nz") else _USER_AGENT
            response = requests.get(
                current,
                headers={"User-Agent": user_agent, "Accept": "text/calendar, application/rss+xml, application/xml, text/html;q=0.9"},
                timeout=_TIMEOUT,
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException as exc:
            raise MacroSourceError(f"network error ({type(exc).__name__})") from exc
        if response.is_redirect or response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise MacroSourceError("official source redirected without a destination")
            current = urljoin(current, location)
            continue
        try:
            if response.status_code >= 400:
                raise MacroSourceError(f"official source returned HTTP {response.status_code}")
            body = bytearray()
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                body.extend(chunk)
                if len(body) > _MAX_SOURCE_BYTES:
                    raise MacroSourceError("official source exceeded the size limit")
            charset = response.encoding or "utf-8"
            return bytes(body).decode(charset, errors="replace")
        finally:
            response.close()
    raise MacroSourceError("too many redirects")


def _load_cache() -> dict:
    try:
        data = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: dict) -> None:
    try:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_CACHE_PATH)
    except OSError:
        # Cache is an optimization; a read-only directory must not break analysis.
        pass


def _fetch_cached(name: str, cache: dict, force: bool = False) -> tuple[str, bool, float]:
    now = time.time()
    entry = cache.get(name) if isinstance(cache, dict) else None
    if not force and isinstance(entry, dict) and now - float(entry.get("fetched_at") or 0) < _CACHE_TTL:
        return str(entry.get("body") or ""), True, now - float(entry.get("fetched_at") or now)
    try:
        body = _download(SOURCES[name])
        cache[name] = {"body": body, "fetched_at": now}
        return body, False, 0.0
    except Exception as exc:
        if isinstance(entry, dict) and now - float(entry.get("fetched_at") or 0) <= _CACHE_MAX_STALE:
            return str(entry.get("body") or ""), True, now - float(entry.get("fetched_at") or now)
        raise MacroSourceError(f"{name}: {exc}") from exc


def _fetch_url_cached(url: str, key: str, cache: dict) -> tuple[str, bool, float]:
    now = time.time()
    entry = cache.get(key)
    if isinstance(entry, dict) and now - float(entry.get("fetched_at") or 0) < _CACHE_TTL:
        return str(entry.get("body") or ""), True, now - float(entry.get("fetched_at") or now)
    try:
        if not _host_allowed(url):
            raise MacroSourceError("article URL is outside the official-source allowlist")
        body = _download(url)
        cache[key] = {"body": body, "fetched_at": now}
        return body, False, 0.0
    except Exception as exc:
        if isinstance(entry, dict) and now - float(entry.get("fetched_at") or 0) <= _CACHE_MAX_STALE:
            return str(entry.get("body") or ""), True, now - float(entry.get("fetched_at") or now)
        raise MacroSourceError(f"BEA release page could not be read ({type(exc).__name__})") from exc


def _unfold_ics(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _ics_unescape(value: str) -> str:
    return (value.replace("\\n", " ").replace("\\N", " ")
            .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip())


def _timezone(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    aliases = {"US-Eastern": "America/New_York", "Eastern Standard Time": "America/New_York"}
    try:
        return ZoneInfo(aliases.get(name, name))
    except ZoneInfoNotFoundError:
        return None


def _priority(title: str) -> str:
    text = title.casefold()
    high = ("consumer price", "inflation", "employment situation", "payroll", "fomc", "monetary policy",
            "interest rate", "gdp", "gross domestic", "pce", "rate decision", "cpi", "hicp")
    medium = ("producer price", "retail sales", "job openings", "unemployment", "wage", "ecb", "federal reserve")
    if any(term in text for term in high):
        return "high (JARVIS heuristic)"
    if any(term in text for term in medium):
        return "medium (JARVIS heuristic)"
    return "low (JARVIS heuristic)"


def parse_ics(text: str, source_name: str, currency: str, source_url: str) -> list[dict]:
    events: list[dict] = []
    current: dict[str, str] | None = None
    for line in _unfold_ics(text):
        if line == "BEGIN:VEVENT":
            current = {}
            continue
        if line == "END:VEVENT" and current is not None:
            value = current.get("_DTSTART", "")
            if value:
                try:
                    if re.fullmatch(r"\d{8}", value):
                        dt = datetime.strptime(value, "%Y%m%d")
                        exact_time = False
                    else:
                        fmt = "%Y%m%dT%H%M%SZ" if value.endswith("Z") else "%Y%m%dT%H%M%S"
                        dt = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
                        exact_time = True
                        tzid = current.get("_TZID", "")
                        tz = timezone.utc if value.endswith("Z") else _timezone(tzid)
                        if tz is None:
                            exact_time = False
                        else:
                            dt = dt.replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
                    title = current.get("SUMMARY", "").strip()
                    if title:
                        events.append({
                            "id": current.get("UID") or f"{source_name}:{value}:{title[:80]}",
                            "title": title,
                            "currency": currency,
                            "starts_at_utc": dt.replace(tzinfo=timezone.utc).isoformat() if exact_time else dt.date().isoformat(),
                            "date_only": not exact_time,
                            "timezone": current.get("_TZID") or ("UTC" if value.endswith("Z") else "unknown"),
                            "priority": _priority(title),
                            "category": current.get("X-CATEGORY") or current.get("CATEGORIES") or "",
                            "theme": current.get("X-THEME") or "",
                            "source_name": source_name,
                            "source_url": source_url,
                            "actual": None,
                            "forecast": None,
                            "previous": None,
                        })
                except (ValueError, OverflowError):
                    pass
            current = None
            continue
        if current is None or ":" not in line:
            continue
        key, value = line.split(":", 1)
        prop = key.split(";", 1)[0].upper()
        if prop == "DTSTART":
            current["_DTSTART"] = value.strip()
            match = re.search(r"(?:^|;)TZID=([^;:]+)", key, re.I)
            if match:
                current["_TZID"] = match.group(1).strip('"')
        elif prop in ("SUMMARY", "UID", "URL", "DESCRIPTION", "CATEGORIES", "X-CATEGORY", "X-THEME"):
            current[prop] = _ics_unescape(value)
    return events


def _html_to_text(raw: str) -> str:
    """Small stdlib-only HTML text reducer; scripts/styles are discarded."""
    class TextOnly(HTMLParser):
        BLOCKS = {"br", "p", "div", "h1", "h2", "h3", "h4", "h5", "h6",
                  "li", "tr", "td", "th", "section", "article"}
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []
            self.hidden = 0
        def handle_starttag(self, tag, attrs):
            if tag in {"script", "style", "noscript"}:
                self.hidden += 1
            elif tag in self.BLOCKS and self.hidden == 0:
                self.parts.append("\n")
        def handle_endtag(self, tag):
            if tag in {"script", "style", "noscript"}:
                self.hidden = max(0, self.hidden - 1)
            elif tag in self.BLOCKS and self.hidden == 0:
                self.parts.append("\n")
        def handle_data(self, data):
            if self.hidden == 0:
                self.parts.append(data)
    parser = TextOnly()
    try:
        parser.feed(raw or "")
        parser.close()
    except Exception:
        pass
    return "\n".join(" ".join(line.split()) for line in "".join(parser.parts).splitlines() if line.strip())


def parse_snb_calendar_links(text: str, current_year: int | None = None) -> list[dict]:
    """Discover the official SNB calendar feeds instead of pinning yearly URLs."""
    class Links(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.items = []
            self.href = None
            self.text = []
        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.href = dict(attrs).get("href")
                self.text = []
        def handle_data(self, data):
            if self.href:
                self.text.append(data)
        def handle_endtag(self, tag):
            if tag == "a" and self.href:
                self.items.append((self.href, " ".join(self.text).strip()))
                self.href = None
                self.text = []
    parser = Links()
    parser.feed(text or "")
    current_year = current_year or datetime.now().year
    found = []
    for href, label in parser.items:
        match = re.search(r"20\d{2}", label)
        full_url = urljoin(SOURCES["snb_calendar_index"], href or "")
        if match and int(match.group()) >= current_year and ".ics" in urlsplit(full_url).path.lower() and _host_allowed(full_url):
            found.append((int(match.group()), full_url))
    found.sort()
    return [{"year": year, "url": url} for year, url in found[:2]]


def parse_snb_ics(text: str, source_url: str) -> list[dict]:
    """Keep macro-relevant events from the SNB's dynamic iCalendar feed."""
    terms = ("monetary policy", "inflation", "economic", "balance of payments", "international investment",
             "financial accounts", "quarterly bulletin", "statistics", "consumer prices")
    return [row for row in parse_ics(text, "Swiss National Bank", "CHF", source_url)
            if any(term in row["title"].casefold() for term in terms)]


def parse_eurostat_ics(text: str, source_url: str) -> list[dict]:
    """Keep only economy/finance releases relevant to currency macro analysis."""
    macro_terms = (
        "gdp", "gross domestic", "inflation", "hicp", "consumer price", "unemployment",
        "employment", "industrial production", "retail trade", "retail sales", "producer price",
        "labour cost", "labor cost", "wages", "balance of payments", "international trade",
        "government deficit", "government debt", "economic sentiment", "industrial producer",
    )
    rows = parse_ics(text, "Eurostat", "EUR", source_url)
    return [row for row in rows if any(term in row["title"].casefold() for term in macro_terms)]


def parse_bea_schedule(text: str, source_url: str) -> list[dict]:
    """Parse the BEA's public schedule table, preserving only stated time data."""
    class TableRows(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.rows: list[list[str]] = []
            self.row: list[str] | None = None
            self.cell: list[str] | None = None
        def handle_starttag(self, tag, attrs):
            if tag == "tr":
                self.row = []
            elif tag in ("td", "th") and self.row is not None:
                self.cell = []
            elif tag == "br" and self.cell is not None:
                self.cell.append(" ")
        def handle_data(self, data):
            if self.cell is not None:
                self.cell.append(data)
        def handle_endtag(self, tag):
            if tag in ("td", "th") and self.row is not None and self.cell is not None:
                self.row.append(" ".join(" ".join(self.cell).split()))
                self.cell = None
            elif tag == "tr" and self.row is not None:
                if self.row:
                    self.rows.append(self.row)
                self.row = None
                self.cell = None
    parser = TableRows()
    parser.feed(text or "")
    year = None
    events = []
    month_pattern = "January|February|March|April|May|June|July|August|September|October|November|December"
    for row in parser.rows:
        joined = " | ".join(row)
        year_match = re.search(r"\bYear\s+(20\d{2})\b", joined, re.I)
        if year_match:
            year = int(year_match.group(1))
            continue
        if year is None or len(row) < 3:
            continue
        date_match = re.search(rf"\b({month_pattern})\s+(\d{{1,2}})\b", row[0], re.I)
        if not date_match:
            continue
        month = _MONTHS[date_match.group(1).casefold()]
        day = int(date_match.group(2))
        try:
            event_date = date(year, month, day)
        except ValueError:
            continue
        time_match = re.search(r"\b(\d{1,2}:\d{2})\s*(AM|PM)\b", row[0], re.I)
        title = row[-1].strip()
        if not title or title.casefold() == "release":
            continue
        if time_match:
            try:
                parsed_time = datetime.strptime(time_match.group(1) + " " + time_match.group(2).upper(), "%I:%M %p").time()
                local_dt = datetime.combine(event_date, parsed_time, ZoneInfo("America/New_York"))
                starts = local_dt.astimezone(timezone.utc).isoformat()
                date_only = False
            except (ValueError, ZoneInfoNotFoundError):
                starts, date_only = event_date.isoformat(), True
        else:
            starts, date_only = event_date.isoformat(), True
        events.append({
            "id": f"bea-{event_date.isoformat()}-{re.sub(r'[^a-z0-9]+','-',title.casefold()).strip('-')[:48]}",
            "title": title, "currency": "USD", "starts_at_utc": starts,
            "date_only": date_only,
            "timezone": "America/New_York" if not date_only else "America/New_York (date only)",
            "priority": _priority(title), "source_name": "U.S. Bureau of Economic Analysis release schedule",
            "source_url": source_url, "actual": None, "forecast": None, "previous": None,
        })
    return events


def parse_bea_releases(text: str) -> list[dict]:
    """Extract recent major macro releases and official links from BEA's index."""
    class ReleaseRows(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.rows: list[list[dict]] = []
            self.row: list[dict] | None = None
            self.cell: dict | None = None
            self.anchor: dict | None = None
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "tr":
                self.row = []
            elif tag in ("td", "th") and self.row is not None:
                self.cell = {"text": [], "links": []}
            elif tag == "a" and self.cell is not None:
                self.anchor = {"href": attrs.get("href", ""), "text": []}
        def handle_data(self, data):
            if self.cell is not None:
                self.cell["text"].append(data)
            if self.anchor is not None:
                self.anchor["text"].append(data)
        def handle_endtag(self, tag):
            if tag == "a" and self.cell is not None and self.anchor is not None:
                self.cell["links"].append({"href": self.anchor["href"], "text": " ".join(self.anchor["text"]).strip()})
                self.anchor = None
            elif tag in ("td", "th") and self.row is not None and self.cell is not None:
                self.cell["text"] = " ".join(" ".join(self.cell["text"]).split())
                self.row.append(self.cell)
                self.cell = None
            elif tag == "tr" and self.row is not None:
                if self.row:
                    self.rows.append(self.row)
                self.row = None
                self.cell = None
                self.anchor = None
    parser = ReleaseRows()
    parser.feed(text or "")
    terms = ("gdp", "gross domestic product", "personal income and outlays", "international trade", "international transactions",
             "corporate profits", "pce", "balance of payments", "national income")
    found = []
    for row in parser.rows:
        for cell in row:
            for link in cell.get("links", []):
                title = link.get("text", "").strip()
                if not title or not any(term in title.casefold() for term in terms):
                    continue
                published_text = next((str(other.get("text") or "") for other in row if other is not cell), "")
                published = None
                for fmt in ("%B %d, %Y", "%B %d %Y"):
                    try:
                        published = datetime.strptime(published_text, fmt).date().isoformat()
                        break
                    except ValueError:
                        continue
                href = urljoin(SOURCES["bea_releases"], link.get("href") or "")
                if not _host_allowed(href):
                    continue
                found.append({"title": title[:240], "url": href,
                              "published": published, "source_name": "U.S. Bureau of Economic Analysis"})
    unique = {item["url"]: item for item in found}
    return list(unique.values())[:10]


def _bea_article_summary(text: str, title: str) -> str:
    """Keep a few initial data-bearing paragraphs from a recent BEA release."""
    lines = _html_to_text(text).splitlines()
    start = next((i for i, line in enumerate(lines) if title.casefold() in line.casefold()), 0)
    candidates = []
    for line in lines[start + 1:start + 80]:
        low = line.casefold()
        if len(line) < 45 or any(skip in low for skip in ("download acrobat", "skip to main", "home news", "contact us")):
            continue
        if re.search(r"\b(percent|billion|million|trillion|increased|decreased|rose|fell|index|gdp|price)\b", low):
            candidates.append(line)
        if len(candidates) >= 4:
            break
    return " ".join(candidates)[:1400]


def parse_fed_calendar(text: str, source_url: str) -> list[dict]:
    """Extract FOMC decision dates from the Fed's public meeting calendar.

    The official page lists meeting date ranges but not a time on the calendar
    itself. We record the final meeting date as a date-only event, never invent
    a release time.
    """
    raw = _html_to_text(text)
    events = []
    active_year = None
    month = None
    for raw_line in raw.splitlines():
        line = " ".join(raw_line.split()).strip()
        heading = re.search(r"\b(20\d{2})\s+FOMC Meetings\b", line, re.I)
        if heading:
            active_year, month = int(heading.group(1)), None
            continue
        if active_year is None:
            continue
        if re.fullmatch(r"20\d{2}", line):
            # Plain navigation labels are not meeting sections; keep state.
            continue
        m = re.fullmatch(r"([A-Za-z]+)", line)
        if m and m.group(1).lower() in _MONTHS:
            month = _MONTHS[m.group(1).lower()]
            continue
        days = re.fullmatch(r"(\d{1,2})\s*[-–]\s*(\d{1,2})\s*\*?", line)
        if not month or not days:
            continue
        try:
            meeting_date = date(active_year, month, int(days.group(2)))
        except ValueError:
            continue
        events.append({
            "id": f"fed-fomc-{meeting_date.isoformat()}",
            "title": "FOMC policy meeting (meeting end / decision date; time not stated on calendar)",
            "currency": "USD", "starts_at_utc": meeting_date.isoformat(), "date_only": True,
            "timezone": "America/New_York (date only)", "priority": "high (official meeting schedule)",
            "source_name": "Federal Reserve FOMC calendar", "source_url": source_url,
            "actual": None, "forecast": None, "previous": None,
        })
    return events


def parse_ecb_calendar(text: str, source_url: str) -> list[dict]:
    """Extract ECB meeting entries from its official public HTML calendar."""
    lines = [" ".join(item.split()) for item in _html_to_text(text).splitlines()]
    lines = [line for line in lines if line]
    events = []
    for idx, line in enumerate(lines):
        if not re.fullmatch(r"\d{2}/\d{2}/20\d{2}", line):
            continue
        title = next((candidate for candidate in lines[idx + 1:idx + 5]
                      if candidate and not re.fullmatch(r"\d{2}/\d{2}/20\d{2}", candidate)), "")
        if not title or not re.search(r"Governing Council|press conference", title, re.I):
            continue
        try:
            event_date = datetime.strptime(line, "%d/%m/%Y").date()
        except ValueError:
            continue
        events.append({
            "id": f"ecb-{event_date.isoformat()}-{re.sub(r'[^a-z0-9]+','-',title.casefold()).strip('-')[:48]}",
            "title": title,
            "currency": "EUR", "starts_at_utc": event_date.isoformat(), "date_only": True,
            "timezone": "Europe/Frankfurt (date only)", "priority": _priority(title),
            "source_name": "European Central Bank meeting calendar", "source_url": source_url,
            "actual": None, "forecast": None, "previous": None,
        })
    # Date/title pairs can be duplicated by page accessibility markup.
    unique = {}
    for event in events:
        unique[event["id"]] = event
    return list(unique.values())


def parse_rss(text: str, source_name: str, source_url: str, limit: int = 6) -> list[dict]:
    """Parse RSS/Atom without executing scripts or trusting page markup."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise MacroSourceError(f"{source_name} returned invalid RSS/XML") from exc
    rows = []
    candidates = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1].lower() == "item"]
    if not candidates:
        candidates = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1].lower() == "entry"]
    for item in candidates[:max(1, min(limit, 12))]:
        def child_text(*names: str) -> str:
            for child in list(item):
                if child.tag.rsplit("}", 1)[-1].lower() in {n.lower() for n in names}:
                    if child.tag.rsplit("}", 1)[-1].lower() == "link":
                        return str(child.attrib.get("href") or child.text or "").strip()
                    return "".join(child.itertext()).strip()
            return ""
        title = html.unescape(child_text("title"))
        link = child_text("link") or source_url
        desc = child_text("description", "summary", "content")
        desc = " ".join(_html_to_text(html.unescape(desc)).split())
        published = child_text("pubDate", "published", "updated")
        parsed = None
        if published:
            try:
                parsed = parsedate_to_datetime(published)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                parsed = parsed.astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError):
                parsed = published[:100]
        if title:
            rows.append({"title": title[:240], "summary": desc[:800], "published": parsed,
                         "url": link[:1000], "source_name": source_name, "source_url": source_url})
    return rows


def _news_relevant(item: dict) -> bool:
    text = (str(item.get("title") or "") + " " + str(item.get("summary") or "")).casefold()
    terms = (
        "monetary policy", "interest rate", "bank rate", "cash rate", "rate decision", "inflation",
        "consumer price", "producer price", "price index", "gdp", "gross domestic product",
        "employment", "payroll", "unemployment", "wage", "retail sales", "retail trade",
        "industrial production", "business outlook", "economic outlook", "economic activity",
        "trade balance", "balance of payments", "consumer confidence", "economic growth",
    )
    return any(term in text for term in terms)


def _event_date(event: dict) -> date | None:
    value = str(event.get("starts_at_utc") or "")
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _relevant_currencies(pair: str) -> set[str]:
    text = re.sub(r"[^A-Z]", "", str(pair or "").upper())
    if text.startswith("FRX"):
        text = text[3:]
    if len(text) >= 6:
        return {text[:3], text[3:6]}
    return set()


def _collect(cache: dict, currencies: set[str] | None = None) -> tuple[dict[str, tuple[str, bool, float]], list[str]]:
    fetched: dict[str, tuple[str, bool, float]] = {}
    warnings: list[str] = []
    if currencies is None:
        names = list(SOURCES)
    else:
        names = []
        if "USD" in currencies:
            names.extend(("bls_ics", "bea_schedule", "bea_releases", "fed_calendar", "bls_rss", "fed_rss"))
        if "EUR" in currencies:
            names.extend(("eurostat_ics", "ecb_calendar", "ecb_rss"))
        if "GBP" in currencies:
            names.append("boe_rss")
        if "AUD" in currencies:
            names.append("rba_rss")
        if "CAD" in currencies:
            names.append("boc_rss")
        if "NZD" in currencies:
            names.append("rbnz_rss")
        if "JPY" in currencies:
            names.append("boj_rss")
        if "CHF" in currencies:
            names.extend(("snb_rss", "snb_calendar_index"))
    with ThreadPoolExecutor(max_workers=min(7, len(names)), thread_name_prefix="jarvis-macro") as pool:
        future_map = {pool.submit(_fetch_cached, name, cache): name for name in names}
        for future in as_completed(future_map):
            name = future_map[future]
            try:
                fetched[name] = future.result()
            except Exception as exc:
                warnings.append(str(exc))
    _save_cache(cache)
    return fetched, warnings


def get_context(pair: str, days_ahead: int = 14, now: datetime | None = None) -> dict:
    """Collect official calendar rows and recent official releases for a pair.

    The output never fills consensus forecasts. Each source can fail separately;
    any cached fallback is marked with its age and an overall coverage warning.
    """
    currencies = _relevant_currencies(pair)
    if not currencies:
        return {"events": [], "news": [], "sources_ok": [],
                "warnings": ["The instrument is not recognized as a Forex currency pair; macro context was skipped."],
                "as_of_utc": datetime.now(timezone.utc).isoformat()}
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    supported = currencies & {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
    unsupported = currencies - supported
    calendar_supported = supported & {"USD", "EUR", "CHF"}
    calendar_missing = supported - calendar_supported
    warnings = []
    if unsupported:
        warnings.append("Official macro sources are not configured for: " + ", ".join(sorted(unsupported)) + ".")
    if calendar_missing:
        warnings.append("Dedicated upcoming-event calendars are not configured for: " + ", ".join(sorted(calendar_missing)) + "; official central-bank news feeds only are available. An empty calendar does not mean no events.")
    if not supported:
        return {"pair": pair, "currencies": sorted(currencies), "events": [], "news": [],
                "sources_ok": [], "warnings": warnings or ["No official macro source is configured for these currencies."],
                "as_of_utc": now.astimezone(timezone.utc).isoformat(),
                "forecast_note": "No consensus forecast is supplied."}
    cache = _load_cache()
    fetched, fetch_warnings = _collect(cache, supported)
    warnings.extend(fetch_warnings)
    all_events: list[dict] = []
    all_news: list[dict] = []
    sources_ok = []
    parse_jobs = (
        ("USD", "bls_ics", lambda body: parse_ics(body, "U.S. Bureau of Labor Statistics", "USD", SOURCES["bls_ics"])),
        ("USD", "bea_schedule", lambda body: parse_bea_schedule(body, SOURCES["bea_schedule"])),
        ("EUR", "eurostat_ics", lambda body: parse_eurostat_ics(body, SOURCES["eurostat_ics"])),
        ("USD", "fed_calendar", lambda body: parse_fed_calendar(body, SOURCES["fed_calendar"])),
        ("EUR", "ecb_calendar", lambda body: parse_ecb_calendar(body, SOURCES["ecb_calendar"])),
    )
    for currency, name, parser in parse_jobs:
        if currency not in currencies or name not in fetched:
            continue
        body, cached, age = fetched[name]
        try:
            rows = parser(body)
            sources_ok.append({"name": name, "url": SOURCES[name], "cached": cached, "age_seconds": int(age)})
            for row in rows:
                if row.get("currency") not in currencies:
                    continue
                event_day = _event_date(row)
                if not event_day or event_day < now.date() or event_day > now.date() + timedelta(days=max(1, min(45, days_ahead))):
                    continue
                row["cached"] = cached
                row["cache_age_seconds"] = int(age)
                all_events.append(row)
        except Exception as exc:
            warnings.append(f"{name}: could not parse source ({type(exc).__name__})")
    rss_jobs = (
        ("USD", "bls_rss", "BLS latest economic indicators"),
        ("USD", "fed_rss", "Federal Reserve monetary-policy releases"),
        ("EUR", "ecb_rss", "ECB press releases"),
        ("GBP", "boe_rss", "Bank of England news and publications"),
        ("AUD", "rba_rss", "Reserve Bank of Australia media releases"),
        ("CAD", "boc_rss", "Bank of Canada press releases"),
        ("NZD", "rbnz_rss", "Reserve Bank of New Zealand media releases"),
        ("JPY", "boj_rss", "Bank of Japan updates"),
        ("CHF", "snb_rss", "Swiss National Bank monetary-policy updates"),
    )
    for currency, name, label in rss_jobs:
        if currency not in currencies or name not in fetched:
            continue
        body, cached, age = fetched[name]
        try:
            rows = parse_rss(body, label, SOURCES[name], limit=5)
            sources_ok.append({"name": name, "url": SOURCES[name], "cached": cached, "age_seconds": int(age)})
            for row in rows:
                if not _news_relevant(row):
                    continue
                row["cached"] = cached
                row["cache_age_seconds"] = int(age)
                all_news.append(row)
        except Exception as exc:
            warnings.append(f"{name}: could not parse source ({type(exc).__name__})")
    # SNB publishes annually updated official iCalendar URLs. Discover them
    # from its feed index instead of pinning a year-specific UUID in the code.
    if "CHF" in currencies and "snb_calendar_index" in fetched:
        index_body, index_cached, index_age = fetched["snb_calendar_index"]
        try:
            links = parse_snb_calendar_links(index_body, current_year=now.year)
            sources_ok.append({"name": "snb_calendar_index", "url": SOURCES["snb_calendar_index"],
                               "cached": index_cached, "age_seconds": int(index_age)})
            if links:
                calendar_url = links[0]["url"]
                try:
                    ics_body, ics_cached, ics_age = _fetch_url_cached(calendar_url, "snb_calendar_" + str(links[0]["year"]), cache)
                    rows = parse_snb_ics(ics_body, calendar_url)
                    sources_ok.append({"name": "snb_calendar", "url": calendar_url,
                                       "cached": ics_cached, "age_seconds": int(ics_age)})
                    for row in rows:
                        event_day = _event_date(row)
                        if event_day and now.date() <= event_day <= now.date() + timedelta(days=max(1, min(45, days_ahead))):
                            row["cached"] = ics_cached
                            row["cache_age_seconds"] = int(ics_age)
                            all_events.append(row)
                except Exception as exc:
                    warnings.append(f"snb_calendar: could not read official calendar ({type(exc).__name__})")
            else:
                warnings.append("snb_calendar: no current-year or next-year official calendar link was found.")
        except Exception as exc:
            warnings.append(f"snb_calendar_index: could not parse source ({type(exc).__name__})")
        _save_cache(cache)
    # BEA's current-release index is a listing, not a feed. Fetch only a small
    # bounded number of linked official articles so the report includes source
    # facts without crawling the site broadly.
    if "USD" in currencies and "bea_releases" in fetched:
        body, cached, age = fetched["bea_releases"]
        try:
            releases = parse_bea_releases(body)
            sources_ok.append({"name": "bea_releases", "url": SOURCES["bea_releases"], "cached": cached, "age_seconds": int(age)})
            article_cache = cache.setdefault("bea_articles", {})
            selected = releases[:4]
            def fetch_release(release):
                key = release["url"]
                body, article_cached, article_age = _fetch_url_cached(key, key, article_cache)
                return release, _bea_article_summary(body, release["title"]), article_cached, article_age
            if selected:
                with ThreadPoolExecutor(max_workers=min(4, len(selected)), thread_name_prefix="jarvis-bea") as pool:
                    tasks = {pool.submit(fetch_release, release): release for release in selected}
                    for future in as_completed(tasks):
                        release = tasks[future]
                        try:
                            release, summary, article_cached, article_age = future.result()
                            if summary:
                                key = release["url"]
                                all_news.append({
                                    "title": release["title"], "summary": summary,
                                    "published": release.get("published"), "url": key,
                                    "source_name": release["source_name"], "source_url": key,
                                    "cached": article_cached, "cache_age_seconds": int(article_age),
                                })
                        except Exception as exc:
                            warnings.append(f"BEA article: could not read {release['title'][:80]} ({type(exc).__name__})")
            _save_cache(cache)
        except Exception as exc:
            warnings.append(f"bea_releases: could not parse source ({type(exc).__name__})")
    deduped = {}
    for event in all_events:
        deduped[event["id"]] = event
    all_events = sorted(deduped.values(), key=lambda item: (item["starts_at_utc"], item["title"]))
    all_news.sort(key=lambda item: str(item.get("published") or ""), reverse=True)
    if not sources_ok:
        warnings.append("No official macro sources returned parseable data; fundamentals are unavailable.")
    return {
        "pair": pair,
        "currencies": sorted(currencies),
        "events": all_events[:60],
        "news": all_news[:12],
        "sources_ok": sources_ok,
        "warnings": warnings[:12],
        "as_of_utc": now.astimezone(timezone.utc).isoformat(),
        "forecast_note": "Official calendars do not provide a universal market-consensus forecast; forecast/actual fields are intentionally left blank.",
    }


def format_context(context: dict, local_tz=None) -> str:
    """Human/model-readable official-source context; no directional claims."""
    try:
        local_tz = local_tz or datetime.now().astimezone().tzinfo or timezone.utc
    except Exception:
        local_tz = timezone.utc
    lines = [f"OFFICIAL FUNDAMENTAL SOURCES · {context.get('pair', '')} · gathered {context.get('as_of_utc', '')}"]
    if context.get("events"):
        lines.append("Upcoming relevant calendar events (priority is JARVIS's keyword heuristic, not the publisher's rating):")
        for event in context["events"]:
            val = str(event.get("starts_at_utc") or "")
            timing = val
            if not event.get("date_only") and "T" in val:
                try:
                    dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                    timing += " / local " + dt.astimezone(local_tz).strftime("%Y-%m-%d %H:%M %Z")
                except ValueError:
                    pass
            elif event.get("date_only"):
                timing += " (date only; publisher gives no exact time)"
            lines.append(f"- {timing} · {event.get('currency')} · {event.get('priority')} · {event.get('title')} · {event.get('source_name')} · {event.get('source_url')}")
    else:
        lines.append("No matching upcoming events were available in the collected official calendars.")
    lines.append(context.get("forecast_note", "No consensus forecast is supplied."))
    if context.get("news"):
        lines.append("Recent official headlines/indicator feed excerpts (source text, not JARVIS conclusions):")
        for item in context["news"]:
            pub = f" · {item['published']}" if item.get("published") else ""
            lines.append(f"- {item['source_name']}{pub}: {item['title']} — {item.get('summary') or '(no summary)'} · {item['url']}")
    else:
        lines.append("No official release-feed headlines were available.")
    if context.get("sources_ok"):
        lines.append("Source status: " + "; ".join(
            f"{source['name']} {'cached' if source['cached'] else 'fresh'} ({source['age_seconds']}s old) {source['url']}"
            for source in context["sources_ok"]
        ))
    if context.get("warnings"):
        lines.append("Coverage warnings: " + " | ".join(context["warnings"]))
    lines.append("Interpretation rule: report the source facts and relevant time; do not imply a release guarantees a currency move. These schedules contain no consensus forecast unless a source explicitly provides one.")
    return "\n".join(lines)
