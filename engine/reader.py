"""ATLAS Reader. Explain an existing snapshot without making investment decisions."""

from math import isfinite


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def _money(value):
    whole, cents = f"{abs(value):.2f}".split(".")
    groups = [whole[-3:]]
    whole = whole[:-3]
    while whole:
        groups.insert(0, whole[-2:])
        whole = whole[:-2]
    return "₹" + ",".join(groups) + "." + cents


def _ticker(symbol):
    return symbol.removeprefix("NSE:")


def warning_text(message):
    """Translate the internal reminder emitted for delayed public quotes."""
    if message == "delayed_public_data: disclose delay vs broker-verified quotes":
        return "This public price may be delayed. Verify it with your broker."
    return message


def daily_summary(report):
    """Return the same short explanation for the web, desktop and chat."""
    p = report.get("portfolio")
    b = report["breadth"]
    if not report["session"]:
        return {
            "headline": "There are no closing prices yet.",
            "detail": "Load NSE price history and refresh the brief.",
        }
    if not p:
        total = b["advances"] + b["declines"] + b["flat"]
        if not total:
            return {
                "headline": "No earlier prices to compare yet.",
                "detail": "Two closing prices are needed to show a change.",
            }
        count = len(report["alerts"])
        noun = "stock" if b["advances"] == 1 else "stocks"
        if count:
            alerts = (
                f'{count} tracked stock{"s" if count != 1 else ""} triggered alerts.'
            )
        elif report["tracked"]:
            alerts = "No alerts on the available prices."
        elif report.get("missing"):
            alerts = "Prices are missing for the stocks you follow."
        else:
            alerts = "Add stocks to your watchlist to check for alerts."
        return {
            "headline": f'{b["advances"]:,} {noun} rose and {b["declines"]:,} fell.',
            "detail": f'{b["flat"]:,} {"was" if b["flat"] == 1 else "were"} unchanged. {alerts}',
        }
    if p["value"] is None:
        return {
            "headline": "Some holdings have no closing price.",
            "detail": "The total and risk estimate need prices for every holding.",
        }
    move = p["impact"]
    if move is None:
        return {
            "headline": "Your portfolio is worth " + _money(p["value"]) + ".",
            "detail": "An earlier price is missing, so the change is unknown.",
        }
    if round(move, 2) == 0:
        headline = "Your portfolio value was unchanged."
    else:
        direction = "rose" if move > 0 else "fell"
        headline = f"Your portfolio {direction} by {_money(move)}"
        if p["impact_pct"] is not None:
            headline += f' ({abs(p["impact_pct"]):.2f}%)'
        headline += "."
    impacts = {s: h["impact"] for s, h in p["holdings"].items()}
    top = max(impacts, key=impacts.get)
    bottom = min(impacts, key=impacts.get)
    drivers = []
    if round(impacts[top], 2) > 0:
        drivers.append(f"{_ticker(top)} added {_money(impacts[top])}")
    if round(impacts[bottom], 2) < 0:
        drivers.append(
            f"{_ticker(bottom)} reduced the total by {_money(impacts[bottom])}"
        )
    return {
        "headline": headline,
        "detail": (
            " and ".join(drivers) + "."
            if drivers
            else "No holding changed by a paisa or more."
        )
        + " This estimate uses the same shares at both closes.",
    }


def alert_explanation(row):
    """Link alerts to the observed price, volume or crossing behind them."""
    messages = []
    for reason in row["signals"]:
        if reason == "Large move":
            direction = "rose" if row["change_pct"] > 0 else "fell"
            messages.append(
                f'Price {direction} from {_money(row["previous"])} to {_money(row["close"])}.'
            )
        elif reason == "Unusual volume":
            messages.append(
                f'Volume was {row["volume_ratio"]:.2f} times the average of the previous 20 sessions.'
            )
        elif reason in ("Above prior 20 highs", "Below prior 20 lows"):
            above = reason.startswith("Above")
            level = row["resistance" if above else "support"]
            messages.append(
                f'Price closed {"above" if above else "below"} the prior 20-session {"high" if above else "low"} of {_money(level)}.'
            )
        else:
            messages.append(
                reason.replace("Crossed up ", "Crossed above ").replace(
                    "Crossed down ", "Crossed below "
                )
                + "."
            )
    return " ".join(messages)


def _price_summary(report):
    judge = _mapping(report.get("judge"))
    levels = _mapping(report.get("levels"))
    close = _number(report.get("completed_close"))
    count = None
    for value in (
        report.get("bars_completed"),
        levels.get("bars_used"),
        report.get("bars_count"),
    ):
        if _number(value) is not None and value >= 0:
            count = int(value)
            break
    lo, hi = _number(levels.get("s1")), _number(levels.get("r1"))
    short = count is not None and count < 21
    has_range = (
        count is not None
        and not short
        and levels.get("sufficient_bars", True)
        and lo is not None
        and hi is not None
        and 0 < lo < hi
    )
    verdict = str(judge.get("verdict", "")).upper()
    restricted = judge.get("blockers") or verdict in {"BLOCK", "REVISE"}
    delayed = report.get("delayed", True) or not report.get("verified", False)
    stale = report.get("stale") or _mapping(report.get("oracle")).get("stale_flags")
    action = str(judge.get("final_action") or "WAIT FOR DATA").upper()
    if close is None or close <= 0:
        headline = "Wait for a closing price"
        price = "There is no completed session to compare."
    else:
        price = f"The last close was {_money(close)}."
        series = report.get("spark") or []
        if (
            isinstance(series, list)
            and len(series) >= 2
            and all(isinstance(r, dict) for r in series[-2:])
        ):
            prev = _number(series[-2].get("close"))
            if (
                prev
                and prev > 0
                and series[-2].get("date")
                and str(series[-2]["date"]) < str(series[-1].get("date") or "")
                and series[-1].get("close") == close
                and series[-1].get("date") == report.get("completed_date")
            ):
                diff = (close / prev - 1) * 100
                change = (
                    f'{"up" if diff>0 else "down"} {abs(diff):.2f}%'
                    if diff
                    else "unchanged"
                )
                price = f"The stock closed at {_money(close)}, {change} from {_money(prev)}."
        if has_range:
            price += (
                f" The previous 20 sessions ranged from {_money(lo)} to {_money(hi)}."
            )
        elif short:
            price += f" The price range needs 21 closing prices. We have {count}."
        if stale:
            headline = "Wait for a fresh price"
        elif (
            restricted
            or action == "WAIT FOR DATA"
            or verdict not in {"APPROVE", "APPROVE_WITH_WARNINGS"}
        ):
            headline = "More evidence is needed"
        elif delayed:
            headline = "Check the price before acting"
        else:
            headline = {
                "WATCHLIST": "This stock is on the watchlist",
                "HOLD": "Review the case for holding",
                "AVOID": "Review the reasons to avoid this stock",
                "BUY": "Review the proposed purchase",
                "ACCUMULATE": "Review the proposed increase",
                "SELL": "Review the proposed sale",
                "REDUCE": "Review the proposed reduction",
            }.get(action, "Review the evidence")
    checks = []
    if close is None or close <= 0 or stale or delayed:
        checks.append("Confirm the latest price and time with your broker.")
    if restricted:
        checks.append("Review the safety warnings before considering any action.")
    if short:
        checks.append("Wait for 21 completed sessions before using price levels.")
    return headline, price, checks


def stock_summary(report, fundamentals=None):
    """Use numeric evidence and approved statuses only. Never treat news as facts."""
    headline, price, checks = _price_summary(report)
    levels = _mapping(report.get("levels"))
    f = _mapping(fundamentals)
    unit = str(f.get("currency_unit") or "cr").lower().strip()
    unit = {"cr": "crore", "crores": "crore", "lakhs": "lakh"}.get(unit, unit)
    if unit not in {"crore", "lakh", "million", "billion"}:
        # An ambiguous unit can change the meaning of every amount.
        f = {}
    revenue = _number(f.get("revenue_cr"))
    growth = _number(f.get("revenue_growth_pct", f.get("sales_growth_pct")))
    profit = _number(f.get("pat_cr"))
    cash = _number(f.get("ocf_cr"))
    facts = []
    if revenue is not None and revenue >= 0:
        facts.append(f"Sales were {_money(revenue)} {unit}.")
    if growth is not None:
        facts.append(
            ("Sales rose" if growth > 0 else "Sales fell") + f" {abs(growth):.2f}%."
            if growth
            else "Sales were unchanged."
        )
    if profit is not None:
        facts.append(
            f'The company {"earned" if profit>=0 else "lost"} {_money(profit)} {unit} after tax.'
        )
    if not facts:
        facts.append("Sales and profit figures are missing from this report.")
    if _mapping(report.get("corporate_action_guard")).get("suspect_corporate_action"):
        risk = "A split or bonus issue may distort the price trend. Check the adjusted price history."
    elif cash is not None:
        risk = f'Operations {"used" if cash<0 else "generated"} {_money(cash)} {unit} in cash.'
        risk += (
            " Check how the company will cover that shortfall."
            if cash < 0
            else " Check how much remains after investment spending."
        )
    elif _number(levels.get("max_drawdown_pct")) is not None:
        risk = f'The largest drop from a previous peak was {abs(levels["max_drawdown_pct"]):.2f}%. Losses can be larger.'
    else:
        risk = (
            "Operating cash flow is missing. Check whether sales are bringing in cash."
        )
    if profit is None or cash is None:
        checks.append("Check profit and cash flow in the latest company filing.")
    elif cash < 0 or profit < 0:
        checks.append(
            "Look for smaller losses and improving cash flow in the next results."
            if profit < 0
            else "Check whether operating cash flow turns positive next quarter."
        )
    else:
        checks.append("Compare profit and cash flow with the same period last year.")
    period = str(f.get("period") or f.get("fy_label") or "").strip()
    if len(period) > 48 or not all(c.isalnum() or c in " -/." for c in period):
        period = ""
    return dict(
        headline=headline,
        price=price,
        business=" ".join(facts),
        period=period,
        risk=risk,
        checks=checks,
    )
