import os
from .data_provider import settings
from .portfolio import number, shares


def charges(quantity, price, rates=None):
    if not quantity:
        return 0.0
    r = settings["fees"] if rates is None else rates
    qty = shares(abs(quantity))
    signed_qty = qty if quantity > 0 else -qty
    px = number(price)
    if os.getenv("ATLAS_RUST") == "1":
        from .native_stats import tx_costs

        native = tx_costs(signed_qty, px, r, backend="auto")
        if native is not None:
            return native["total"]
    v = qty * px
    return round(
        v * ((r["brokerage"] + r["exchange"] + r["sebi"]) * (1 + r["gst"]) + r["stt"])
        + (v * r["stamp"] if quantity > 0 else r["dp"]),
        2,
    )
