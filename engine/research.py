"""Official NSE daily index snapshots and sourced event windows."""

from csv import DictReader
from datetime import datetime, timedelta
from io import StringIO
from math import isfinite
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, build_opener
from .storage import ROOT, checked, write_private
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Archive redirects are disabled")


def index_close(day, name="Nifty 50", cache=ROOT / "data/market_cache", refresh=False):
    """Archived price index, NOT adjusted total-return or live quotes."""
    if day > datetime.now(IST).date():
        raise ValueError("Future date")
    filename = day.strftime("ind_close_all_%d%m%Y.csv")
    url = "https://archives.nseindia.com/content/indices/" + filename
    path = checked(Path(cache) / filename)
    fetch = refresh or not path.exists()
    if fetch:
        with build_opener(NoRedirect()).open(url, timeout=15) as response:
            if response.geturl() != url:
                raise ValueError("Unexpected redirect")
            payload = response.read(2_000_001)
            if len(payload) > 2_000_000:
                raise ValueError("Oversized index file")
            raw = payload.decode("utf-8-sig")
    else:
        raw = path.read_text(encoding="utf8")
    matches = [
        r
        for r in DictReader(StringIO(raw))
        if r["Index Name"].strip().casefold() == name.casefold()
        and r["Index Date"].strip() == day.strftime("%d-%m-%Y")
    ]
    if len(matches) != 1:
        raise ValueError("No unique match for requested index and session")
    value = float(matches[0]["Closing Index Value"])
    if not isfinite(value) or value <= 0:
        raise ValueError("Invalid closing price")
    if fetch:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_private(path, raw)
    return dict(
        index=name,
        date=day.isoformat(),
        close=value,
        source=url,
        retrieved=datetime.fromtimestamp(path.stat().st_mtime, IST).isoformat(),
    )


def _stamp(value):
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    if dt.utcoffset() is None:
        raise ValueError("Explicit time zone required")
    return dt.astimezone(IST)


def windows(events, as_of):
    """Classify public information by disclosure, upcoming by scheduled time."""
    at = _stamp(as_of)
    result = {key: [] for key in ("24h", "7d", "30d", "upcoming30d")}
    required = "event date disclosed source stocks impact short long severity confidence mechanism scope".split()
    for event in events:
        if any(not event.get(k) for k in required):
            raise ValueError("Incomplete event")
        url = urlparse(event["source"])
        if url.scheme != "https" or not url.hostname:
            raise ValueError("HTTPS source required")
        if event["impact"] not in ("positive", "negative", "neutral"):
            raise ValueError("Invalid impact")
        if event["scope"] not in ("market", "company", "sector"):
            raise ValueError("Missing scope")
        if event.get("institutional") and not event.get("period"):
            raise ValueError("Reporting period required")
        known = _stamp(event["disclosed"])
        if known > at:
            continue
        when = _stamp(event["date"])
        for days in (1, 7, 30):
            if known > at - timedelta(days=days):
                result["24h" if days == 1 else f"{days}d"].append(event)
        if at < when <= at + timedelta(days=30):
            result["upcoming30d"].append(event)
    return result
