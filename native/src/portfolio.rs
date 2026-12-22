//! Indian equity transaction cost breakdown and risk/volatility position sizing.

use std::slice;

/// Round to 2 decimal places using half-to-even (matching Python's `round(x, 2)`).
#[inline]
fn round_dp2(x: f64) -> f64 {
    let scaled = x * 100.0;
    scaled.round_ties_even() / 100.0
}

fn validate_rates(rates: &[f64]) -> bool {
    rates.len() == 7 && rates.iter().all(|r| r.is_finite() && *r >= 0.0)
}

/// Computes exact fee breakdown matching `engine/transaction_costs.py::charges`.
/// Returns `[turnover, brokerage, exchange, sebi, gst, stt, stamp_or_dp, total_rounded]`.
fn compute_tx_costs(quantity: f64, price: f64, rates: &[f64]) -> Option<[f64; 8]> {
    if !quantity.is_finite()
        || !price.is_finite()
        || price < 0.0
        || !validate_rates(rates)
        || (quantity.abs() - quantity.abs().floor()).abs() > 1e-9
    {
        return None;
    }
    if quantity == 0.0 {
        return Some([0.0; 8]);
    }
    let abs_qty = quantity.abs();
    let v = abs_qty * price;
    if !v.is_finite() {
        return None;
    }
    let brok_r = rates[0];
    let exch_r = rates[1];
    let sebi_r = rates[2];
    let gst_r = rates[3];
    let stt_r = rates[4];
    let stamp_r = rates[5];
    let dp = rates[6];

    let brokerage = v * brok_r;
    let exchange = v * exch_r;
    let sebi = v * sebi_r;
    let gst = (brokerage + exchange + sebi) * gst_r;
    let stt = v * stt_r;
    let stamp_or_dp = if quantity > 0.0 { v * stamp_r } else { dp };
    let raw_total = v * ((brok_r + exch_r + sebi_r) * (1.0 + gst_r) + stt_r) + stamp_or_dp;
    let total = round_dp2(raw_total);
    let out = [v, brokerage, exchange, sebi, gst, stt, stamp_or_dp, total];
    out.iter().all(|x| x.is_finite()).then_some(out)
}

/// # Safety
/// Caller supplies `rates` (aligned array of 7 non-negative finite doubles:
/// `[brokerage, exchange, sebi, gst, stt, stamp, dp]`) and `output` (exclusive
/// writable array of 8 doubles).
///
/// Output layout: `[turnover, brokerage, exchange, sebi, gst, stt, stamp_or_dp, total_rounded]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_tx_costs_v1(
    quantity: f64,
    price: f64,
    rates: *const f64,
    output: *mut f64,
) -> i32 {
    if rates.is_null() || output.is_null() {
        return 1;
    }
    let r = unsafe { slice::from_raw_parts(rates, 7) };
    match compute_tx_costs(quantity, price, r) {
        Some(out) => {
            unsafe { std::ptr::copy_nonoverlapping(out.as_ptr(), output, out.len()) };
            0
        }
        None => 2,
    }
}

/// Exact integer affordability search matching `engine/position_sizing.py::affordable`,
/// plus optional risk-budget and volatility-target caps.
/// Returns `[affordable_qty, risk_capped_qty, vol_capped_qty, est_cost, residual_cash]`.
fn compute_position_size(
    budget: f64,
    price: f64,
    rates: &[f64],
    risk_budget: f64,
    stop_loss_pct: f64,
    volatility_ann: f64,
    target_vol_pct: f64,
    portfolio_value: f64,
) -> Option<[f64; 5]> {
    if !budget.is_finite()
        || budget < 0.0
        || !price.is_finite()
        || price <= 0.0
        || !validate_rates(rates)
        || !risk_budget.is_finite()
        || risk_budget < 0.0
        || !stop_loss_pct.is_finite()
        || !(0.0..1.0).contains(&stop_loss_pct)
        || !volatility_ann.is_finite()
        || volatility_ann < 0.0
        || !target_vol_pct.is_finite()
        || target_vol_pct < 0.0
        || !portfolio_value.is_finite()
        || portfolio_value < 0.0
    {
        return None;
    }

    let raw_hi = budget / price;
    if !raw_hi.is_finite() || raw_hi > 1e12 {
        return None;
    }
    let mut lo: u64 = 0;
    let mut hi: u64 = (raw_hi.floor() as u64).saturating_add(1);
    while hi - lo > 1 {
        let mid = lo + (hi - lo) / 2;
        let fees = compute_tx_costs(mid as f64, price, rates)?[7];
        if (mid as f64) * price + fees <= budget {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    let affordable = lo;

    let risk_capped = if risk_budget > 0.0 && stop_loss_pct > 0.0 {
        let cap = (risk_budget / (price * stop_loss_pct)).floor();
        if cap.is_finite() && cap >= 0.0 {
            affordable.min(cap as u64)
        } else {
            affordable
        }
    } else {
        affordable
    };

    let vol_capped = if volatility_ann > 0.0 && target_vol_pct > 0.0 && portfolio_value > 0.0 {
        let cap = ((portfolio_value * target_vol_pct) / (price * volatility_ann)).floor();
        if cap.is_finite() && cap >= 0.0 {
            affordable.min(cap as u64)
        } else {
            affordable
        }
    } else {
        affordable
    };

    let recommended = affordable.min(risk_capped).min(vol_capped);
    let rec_fees = compute_tx_costs(recommended as f64, price, rates)?[7];
    let est_cost = (recommended as f64) * price + rec_fees;
    let residual_cash = budget - est_cost;
    let out = [
        affordable as f64,
        risk_capped as f64,
        vol_capped as f64,
        est_cost,
        residual_cash,
    ];
    out.iter().all(|x| x.is_finite()).then_some(out)
}

/// # Safety
/// Caller supplies `rates` (aligned array of 7 non-negative finite doubles:
/// `[brokerage, exchange, sebi, gst, stt, stamp, dp]`) and `output` (exclusive
/// writable array of 5 doubles).
///
/// Output layout: `[affordable_qty, risk_capped_qty, vol_capped_qty, est_cost, residual_cash]`.
/// `est_cost` and `residual_cash` reflect `min(affordable_qty, risk_capped_qty, vol_capped_qty)`.
#[no_mangle]
pub unsafe extern "C" fn atlas_position_size_v1(
    budget: f64,
    price: f64,
    rates: *const f64,
    risk_budget: f64,
    stop_loss_pct: f64,
    volatility_ann: f64,
    target_vol_pct: f64,
    portfolio_value: f64,
    output: *mut f64,
) -> i32 {
    if rates.is_null() || output.is_null() {
        return 1;
    }
    let r = unsafe { slice::from_raw_parts(rates, 7) };
    match compute_position_size(
        budget,
        price,
        r,
        risk_budget,
        stop_loss_pct,
        volatility_ann,
        target_vol_pct,
        portfolio_value,
    ) {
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

    // Default Indian delivery fee schedule matching config/settings.json.
    const RATES: [f64; 7] = [0.0, 0.0000325, 0.000001, 0.18, 0.001, 0.00015, 15.93];

    fn close(a: f64, b: f64) {
        assert!((a - b).abs() < 1e-8, "{a} != {b}");
    }

    #[test]
    fn buy_and_sell_fee_breakdown() {
        let buy = compute_tx_costs(100.0, 1000.0, &RATES).unwrap();
        close(buy[0], 100_000.0); // turnover
        close(buy[1], 0.0); // brokerage
        close(buy[2], 3.25); // exchange
        close(buy[3], 0.10); // sebi
        close(buy[4], 0.603); // gst
        close(buy[5], 100.0); // stt
        close(buy[6], 15.0); // stamp
        close(buy[7], 118.95); // rounded total

        let sell = compute_tx_costs(-100.0, 1000.0, &RATES).unwrap();
        close(sell[6], 15.93); // DP charge on sell
        close(sell[7], 119.88);
    }

    #[test]
    fn zero_quantity_costs_zero() {
        let out = compute_tx_costs(0.0, 1234.5, &RATES).unwrap();
        assert_eq!(out, [0.0; 8]);
    }

    #[test]
    fn affordability_accounts_for_fees() {
        // 10 shares at 1000 = 10_000 + ~11.90 fees > 10_000 -> affordable = 9
        let out = compute_position_size(10_000.0, 1000.0, &RATES, 0.0, 0.0, 0.0, 0.0, 0.0).unwrap();
        assert_eq!(out[0], 9.0);
        assert_eq!(out[1], 9.0);
        assert_eq!(out[2], 9.0);
        assert!(out[3] <= 10_000.0);
        assert!(out[4] >= 0.0);
        // 10 shares affordable once fees are covered
        let exact = compute_position_size(10_012.0, 1000.0, &RATES, 0.0, 0.0, 0.0, 0.0, 0.0).unwrap();
        assert_eq!(exact[0], 10.0);
    }

    #[test]
    fn risk_and_volatility_caps_bind() {
        // Budget allows 99+ shares, risk cap allows floor(500 / (1000 * 0.10)) = 5,
        // vol cap allows floor((100_000 * 0.02) / (1000 * 0.25)) = 8.
        let out = compute_position_size(
            100_000.0, 1000.0, &RATES, 500.0, 0.10, 0.25, 0.02, 100_000.0,
        )
        .unwrap();
        assert_eq!(out[0], 99.0);
        assert_eq!(out[1], 5.0);
        assert_eq!(out[2], 8.0);
        assert!(out[3] > 5_000.0 && out[3] < 5_010.0);
        close(out[3] + out[4], 100_000.0);
    }

    #[test]
    fn rejects_invalid_portfolio_inputs() {
        assert!(compute_tx_costs(1.5, 100.0, &RATES).is_none()); // fractional share
        assert!(compute_tx_costs(10.0, -5.0, &RATES).is_none());
        assert!(compute_tx_costs(10.0, 100.0, &[f64::NAN; 7]).is_none());
        assert!(compute_position_size(10_000.0, 0.0, &RATES, 0.0, 0.0, 0.0, 0.0, 0.0).is_none());
        assert!(compute_position_size(-1.0, 100.0, &RATES, 0.0, 0.0, 0.0, 0.0, 0.0).is_none());
        assert!(compute_position_size(10_000.0, 100.0, &RATES, 100.0, 1.0, 0.0, 0.0, 0.0).is_none());
        let mut out = [0.0; 8];
        assert_eq!(unsafe { atlas_tx_costs_v1(1.0, 10.0, std::ptr::null(), out.as_mut_ptr()) }, 1);
        assert_eq!(
            unsafe {
                atlas_position_size_v1(10.0, 1.0, std::ptr::null(), 0.0, 0.0, 0.0, 0.0, 0.0, out.as_mut_ptr())
            },
            1
        );
    }
}
