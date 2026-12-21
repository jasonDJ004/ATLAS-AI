"""Optional local accelerator. Only load a library built from trusted source."""

import ctypes
from functools import lru_cache
import os
import sys

import numpy as np
from .storage import ROOT, checked


def library_path():
    name = {"win32": "atlas_stats.dll", "darwin": "libatlas_stats.dylib"}.get(
        sys.platform, "libatlas_stats.so"
    )
    return checked(ROOT / "native/target/local" / name, ROOT)


@lru_cache(maxsize=1)
def _load():
    library = ctypes.CDLL(str(library_path()))
    function = library.atlas_summary_v1
    array = np.ctypeslib.ndpointer(
        dtype=np.float64, ndim=1, flags=("C_CONTIGUOUS", "ALIGNED", "WRITEABLE")
    )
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
    names = (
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
    result = dict(zip(names, output.tolist()))
    if not initial:
        result.update(probability_gain10=None, probability_gain20=None)
    return result
