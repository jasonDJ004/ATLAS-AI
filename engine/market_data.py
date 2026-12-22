"""Local NSE daily OHLCV store. Prices are unadjusted historical observations only."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
from datetime import date, datetime, timedelta
from hashlib import sha256
from io import StringIO
import json
import math
import os
from pathlib import Path
import re
import sqlite3

import httpx

from .data_provider import now
from .storage import ROOT, checked, private_dir

DB = ROOT / "data/market/nse.sqlite"
ARCHIVE = "tilak999/NSE-Data-bank"
API = f"https://api.github.com/repos/{ARCHIVE}"
OFFICIAL = "https://nsearchives.nseindia.com/products/content/"
MAX_BYTES = 8_000_000


def initialize(path=DB):
    path = checked(path)
    if not path.parent.exists():
        private_dir(path.parent)
    path.touch(mode=0o600, exist_ok=True)
    if os.name == "posix":
        path.chmod(0o600)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS sessions(
            day TEXT PRIMARY KEY, source TEXT NOT NULL, digest TEXT NOT NULL,
            imported TEXT NOT NULL, count INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS prices(
            symbol TEXT NOT NULL, day TEXT NOT NULL, open REAL NOT NULL,
            high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
            volume INTEGER NOT NULL, PRIMARY KEY(symbol,day)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS prices_day ON prices(day);
        """)


class SessionMismatch(ValueError):
    pass


def parse(raw, day):
    if len(raw) > MAX_BYTES or day > now().date():
        raise ValueError("Invalid size or future session")
    rows = {}
    reader = csv.DictReader(StringIO(raw.decode("utf-8-sig")), skipinitialspace=True)
    for item in reader:
        if None in item or None in item.values():
            raise ValueError("Malformed CSV row")
        if item["SERIES"].strip() != "EQ":
            continue
        observed = datetime.strptime(item["DATE1"].strip(), "%d-%b-%Y").date()
        symbol = item["SYMBOL"].strip()
        if observed != day:
            raise SessionMismatch("Wrong session")
        if not re.fullmatch("[A-Z0-9][A-Z0-9&. _-]{0,24}", symbol) or symbol in rows:
            raise ValueError("Invalid date, symbol or duplicate")
        o, h, l, c = (
            float(item[k + "_PRICE"]) for k in ("OPEN", "HIGH", "LOW", "CLOSE")
        )
        volume = int(item["TTL_TRD_QNTY"])
        if (
            not all(math.isfinite(x) and x > 0 for x in [o, h, l, c])
            or not l <= o <= h
            or volume < 0
        ):
            raise ValueError("Invalid OHLCV")
        # An exchange closing price may be calculated separately from the last trade.
        rows[symbol] = ("NSE:" + symbol, day.isoformat(), o, h, l, c, volume)
    if not rows:
        raise ValueError("No EQ observations")
    return list(rows.values())


def ingest(path, day, raw, source):
    values = parse(raw, day)
    digest = sha256(raw).hexdigest()
    with closing(sqlite3.connect(checked(path))) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT source,digest FROM sessions WHERE day=?", (day.isoformat(),)
        ).fetchone()
        if old:
            if old[1] == digest:
                if source.startswith(OFFICIAL) and not old[0].startswith(OFFICIAL):
                    db.execute(
                        "UPDATE sessions SET source=?, imported=? WHERE day=?",
                        (source, now().isoformat(), day.isoformat()),
                    )
                return 0
            if not source.startswith(OFFICIAL) or old[0].startswith(OFFICIAL):
                raise ValueError("Conflicting existing session")
            db.execute("DELETE FROM prices WHERE day=?", (day.isoformat(),))
        db.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?)", values)
        db.execute(
            "INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?)",
            (day.isoformat(), source, digest, now().isoformat(), len(values)),
        )
    return len(values)


def _reader(path):
    return sqlite3.connect(checked(path).as_uri() + "?mode=ro", uri=True)


def status(path=DB):
    if not Path(path).exists():
        return {"sessions": 0, "symbols": 0, "rows": 0}
    with closing(_reader(path)) as db:
        start, end, n, total = db.execute(
            "SELECT MIN(day),MAX(day),COUNT(*),SUM(count) FROM sessions"
        ).fetchone()
        symbols = db.execute("SELECT COUNT(DISTINCT symbol) FROM prices").fetchone()[0]
        return dict(first=start, last=end, sessions=n, rows=total or 0, symbols=symbols)


def history(path, symbol, limit=30000):
    if not 1 <= limit <= 30000:
        raise ValueError("Invalid limit")
    if not Path(path).exists():
        return []
    with closing(_reader(path)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            """SELECT p.day AS date,open,high,low,close,volume,source
            FROM prices p JOIN sessions s ON s.day=p.day
            WHERE symbol=? ORDER BY p.day DESC LIMIT ?""",
            (symbol, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]


def _download(client, url):
    try:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            data = bytearray()
            for block in response.iter_bytes():
                if len(data) + len(block) > MAX_BYTES:
                    return None, "oversized"
                data.extend(block)
            return bytes(data), None
    except httpx.HTTPStatusError as exc:
        return None, f"HTTP {exc.response.status_code}"
    except httpx.HTTPError as exc:
        return None, type(exc).__name__


def archive_files(client, start, end):
    commit = client.get(API + "/commits/HEAD").raise_for_status().json()["sha"]
    if not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("Invalid archive commit")
    tree = (
        client.get(API + f"/git/trees/{commit}?recursive=1").raise_for_status().json()
    )
    if tree.get("truncated"):
        raise ValueError("Incomplete archive listing")
    files = {}
    for entry in tree["tree"]:
        match = re.fullmatch(r"data/sec_bhavdata_full_(\d{8})\.csv", entry["path"])
        if match:
            day = datetime.strptime(match[1], "%d%m%Y").date()
            if start <= day <= end:
                files[day] = (
                    f"https://raw.githubusercontent.com/{ARCHIVE}/{commit}/"
                    + entry["path"]
                )
    return files


def sync(path, days, source):
    if not 1 <= days <= 3660:
        raise ValueError("Choose 1–3660 calendar days")
    initialize(path)
    end = now().date() - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    with closing(_reader(path)) as db:
        digests = {d for d, in db.execute("SELECT digest FROM sessions")}
        existing = {
            date.fromisoformat(d): url
            for d, url in db.execute("SELECT day,source FROM sessions")
        }
    repeated = []
    imported = 0
    issues = {}
    with httpx.Client(timeout=25, follow_redirects=False) as client:
        if source == "archive":
            files = archive_files(client, start, end)
        else:
            files = {
                end
                - timedelta(days=i): OFFICIAL
                + (end - timedelta(days=i)).strftime("sec_bhavdata_full_%d%m%Y.csv")
                for i in range(days)
            }
        todo = [
            (d, url)
            for d, url in sorted(files.items(), reverse=source == "nse")
            if d not in existing
            or (source == "nse" and not existing[d].startswith(OFFICIAL))
        ]
        workers = 4 if source == "archive" else 1
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for offset in range(0, len(todo), workers):
                batch = todo[offset : offset + workers]
                jobs = [pool.submit(_download, client, url) for d, url in batch]
                for (day, url), job in zip(batch, jobs):
                    raw, error = job.result()
                    if not error:
                        digest = sha256(raw).hexdigest()
                        if source == "archive" and digest in digests:
                            repeated.append(day.isoformat())
                            continue
                        try:
                            imported += ingest(path, day, raw, url)
                            digests.add(digest)
                        except (
                            ValueError,
                            TypeError,
                            KeyError,
                            csv.Error,
                            OverflowError,
                        ) as exc:
                            error = type(exc).__name__
                    if error:
                        issues[day.isoformat()] = error
                if any(
                    e in ("HTTP 403", "HTTP 401", "HTTP 429", "ProxyError")
                    for e in issues.values()
                ):
                    break
    with closing(_reader(path)) as db:
        coverage = db.execute(
            "SELECT COUNT(*) FROM sessions WHERE day BETWEEN ? AND ?",
            (start.isoformat(), end.isoformat()),
        ).fetchone()[0]
    return dict(
        sessions_in_window=coverage,
        imported=imported,
        source=source,
        listed=len(files),
        repeated=repeated,
        issues=issues,
        **status(path),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "sync", "status", "import"])
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--source", choices=["nse", "archive"], default="nse")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--date", type=date.fromisoformat)
    args = parser.parse_args()
    if args.action == "sync":
        try:
            result = sync(DB, args.days, args.source)
        except (httpx.HTTPError, ValueError) as exc:
            parser.exit(
                1,
                f"Sync failed ({type(exc).__name__}). Check source access and requested dates.\n",
            )
        print(json.dumps(result, indent=2))
        if (
            not result["listed"]
            or any(e != "HTTP 404" for e in result["issues"].values())
            or not result["sessions_in_window"]
        ):
            raise SystemExit(1)
        return
    if args.action != "status":
        initialize()
    if args.action == "import":
        if not args.file or not args.date:
            parser.error("Supply --date and --file")
        with checked(args.file).open("rb") as f:
            ingest(DB, args.date, f.read(MAX_BYTES + 1), "Local NSE CSV")
    print(json.dumps(status(), indent=2))


if __name__ == "__main__":
    main()
