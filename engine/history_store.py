"""Opt-in personal archive import and local, per-user replay files."""

import argparse
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import pandas as pd

from .history_lab import prepare, study
from .market_router import normalize_symbol
from .storage import ROOT, checked, local_csv, private_dir, write_private

STORE = ROOT / "data/history"
REPO = "aswinv90/indian-market-historical-data"
REVISION = "4edb5f4e72a9ef3817e5cf17824736c073d1be20"
# Benchmark proxies only. These labels do not assert historical index membership.
GROUPS = {
    "NIFTY_IT": "INFY TCS WIPRO HCLTECH TECHM PERSISTENT MPHASIS COFORGE OFSS LTIM",
    "NIFTY_BANK": "HDFCBANK SBIN ICICIBANK AXISBANK KOTAKBANK INDUSINDBK FEDERALBNK BANKBARODA PNB IDFCFIRSTB AUBANK CANBK",
    "NIFTY_PHARMA": "SUNPHARMA DRREDDY CIPLA LUPIN AUROPHARMA BIOCON DIVISLAB TORNTPHARM ZYDUSLIFE ALKEM GLENMARK",
}


def _path(root, symbol):
    ex, bare = normalize_symbol(symbol)
    return checked(Path(root) / f"{ex}_{bare}.json")


def save(root, symbol, frame, sector, market, source):
    p, _ = prepare(frame)
    if any(
        not isinstance(s, str) or not s.strip() or len(s) > 500
        for s in [sector, market, source]
    ):
        raise ValueError("Supply sector, benchmark and source")
    if sector == market or p.count().min() < 2:
        raise ValueError("Supply distinct benchmarks and each series")
    record = dict(
        symbol=":".join(normalize_symbol(symbol)),
        sector=sector,
        market=market,
        source=source,
        prices=p.to_csv(index_label="date", date_format="%Y-%m-%d"),
    )
    target = _path(root, symbol)
    private_dir(target.parent)
    write_private(target, json.dumps(record, allow_nan=False))


def _load(root, symbol):
    path = _path(root, symbol)
    if path.stat().st_size > 4_000_000:
        raise ValueError("Invalid replay file")
    record = json.loads(path.read_text(encoding="utf8"))
    if record["symbol"] != ":".join(normalize_symbol(symbol)):
        raise ValueError("Mismatched symbol")
    p = pd.read_csv(StringIO(record["prices"]), index_col="date")
    return record, p


def portfolio_prices(symbols, root=STORE, as_of=None):
    """Return aligned, adjusted closes for WHAT-IF. Never bridge an interior hole."""
    series = {}
    for symbol in symbols:
        _, p = _load(root, symbol)
        p, _ = prepare(p, as_of)
        series[symbol] = p["stock"]
    if not series or any(s.count() < 2 for s in series.values()):
        raise ValueError("Missing adjusted stock series")
    start = max(s.first_valid_index() for s in series.values())
    end = min(s.last_valid_index() for s in series.values())
    prices = pd.DataFrame(series).loc[start:end]
    if len(prices) < 2 or prices.isna().any().any():
        raise ValueError("Reconcile missing stock observations before simulation")
    return prices


def study_saved(root, symbol, horizon=5, as_of=None):
    record, p = _load(root, symbol)
    return {
        **{k: record[k] for k in ("symbol", "sector", "market", "source")},
        **study(p, horizon, as_of),
    }


def archive(root, symbol, revision=REVISION, market="SENSEX"):
    """Fetch only explicitly requested public tickers. Never use holdings here."""
    import httpx

    ex, bare = normalize_symbol(symbol)
    sector = next((k for k, v in GROUPS.items() if bare in v.split()), None)
    if ex != "NSE" or not sector or market not in ("NIFTY_50", "SENSEX"):
        raise ValueError(
            "No archive mapping. Import an adjusted CSV with sector and market instead."
        )
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Use a full archive commit ID")
    base = f"https://raw.githubusercontent.com/{REPO}/{revision}/"

    def fetch(path):
        with httpx.stream("GET", base + path, timeout=25) as response:
            response.raise_for_status()
            raw = bytearray()
            for block in response.iter_bytes():
                raw.extend(block)
                if len(raw) > 4_000_000:
                    raise ValueError("Archive file too large")
            return bytes(raw)

    license_text = fetch("LICENSE").decode()
    if "NON-COMMERCIAL RESEARCH AND PERSONAL USE LICENSE" not in license_text:
        raise ValueError("Archive terms changed. Check license before import.")
    private_dir(root)
    write_private(Path(root) / f"LICENSE-{revision}.txt", license_text)

    def adjusted(path):
        prices = pd.read_parquet(
            BytesIO(fetch("data/" + path + ".parquet")),
            engine="pyarrow",
            columns=["Adj Close"],
        )["Adj Close"]
        if not isinstance(prices.index, pd.DatetimeIndex) or not prices.index.is_unique:
            raise ValueError("Check archive dates")
        return prices

    frame = pd.DataFrame(
        dict(
            stock=adjusted(f"NSE/{bare}_NS"),
            sector=adjusted(f"INDICES/{sector}"),
            market=adjusted(f"INDICES/{market}"),
        )
    ).sort_index()
    # The archive sometimes includes a trailing placeholder with no closes.
    if frame.dropna(how="all").empty:
        raise ValueError("Empty archive")
    frame = frame.loc[: frame.dropna(how="all").index[-1]]
    save(
        root,
        symbol,
        frame,
        sector,
        market,
        f"Aswin V · personal noncommercial research only · https://github.com/{REPO}/tree/{revision}",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbol")
    parser.add_argument("--as-of")
    parser.add_argument("--horizon", type=int, choices=[1, 5, 20], default=5)
    imports = parser.add_mutually_exclusive_group()
    imports.add_argument(
        "--personal-archive",
        action="store_true",
        help="Opt in to Aswin V's noncommercial archive license. Downloads a public symbol and two benchmarks.",
    )
    imports.add_argument("--adjusted-csv")
    parser.add_argument("--revision", default=REVISION)
    parser.add_argument("--sector")
    parser.add_argument("--market")
    parser.add_argument("--source")
    args = parser.parse_args()
    if args.personal_archive:
        archive(STORE, args.symbol, args.revision, args.market or "SENSEX")
    elif args.adjusted_csv:
        save(
            STORE,
            args.symbol,
            pd.read_csv(local_csv(args.adjusted_csv), index_col="date"),
            args.sector,
            args.market,
            args.source,
        )
    print(
        json.dumps(
            study_saved(STORE, args.symbol, args.horizon, args.as_of),
            allow_nan=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
