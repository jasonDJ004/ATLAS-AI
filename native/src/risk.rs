//! Portfolio concentration (HHI, top-1/top-3 weights) and tail risk (VaR/ES).

use std::cmp::Ordering;
use std::slice;

const MAX_HOLDINGS: usize = 100_000;
const MAX_LOSSES: usize = 1_000_000;

fn concentration(values: &[f64], cash: f64) -> Option<[f64; 6]> {
    if !cash.is_finite() || cash < 0.0 {
        return None;
    }
    let mut invested = 0.0;
    let mut corr = 0.0;
    let mut top = [0.0_f64; 3];
    for &v in values {
        if !v.is_finite() || v < 0.0 {
            return None;
        }
        let y = v - corr;
        let t = invested + y;
        corr = (t - invested) - y;
        invested = t;
        if v > top[0] {
            top[2] = top[1];
            top[1] = top[0];
            top[0] = v;
        } else if v > top[1] {
            top[2] = top[1];
            top[1] = v;
        } else if v > top[2] {
            top[2] = v;
        }
    }
    let total = invested + cash;
    if !invested.is_finite() || !total.is_finite() {
        return None;
    }
    let (hhi, eff_n) = if invested > 0.0 {
        let mut h = 0.0;
        let mut hc = 0.0;
        for &v in values {
            let w = v / invested;
            let sq = w * w;
            let y = sq - hc;
            let t = h + y;
            hc = (t - h) - y;
            h = t;
        }
        if h > 0.0 && h.is_finite() {
            (h, 1.0 / h)
        } else {
            (0.0, 0.0)
        }
    } else {
        (0.0, 0.0)
    };
    let top1 = if total > 0.0 { top[0] / total } else { 0.0 };
    let top3 = if total > 0.0 {
        (top[0] + top[1] + top[2]) / total
    } else {
        0.0
    };
    let out = [total, invested, hhi, eff_n, top1, top3];
    out.iter().all(|x| x.is_finite()).then_some(out)
}

/// # Safety
/// Caller supplies `values` (aligned array of `len` non-negative finite doubles; may be null
/// only when `len == 0`) and `output` (exclusive writable array of 6 doubles).
///
/// Output layout: `[total, invested, hhi_invested, effective_n, top1_weight, top3_weight]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_concentration_v1(
    values: *const f64,
    len: usize,
    cash: f64,
    output: *mut f64,
) -> i32 {
    if output.is_null() || len > MAX_HOLDINGS || (len > 0 && values.is_null()) {
        return 1;
    }
    let slice = if len == 0 {
        &[]
    } else {
        unsafe { slice::from_raw_parts(values, len) }
    };
    match concentration(slice, cash) {
        Some(out) => {
            unsafe { std::ptr::copy_nonoverlapping(out.as_ptr(), output, out.len()) };
            0
        }
        None => 2,
    }
}

/// Linear-interpolated quantile and Expected Shortfall matching `engine/risk_analysis.py::tail`.
fn tail_stats(losses: &mut [f64], confidence: f64) -> Option<[f64; 2]> {
    if losses.is_empty()
        || !confidence.is_finite()
        || confidence <= 0.0
        || confidence >= 1.0
        || losses.iter().any(|x| !x.is_finite())
    {
        return None;
    }
    let n = losses.len();
    let nf = n as f64;
    let rank = (nf - 1.0) * confidence;
    let lo_idx = rank.floor() as usize;
    let hi_idx = rank.ceil() as usize;

    losses.select_nth_unstable_by(lo_idx, |a, b| {
        a.partial_cmp(b).unwrap_or(Ordering::Equal)
    });
    let lo = losses[lo_idx];
    let hi = if hi_idx > lo_idx {
        losses[hi_idx..].select_nth_unstable_by(0, |a, b| {
            a.partial_cmp(b).unwrap_or(Ordering::Equal)
        });
        losses[hi_idx]
    } else {
        lo
    };
    let var = lo + (hi - lo) * rank.fract();

    let mass = nf * (1.0 - confidence);
    let count = (mass.ceil() as usize).clamp(1, n);
    let split = n - count;
    losses.select_nth_unstable_by(split, |a, b| {
        a.partial_cmp(b).unwrap_or(Ordering::Equal)
    });
    let worst = &losses[split..];
    let mut sum = 0.0;
    let mut min_worst = f64::INFINITY;
    for &x in worst {
        sum += x;
        if x < min_worst {
            min_worst = x;
        }
    }
    let es = (sum - (count as f64 - mass) * min_worst) / mass;
    (var.is_finite() && es.is_finite()).then_some([var, es])
}

/// # Safety
/// Caller supplies `losses` (exclusive aligned writable array of `len` doubles, reordered
/// in place) and `output` (separate exclusive writable array of 2 doubles).
///
/// Output layout: `[var, es]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_tail_v1(
    losses: *mut f64,
    len: usize,
    confidence: f64,
    output: *mut f64,
) -> i32 {
    if losses.is_null() || output.is_null() || !(1..=MAX_LOSSES).contains(&len) {
        return 1;
    }
    let data = unsafe { slice::from_raw_parts_mut(losses, len) };
    match tail_stats(data, confidence) {
        Some(out) => {
            unsafe { std::ptr::copy_nonoverlapping(out.as_ptr(), output, out.len()) };
            0
        }
        None => 2,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn equal_weight_concentration() {
        let out = concentration(&[25.0, 25.0, 25.0, 25.0], 100.0).unwrap();
        assert_eq!(out[0], 200.0);
        assert_eq!(out[1], 100.0);
        assert!((out[2] - 0.25).abs() < 1e-12);
        assert!((out[3] - 4.0).abs() < 1e-12);
        assert!((out[4] - 0.125).abs() < 1e-12);
        assert!((out[5] - 0.375).abs() < 1e-12);
    }

    #[test]
    fn empty_and_cash_only() {
        let out = concentration(&[], 500.0).unwrap();
        assert_eq!(out, [500.0, 0.0, 0.0, 0.0, 0.0, 0.0]);
        let zero = concentration(&[], 0.0).unwrap();
        assert_eq!(zero, [0.0; 6]);
    }

    #[test]
    fn tail_exact_matches_python_formula() {
        let mut data: Vec<f64> = (1..=40).map(|x| x as f64).collect();
        let [var, es] = tail_stats(&mut data, 0.95).unwrap();
        assert!((var - 38.05).abs() < 1e-10);
        assert!((es - 39.5).abs() < 1e-10);
    }

    #[test]
    fn tail_fractional_boundary() {
        let mut data: Vec<f64> = (0..30).map(|x| x as f64).collect();
        let [_var, es] = tail_stats(&mut data, 0.95).unwrap();
        // mass = 1.5, count = 2, worst = [28, 29], min = 28
        // es = (57 - 0.5 * 28) / 1.5 = 43 / 1.5 = 28.666666...
        assert!((es - (43.0 / 1.5)).abs() < 1e-10);
    }

    #[test]
    fn rejects_invalid_risk_inputs() {
        assert!(concentration(&[-1.0], 0.0).is_none());
        assert!(concentration(&[f64::NAN], 0.0).is_none());
        assert!(concentration(&[1.0], f64::INFINITY).is_none());
        assert!(tail_stats(&mut [], 0.95).is_none());
        assert!(tail_stats(&mut [1.0], 1.0).is_none());
        assert!(tail_stats(&mut [1.0], 0.0).is_none());
        assert!(tail_stats(&mut [f64::NAN], 0.95).is_none());
    }
}
