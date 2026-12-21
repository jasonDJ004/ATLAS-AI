from collections import defaultdict, deque
from math import isfinite
import pandas as pd
import re
from .storage import local_csv
from .data_provider import ROOT


def number(v):
    x = float(str(v).replace(",", ""))
    if not isfinite(x) or x < 0:
        raise ValueError("Invalid amount")
    return x


def shares(v):
    n = number(v)
    if not n or not n.is_integer():
        raise ValueError("Whole shares required")
    return int(n)


def holdings(source=ROOT / "data/portfolio.csv", exchange=None):
    df = (
        pd.read_csv(local_csv(source), dtype=str, keep_default_na=False)
        if not isinstance(source, list)
        else pd.DataFrame(source)
    )
    if df.empty:
        return {}
    df = df.fillna("")
    df.columns = df.columns.str.strip().str.lower()
    out = {}
    for r in df.to_dict("records"):

        def get(*keys):
            return next((r[k] for k in keys if k in r and str(r[k]).strip()), "")

        s = str(get("symbol", "instrument", "tradingsymbol")).strip().upper()
        if not s:
            raise ValueError("Missing symbol")
        ex = get("exchange") or exchange
        if ex and ":" not in s:
            s = ex.upper() + ":" + s
        if not re.fullmatch(r"(?:(?:NSE|BSE):)?[A-Z0-9][A-Z0-9.&_-]{0,49}", s):
            raise ValueError("Invalid exchange or symbol")
        total_qty = get("quantity", "qty.", "qty")
        if total_qty == "" and "quantity available" in r:
            if number(get("quantity discrepant") or 0):
                raise ValueError("Reconcile discrepant quantity before use")
            total_qty = sum(number(get(key) or 0) for key in (
                "quantity available", "quantity pledged (margin)",
                "quantity pledged (loan)", "quantity t1", "quantity t+1"
            ))
        n = shares(total_qty)
        avg = number(
            get(
                "average",
                "avg. cost",
                "average price",
                "average cost",
                "avg price",
                "average buy price",
            )
        )
        sector = get("sector") or "Unknown"
        sector = str(sector).strip()
        if not sector or sector[0] in "=+-@" or not sector.isprintable() or len(sector)>120:
            raise ValueError("Invalid sector")
        old = out.get(s, dict(quantity=0, average=0, sector=sector))
        if old["sector"] != sector:
            raise ValueError("Resolve conflicting sectors")
        total = n + old["quantity"]
        out[s] = dict(
            quantity=total,
            average=(old["quantity"] * old["average"] + avg * n) / total,
            sector=sector,
        )
    return out


def adjust(row, factor):
    f = number(factor)
    return dict(row, quantity=shares(row["quantity"] * f), average=row["average"] / f)


def summary(book, quotes):
    rows = {}
    for s, r in book.items():
        cost = r["quantity"] * r["average"]
        p = quotes.get(s)
        value = r["quantity"] * number(p) if p else None
        rows[s] = dict(
            **r,
            cost=cost,
            price=p,
            value=value,
            pnl=None if value is None else value - cost
        )
    cost = sum(r["cost"] for r in rows.values())
    missing = [s for s, r in rows.items() if r["value"] is None]
    total = None if missing else sum(r["value"] for r in rows.values())
    for r in rows.values():
        r["weight"] = r["value"] / total if total else None
    return dict(
        holdings=rows,
        invested=cost,
        value=total,
        pnl=None if missing else total - cost,
        missing=missing,
    )


def realized(source=ROOT / "data/transactions.csv"):
    lots = defaultdict(deque)
    pnl = 0
    df = pd.read_csv(local_csv(source))
    df["timestamp"] = pd.to_datetime(df.timestamp, utc=True)
    for r in df.sort_values("timestamp", kind="stable").itertuples():
        queue = lots[r.symbol]
        if r.side in ("SPLIT", "BONUS"):
            f = number(r.quantity)
            for lot in queue:
                lot[:] = shares(lot[0] * f), lot[1] / f
            continue
        n = shares(r.quantity)
        p = number(r.price)
        fee = number(r.charges)
        if r.side == "BUY":
            queue.append([n, p + fee / n])
        elif r.side == "SELL":
            pnl -= fee
            while n:
                if not queue:
                    raise ValueError("Incomplete FIFO ledger")
                k = min(n, queue[0][0])
                pnl += k * (p - queue[0][1])
                n -= k
                queue[0][0] -= k
                if not queue[0][0]:
                    queue.popleft()
        else:
            raise ValueError(r.side)
    return pnl if len(df) else None
