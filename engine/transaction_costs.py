from .data_provider import settings
from .portfolio import number, shares


def charges(quantity, price, rates=None):
    if not quantity:
        return 0.0
    r = settings["fees"] if rates is None else rates
    v = shares(abs(quantity)) * number(price)
    return round(
        v * ((r["brokerage"] + r["exchange"] + r["sebi"]) * (1 + r["gst"]) + r["stt"])
        + (v * r["stamp"] if quantity > 0 else r["dp"]),
        2,
    )
