"""Optional local accelerator. Only load a library built from trusted source."""

import ctypes
from functools import lru_cache
import os
import sys

import numpy as np
from .storage import ROOT, checked

_SUMMARY_NAMES = (
    "p5",
    "p25",
    "median",
    "p75",
    "p95",
    "mean",
    "probability_loss",
    "probability_gain10",
    "probability_gain20",
    "es95",
)
_TECHNICAL_NAMES = (
    "sma20",
    "sma50",
    "sma200",
    "rsi14",
    "macd",
    "signal",
    "histogram",
    "lower",
    "upper",
    "atr14",
    "support",
    "resistance",
    "max_drawdown",
)
_CONCENTRATION_NAMES = (
    "total",
    "invested",
    "hhi_invested",
    "effective_n",
    "top1_weight",
    "top3_weight",
)
_ROBUST_NAMES = ("median", "mad", "p25", "p75", "iqr", "mean", "sample_std")
_STRESS_NAMES = ("loss", "loss_fraction", "shocked_total", "drawdown_pct", "recovery_factor")
_TX_COST_NAMES = ("turnover", "brokerage", "exchange", "sebi", "gst", "stt", "stamp_or_dp", "total")
_POS_SIZE_NAMES = ("affordable_qty", "risk_capped_qty", "vol_capped_qty", "est_cost", "residual_cash")
_RATE_KEYS = ("brokerage", "exchange", "sebi", "gst", "stt", "stamp", "dp")


def library_path():
    name = {"win32": "atlas_stats.dll", "darwin": "libatlas_stats.dylib"}.get(
        sys.platform, "libatlas_stats.so"
    )
    return checked(ROOT / "native/target/local" / name, ROOT)


@lru_cache(maxsize=1)
def _load_library():
    return ctypes.CDLL(str(library_path()))


@lru_cache(maxsize=1)
def _load():
    library = _load_library()
    array = np.ctypeslib.ndpointer(
        dtype=np.float64, ndim=1, flags=("C_CONTIGUOUS", "ALIGNED", "WRITEABLE")
    )
    function = library.atlas_summary_v1
    function.argtypes = (array, ctypes.c_size_t, ctypes.c_double, array)
    function.restype = ctypes.c_int

    valuation = library.atlas_value_v1
    matrix = np.ctypeslib.ndpointer(
        dtype=np.float64, ndim=2, flags=("C_CONTIGUOUS", "ALIGNED")
    )
    destination = np.ctypeslib.ndpointer(
        dtype=np.float64, ndim=2, flags=("C_CONTIGUOUS", "ALIGNED", "WRITEABLE")
    )
    valuation.argtypes = (matrix, matrix, destination, *([ctypes.c_size_t] * 3))
    valuation.restype = ctypes.c_int
    return function, valuation


@lru_cache(maxsize=1)
def _load_extended():
    library = _load_library()
    ro1 = np.ctypeslib.ndpointer(
        dtype=np.float64, ndim=1, flags=("C_CONTIGUOUS", "ALIGNED")
    )
    rw1 = np.ctypeslib.ndpointer(
        dtype=np.float64, ndim=1, flags=("C_CONTIGUOUS", "ALIGNED", "WRITEABLE")
    )
    ro2 = np.ctypeslib.ndpointer(
        dtype=np.float64, ndim=2, flags=("C_CONTIGUOUS", "ALIGNED")
    )

    mc_fn = library.atlas_mc_simulate_v1
    mc_fn.argtypes = (
        ro1,
        ro2,
        ro1,
        ctypes.c_size_t,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_size_t,
        ctypes.c_uint64,
        rw1,
    )
    mc_fn.restype = ctypes.c_int

    tech_fn = library.atlas_technical_v1
    dptr = ctypes.POINTER(ctypes.c_double)
    tech_fn.argtypes = (dptr, dptr, dptr, ctypes.c_size_t, rw1)
    tech_fn.restype = ctypes.c_int

    conc_fn = library.atlas_concentration_v1
    conc_fn.argtypes = (dptr, ctypes.c_size_t, ctypes.c_double, rw1)
    conc_fn.restype = ctypes.c_int

    tail_fn = library.atlas_tail_v1
    tail_fn.argtypes = (rw1, ctypes.c_size_t, ctypes.c_double, rw1)
    tail_fn.restype = ctypes.c_int

    robust_fn = library.atlas_robust_stats_v1
    robust_fn.argtypes = (rw1, ctypes.c_size_t, rw1)
    robust_fn.restype = ctypes.c_int

    stress_fn = library.atlas_stress_v1
    stress_fn.argtypes = (
        dptr,
        dptr,
        ctypes.c_double,
        ctypes.c_size_t,
        ctypes.c_size_t,
        rw1,
    )
    stress_fn.restype = ctypes.c_int

    tx_fn = library.atlas_tx_costs_v1
    tx_fn.argtypes = (ctypes.c_double, ctypes.c_double, ro1, rw1)
    tx_fn.restype = ctypes.c_int

    pos_fn = library.atlas_position_size_v1
    pos_fn.argtypes = (
        ctypes.c_double,
        ctypes.c_double,
        ro1,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        rw1,
    )
    pos_fn.restype = ctypes.c_int

    dcf_fn = library.atlas_dcf_v1
    dcf_fn.argtypes = (
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_size_t,
        ctypes.c_double,
        ctypes.c_double,
        rw1,
    )
    dcf_fn.restype = ctypes.c_int

    rdcf_fn = library.atlas_reverse_dcf_v1
    rdcf_fn.argtypes = dcf_fn.argtypes
    rdcf_fn.restype = ctypes.c_int

    ddm_fn = library.atlas_ddm_v1
    ddm_fn.argtypes = (
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_size_t,
        rw1,
    )
    ddm_fn.restype = ctypes.c_int

    pio_fn = library.atlas_piotroski_v1
    pio_fn.argtypes = (ro1, rw1)
    pio_fn.restype = ctypes.c_int

    alt_fn = library.atlas_altman_z_v1
    alt_fn.argtypes = (
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        rw1,
    )
    alt_fn.restype = ctypes.c_int

    ben_fn = library.atlas_beneish_m_v1
    ben_fn.argtypes = (ro1, rw1)
    ben_fn.restype = ctypes.c_int

    bt_fn = library.atlas_backtest_v1
    bt_fn.argtypes = (
        ro1,
        ro1,
        ctypes.c_size_t,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        rw1,
    )
    bt_fn.restype = ctypes.c_int

    return dict(
        mc=mc_fn,
        technical=tech_fn,
        concentration=conc_fn,
        tail=tail_fn,
        robust=robust_fn,
        stress=stress_fn,
        tx_costs=tx_fn,
        position_size=pos_fn,
        dcf=dcf_fn,
        reverse_dcf=rdcf_fn,
        ddm=ddm_fn,
        piotroski=pio_fn,
        altman_z=alt_fn,
        beneish_m=ben_fn,
        backtest=bt_fn,
    )


def functions(backend):
    if backend not in ("auto", "rust", "python"):
        raise ValueError("Expected auto, python or rust")
    if backend == "python" or (backend == "auto" and os.getenv("ATLAS_RUST") != "1"):
        return None
    try:
        return _load()
    except (OSError, AttributeError) as exc:
        if backend == "auto":
            return None
        raise RuntimeError("Build the ATLAS Rust library first") from exc


def _ext_kernel(name, backend="auto"):
    if backend not in ("auto", "rust", "python"):
        raise ValueError("Expected auto, python or rust")
    if backend == "python" or (backend == "auto" and os.getenv("ATLAS_RUST") != "1"):
        return None
    try:
        return _load_extended()[name]
    except (OSError, AttributeError) as exc:
        if backend == "auto":
            return None
        raise RuntimeError("Build the ATLAS Rust library first") from exc


def value_batch(kernel, factors, allocations):
    assets, paths = factors.shape
    count, width = allocations.shape
    if width != assets + 1:
        raise ValueError("Allocation width must include all assets and cash")
    output = np.empty((count, paths))
    if kernel(factors, allocations, output, assets, paths, count):
        raise ValueError("Invalid valuation dimensions")
    return output


def accelerated(terminal, initial, backend):
    """Consumes the private simulation buffer. Never pass caller-owned prices."""
    kernels = functions(backend)
    if kernels is None:
        return None
    function = kernels[0]
    output = np.empty(10)
    if function(terminal, terminal.size, initial, output):
        raise ValueError("Invalid terminal values")
    result = dict(zip(_SUMMARY_NAMES, output.tolist()))
    if not initial:
        result.update(probability_gain10=None, probability_gain20=None)
    return result


def mc_simulate(mean, root, weights, cash=0.0, initial=None, paths=10000, seed=42, backend="auto"):
    """Run correlated Gaussian Monte Carlo end-to-end in Rust; returns None if disabled."""
    kernel = _ext_kernel("mc", backend)
    if kernel is None:
        return None
    mean_arr = np.ascontiguousarray(mean, dtype=np.float64)
    root_arr = np.ascontiguousarray(root, dtype=np.float64)
    weights_arr = np.ascontiguousarray(weights, dtype=np.float64)
    assets = mean_arr.size
    if mean_arr.ndim != 1 or weights_arr.shape != (assets,) or root_arr.shape != (assets, assets):
        raise ValueError("Expected mean (A,), weights (A,), root (A, A)")
    init = float(weights_arr.sum() + cash) if initial is None else float(initial)
    output = np.empty(10, dtype=np.float64)
    if kernel(mean_arr, root_arr, weights_arr, assets, float(cash), init, int(paths), int(seed), output):
        raise ValueError("Invalid Monte Carlo simulation inputs")
    result = dict(zip(_SUMMARY_NAMES, output.tolist()))
    if not init:
        result.update(probability_gain10=None, probability_gain20=None)
    return result


def technical_metrics(close, high=None, low=None, backend="auto"):
    """Compute SMA/RSI/MACD/Bollinger/ATR/prior-20-bar levels/max drawdown in Rust."""
    kernel = _ext_kernel("technical", backend)
    if kernel is None:
        return None
    c = np.ascontiguousarray(close, dtype=np.float64)
    if c.ndim != 1 or c.size == 0:
        raise ValueError("Expected non-empty 1D close array")
    c_ptr = c.ctypes.data_as(ctypes.POINTER(ctypes.c_double))
    if high is None and low is None:
        h_ptr = ctypes.POINTER(ctypes.c_double)()
        l_ptr = ctypes.POINTER(ctypes.c_double)()
    elif high is not None and low is not None:
        h = np.ascontiguousarray(high, dtype=np.float64)
        l = np.ascontiguousarray(low, dtype=np.float64)
        if h.shape != c.shape or l.shape != c.shape:
            raise ValueError("high and low must match close length")
        h_ptr = h.ctypes.data_as(ctypes.POINTER(ctypes.c_double))
        l_ptr = l.ctypes.data_as(ctypes.POINTER(ctypes.c_double))
    else:
        raise ValueError("Provide both high and low or neither")
    output = np.empty(13, dtype=np.float64)
    if kernel(c_ptr, h_ptr, l_ptr, c.size, output):
        raise ValueError("Invalid OHLC series")
    return {
        name: None if np.isnan(val) else float(val)
        for name, val in zip(_TECHNICAL_NAMES, output.tolist())
    }


def concentration_metrics(values, cash=0.0, backend="auto"):
    """Compute total, invested, HHI, effective N, top-1 and top-3 weights in Rust."""
    kernel = _ext_kernel("concentration", backend)
    if kernel is None:
        return None
    arr = np.ascontiguousarray(values, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError("Expected 1D values array")
    ptr = (
        arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double))
        if arr.size
        else ctypes.POINTER(ctypes.c_double)()
    )
    output = np.empty(6, dtype=np.float64)
    if kernel(ptr, arr.size, float(cash), output):
        raise ValueError("Invalid concentration inputs")
    return dict(zip(_CONCENTRATION_NAMES, output.tolist()))


def tail_metrics(losses, confidence=0.95, backend="auto"):
    """Compute (var, es) matching engine.risk_analysis.tail in O(n) via Rust."""
    kernel = _ext_kernel("tail", backend)
    if kernel is None:
        return None
    arr = np.array(losses, dtype=np.float64, copy=True, order="C")
    if arr.ndim != 1 or arr.size == 0:
        raise ValueError("Expected non-empty 1D losses array")
    output = np.empty(2, dtype=np.float64)
    if kernel(arr, arr.size, float(confidence), output):
        raise ValueError("Invalid tail risk inputs")
    return float(output[0]), float(output[1])


def robust_stats(values, backend="auto"):
    """Compute median, MAD, p25, p75, IQR, mean, and sample_std in Rust."""
    kernel = _ext_kernel("robust", backend)
    if kernel is None:
        return None
    arr = np.array(values, dtype=np.float64, copy=True, order="C")
    if arr.ndim != 1 or arr.size == 0:
        raise ValueError("Expected non-empty 1D values array")
    output = np.empty(7, dtype=np.float64)
    if kernel(arr, arr.size, output):
        raise ValueError("Invalid robust stats inputs")
    return dict(zip(_ROBUST_NAMES, output.tolist()))


def _rates_array(rates):
    if isinstance(rates, dict):
        return np.ascontiguousarray([float(rates[k]) for k in _RATE_KEYS], dtype=np.float64)
    arr = np.ascontiguousarray(rates, dtype=np.float64)
    if arr.shape != (7,):
        raise ValueError("Expected 7 fee rates: brokerage, exchange, sebi, gst, stt, stamp, dp")
    return arr


def stress_shocks(values, shocks, cash=0.0, backend="auto"):
    """Evaluate batch scenario shocks in Rust; returns list of metric dicts or None."""
    kernel = _ext_kernel("stress", backend)
    if kernel is None:
        return None
    vals = np.ascontiguousarray(values, dtype=np.float64)
    shk = np.ascontiguousarray(shocks, dtype=np.float64)
    if vals.ndim != 1 or shk.ndim != 2 or shk.shape[1] != vals.size:
        raise ValueError("Expected values (A,) and shocks (S, A)")
    scenarios, assets = shk.shape
    v_ptr = (
        vals.ctypes.data_as(ctypes.POINTER(ctypes.c_double))
        if assets
        else ctypes.POINTER(ctypes.c_double)()
    )
    s_ptr = (
        shk.ctypes.data_as(ctypes.POINTER(ctypes.c_double))
        if shk.size
        else ctypes.POINTER(ctypes.c_double)()
    )
    output = np.empty(scenarios * 5, dtype=np.float64)
    if kernel(v_ptr, s_ptr, float(cash), assets, scenarios, output):
        raise ValueError("Invalid stress shock inputs")
    rows = output.reshape((scenarios, 5))
    return [
        {
            name: None if name == "loss_fraction" and np.isnan(val) else float(val)
            for name, val in zip(_STRESS_NAMES, row.tolist())
        }
        for row in rows
    ]


def tx_costs(quantity, price, rates, backend="auto"):
    """Compute Indian equity fee breakdown in Rust; returns dict or None."""
    kernel = _ext_kernel("tx_costs", backend)
    if kernel is None:
        return None
    r_arr = _rates_array(rates)
    output = np.empty(8, dtype=np.float64)
    if kernel(float(quantity), float(price), r_arr, output):
        raise ValueError("Invalid transaction cost inputs")
    return dict(zip(_TX_COST_NAMES, output.tolist()))


def position_size(
    budget,
    price,
    rates,
    *,
    risk_budget=0.0,
    stop_loss_pct=0.0,
    volatility_ann=0.0,
    target_vol_pct=0.0,
    portfolio_value=0.0,
    backend="auto",
):
    """Compute fee-aware affordability plus risk/vol caps in Rust; returns dict or None."""
    kernel = _ext_kernel("position_size", backend)
    if kernel is None:
        return None
    r_arr = _rates_array(rates)
    output = np.empty(5, dtype=np.float64)
    if kernel(
        float(budget),
        float(price),
        r_arr,
        float(risk_budget),
        float(stop_loss_pct),
        float(volatility_ann),
        float(target_vol_pct),
        float(portfolio_value),
        output,
    ):
        raise ValueError("Invalid position sizing inputs")
    result = dict(zip(_POS_SIZE_NAMES, output.tolist()))
    for k in ("affordable_qty", "risk_capped_qty", "vol_capped_qty"):
        result[k] = int(result[k])
    return result


def dcf(fcf0, growth, terminal_growth, wacc, years=5, net_debt=0.0, shares=1.0, backend="auto"):
    """2-stage DCF intrinsic value in Rust; returns dict or None."""
    kernel = _ext_kernel("dcf", backend)
    if kernel is None:
        return None
    out = np.empty(5, dtype=np.float64)
    if kernel(
        float(fcf0),
        float(growth),
        float(terminal_growth),
        float(wacc),
        int(years),
        float(net_debt),
        float(shares),
        out,
    ):
        raise ValueError("Invalid DCF inputs")
    return dict(
        zip(
            ("pv_stage", "pv_terminal", "enterprise_value", "equity_value", "per_share_value"),
            out.tolist(),
        )
    )


def reverse_dcf(price, fcf0, terminal_growth, wacc, years=5, net_debt=0.0, shares=1.0, backend="auto"):
    """Solve market-implied FCF growth rate embedded in `price`; returns float or None."""
    kernel = _ext_kernel("reverse_dcf", backend)
    if kernel is None:
        return None
    out = np.empty(1, dtype=np.float64)
    if kernel(
        float(price),
        float(fcf0),
        float(terminal_growth),
        float(wacc),
        int(years),
        float(net_debt),
        float(shares),
        out,
    ):
        raise ValueError("Price out of DCF bracket or invalid inputs")
    return float(out[0])


def ddm(dps0, growth, terminal_growth, coe, years=5, backend="auto"):
    """Gordon / 2-stage Dividend Discount Model in Rust; returns float or None."""
    kernel = _ext_kernel("ddm", backend)
    if kernel is None:
        return None
    out = np.empty(1, dtype=np.float64)
    if kernel(float(dps0), float(growth), float(terminal_growth), float(coe), int(years), out):
        raise ValueError("Invalid DDM inputs")
    return float(out[0])


def piotroski_f(values, backend="auto"):
    """Compute Piotroski F-Score (0..9) from 14 fundamental ratios; returns dict or None."""
    kernel = _ext_kernel("piotroski", backend)
    if kernel is None:
        return None
    arr = np.ascontiguousarray(values, dtype=np.float64)
    if arr.shape != (14,):
        raise ValueError("Expected 14 floats for Piotroski F-Score")
    out = np.empty(4, dtype=np.float64)
    if kernel(arr, out):
        raise ValueError("Invalid Piotroski inputs")
    return dict(
        score=int(out[0]),
        profitability=int(out[1]),
        leverage_liquidity=int(out[2]),
        efficiency=int(out[3]),
    )


def altman_z(
    working_capital,
    retained_earnings,
    ebit,
    market_cap,
    revenue,
    total_assets,
    total_liabilities,
    backend="auto",
):
    """Compute Altman Z-Score & distress zone in Rust; returns dict or None."""
    kernel = _ext_kernel("altman_z", backend)
    if kernel is None:
        return None
    out = np.empty(2, dtype=np.float64)
    if kernel(
        float(working_capital),
        float(retained_earnings),
        float(ebit),
        float(market_cap),
        float(revenue),
        float(total_assets),
        float(total_liabilities),
        out,
    ):
        raise ValueError("Invalid Altman Z inputs")
    zone = {0: "distress", 1: "grey", 2: "safe"}.get(int(out[1]), "unknown")
    return dict(z_score=float(out[0]), zone=zone)


def beneish_m(ratios, backend="auto"):
    """Compute Beneish M-Score from 8 classic ratios; returns dict or None."""
    kernel = _ext_kernel("beneish_m", backend)
    if kernel is None:
        return None
    arr = np.ascontiguousarray(ratios, dtype=np.float64)
    if arr.shape != (8,):
        raise ValueError("Expected 8 ratios for Beneish M-Score")
    out = np.empty(2, dtype=np.float64)
    if kernel(arr, out):
        raise ValueError("Invalid Beneish inputs")
    return dict(m_score=float(out[0]), flag=bool(out[1] > 0.5))


def backtest(returns, positions, initial_capital=100_000.0, cost_bps=15.0, rf_annual=0.06, backend="auto"):
    """Run point-in-time walk-forward backtest in Rust; returns dict or None."""
    kernel = _ext_kernel("backtest", backend)
    if kernel is None:
        return None
    r_arr = np.ascontiguousarray(returns, dtype=np.float64)
    p_arr = np.ascontiguousarray(positions, dtype=np.float64)
    if r_arr.ndim != 1 or p_arr.shape != r_arr.shape:
        raise ValueError("returns and positions must be equal-length 1D sequences")
    out = np.empty(9, dtype=np.float64)
    if kernel(r_arr, p_arr, len(r_arr), float(initial_capital), float(cost_bps), float(rf_annual), out):
        raise ValueError("Invalid backtest inputs")
    return dict(
        zip(
            (
                "final_equity",
                "total_return",
                "cagr",
                "ann_vol",
                "sharpe",
                "sortino",
                "max_drawdown",
                "win_rate",
                "turnover",
            ),
            out.tolist(),
        )
    )

