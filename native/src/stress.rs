//! Batch portfolio stress testing across equity, beta, and sector shocks.

use std::slice;

const MAX_ASSETS: usize = 100_000;
const MAX_SCENARIOS: usize = 256;
const MAX_MATRIX_ELEMS: usize = 10_000_000;

/// Evaluates one scenario row against current asset holdings and cash.
/// Returns `[loss, loss_fraction, shocked_total, drawdown_pct, recovery_factor]`.
fn evaluate_scenario(values: &[f64], row: &[f64], total: f64) -> Option<[f64; 5]> {
    let mut loss = 0.0_f64;
    let mut corr = 0.0_f64;
    for (&v, &shock) in values.iter().zip(row.iter()) {
        if !shock.is_finite() || shock < -1.0 {
            return None;
        }
        let delta = -v * shock;
        let y = delta - corr;
        let t = loss + y;
        corr = (t - loss) - y;
        loss = t;
    }
    if !loss.is_finite() {
        return None;
    }
    let shocked_total = total - loss;
    if !shocked_total.is_finite() {
        return None;
    }
    let (loss_fraction, drawdown_pct, recovery_factor) = if total > 0.0 {
        let lf = loss / total;
        let dd = -lf;
        let rf = if loss <= 0.0 {
            0.0
        } else if shocked_total > 0.0 {
            loss / shocked_total
        } else {
            f64::INFINITY
        };
        (lf, dd, rf)
    } else {
        (f64::NAN, 0.0, 0.0)
    };
    Some([loss, loss_fraction, shocked_total, drawdown_pct, recovery_factor])
}

fn compute_stress(
    values: &[f64],
    shocks: &[f64],
    cash: f64,
    assets: usize,
    scenarios: usize,
    out: &mut [f64],
) -> i32 {
    if !cash.is_finite() || cash < 0.0 {
        return 2;
    }
    let mut invested = 0.0_f64;
    let mut corr = 0.0_f64;
    for &v in values {
        if !v.is_finite() || v < 0.0 {
            return 2;
        }
        let y = v - corr;
        let t = invested + y;
        corr = (t - invested) - y;
        invested = t;
    }
    let total = invested + cash;
    if !invested.is_finite() || !total.is_finite() {
        return 2;
    }
    for s in 0..scenarios {
        let row = if assets == 0 {
            &[]
        } else {
            &shocks[s * assets..(s + 1) * assets]
        };
        match evaluate_scenario(values, row, total) {
            Some(metrics) => {
                out[s * 5..(s + 1) * 5].copy_from_slice(&metrics);
            }
            None => return 2,
        }
    }
    0
}

/// # Safety
/// Caller must supply contiguous, aligned arrays:
/// - `values`: `assets` non-negative finite doubles (may be null only when `assets == 0`)
/// - `shocks`: `scenarios * assets` row-major fractional shocks >= -1.0
///   (may be null only when `assets == 0`)
/// - `output`: exclusive writable array of `scenarios * 5` doubles
///
/// Output row layout per scenario:
/// `[loss, loss_fraction, shocked_total, drawdown_pct, recovery_factor]`.
/// `loss_fraction` is `NaN` when total portfolio value is 0; `recovery_factor`
/// is `+inf` on a total wipeout (loss > 0 and shocked_total == 0).
#[no_mangle]
pub unsafe extern "C" fn atlas_stress_v1(
    values: *const f64,
    shocks: *const f64,
    cash: f64,
    assets: usize,
    scenarios: usize,
    output: *mut f64,
) -> i32 {
    if output.is_null()
        || assets > MAX_ASSETS
        || !(1..=MAX_SCENARIOS).contains(&scenarios)
        || (assets > 0 && (values.is_null() || shocks.is_null()))
    {
        return 1;
    }
    let matrix_len = match scenarios.checked_mul(assets) {
        Some(n) if n <= MAX_MATRIX_ELEMS => n,
        _ => return 1,
    };
    let out_len = match scenarios.checked_mul(5) {
        Some(n) => n,
        None => return 1,
    };
    let vals = if assets == 0 {
        &[]
    } else {
        unsafe { slice::from_raw_parts(values, assets) }
    };
    let shk = if matrix_len == 0 {
        &[]
    } else {
        unsafe { slice::from_raw_parts(shocks, matrix_len) }
    };
    let out = unsafe { slice::from_raw_parts_mut(output, out_len) };
    compute_stress(vals, shk, cash, assets, scenarios, out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: f64, b: f64) {
        assert!((a - b).abs() < 1e-10, "{a} != {b}");
    }

    #[test]
    fn uniform_market_shocks_match_stress_testing() {
        let values = [100_000.0, 200_000.0, 100_000.0];
        let cash = 100_000.0; // total = 500_000, invested = 400_000
        let shocks = [
            -0.05, -0.05, -0.05, // market_5
            -0.10, -0.10, -0.10, // market_10
            -0.20, -0.20, -0.20, // market_20
            -0.30, -0.30, -0.30, // market_30
        ];
        let mut out = [0.0; 20];
        assert_eq!(compute_stress(&values, &shocks, cash, 3, 4, &mut out), 0);
        // market_5: loss = 20_000, frac = 0.04, shocked = 480_000
        close(out[0], 20_000.0);
        close(out[1], 0.04);
        close(out[2], 480_000.0);
        close(out[3], -0.04);
        close(out[4], 20_000.0 / 480_000.0);
        // market_30: loss = 120_000, frac = 0.24, shocked = 380_000
        close(out[15], 120_000.0);
        close(out[16], 0.24);
        close(out[17], 380_000.0);
        close(out[18], -0.24);
        close(out[19], 120_000.0 / 380_000.0);
    }

    #[test]
    fn macro_offset_and_sector_shocks() {
        // IT (+4% on INR -10%) vs Bank (-5%)
        let values = [100.0, 100.0];
        let shocks = [0.04, -0.05, -0.40, 0.0];
        let mut out = [0.0; 10];
        assert_eq!(compute_stress(&values, &shocks, 0.0, 2, 2, &mut out), 0);
        // Scenario 0: loss = -(4 - 5) = 1.0
        close(out[0], 1.0);
        close(out[1], 0.005);
        close(out[2], 199.0);
        close(out[4], 1.0 / 199.0);
        // Scenario 1: largest sector falls 40%
        close(out[5], 40.0);
        close(out[6], 0.20);
        close(out[7], 160.0);
        close(out[9], 0.25);
    }

    #[test]
    fn positive_shock_and_wipeout_boundaries() {
        let values = [100.0];
        let shocks = [0.20, -1.0];
        let mut out = [0.0; 10];
        assert_eq!(compute_stress(&values, &shocks, 0.0, 1, 2, &mut out), 0);
        // Gain: negative loss, recovery_factor = 0
        close(out[0], -20.0);
        close(out[1], -0.2);
        close(out[2], 120.0);
        close(out[3], 0.2);
        assert_eq!(out[4], 0.0);
        // Total wipeout: shocked_total = 0, recovery_factor = +inf
        close(out[5], 100.0);
        close(out[6], 1.0);
        close(out[7], 0.0);
        close(out[8], -1.0);
        assert!(out[9].is_infinite() && out[9].is_sign_positive());
    }

    #[test]
    fn cash_only_and_zero_total_portfolios() {
        let mut out = [0.0; 5];
        assert_eq!(compute_stress(&[], &[], 50_000.0, 0, 1, &mut out), 0);
        assert_eq!(out, [0.0, 0.0, 50_000.0, 0.0, 0.0]);
        assert_eq!(compute_stress(&[], &[], 0.0, 0, 1, &mut out), 0);
        assert_eq!(out[0], 0.0);
        assert!(out[1].is_nan());
        assert_eq!(out[2], 0.0);
    }

    #[test]
    fn rejects_invalid_inputs_and_null_ptrs() {
        let mut out = [0.0; 5];
        assert_eq!(compute_stress(&[-1.0], &[0.0], 0.0, 1, 1, &mut out), 2);
        assert_eq!(compute_stress(&[10.0], &[-1.01], 0.0, 1, 1, &mut out), 2);
        assert_eq!(compute_stress(&[10.0], &[f64::NAN], 0.0, 1, 1, &mut out), 2);
        assert_eq!(compute_stress(&[10.0], &[0.0], f64::INFINITY, 1, 1, &mut out), 2);
        assert_eq!(
            unsafe { atlas_stress_v1(std::ptr::null(), std::ptr::null(), 0.0, 1, 1, out.as_mut_ptr()) },
            1
        );
        assert_eq!(
            unsafe { atlas_stress_v1(std::ptr::null(), std::ptr::null(), 0.0, 0, 0, out.as_mut_ptr()) },
            1
        );
        assert_eq!(
            unsafe { atlas_stress_v1(std::ptr::null(), std::ptr::null(), 0.0, 0, 257, out.as_mut_ptr()) },
            1
        );
    }
}
