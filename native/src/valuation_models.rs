//! Deterministic DCF, Reverse-DCF, and DDM valuation models. No deps, I/O, or network.

fn compute_dcf(
    fcf0: f64,
    growth: f64,
    terminal_growth: f64,
    wacc: f64,
    years: usize,
    net_debt: f64,
    shares: f64,
) -> Option<[f64; 5]> {
    if !fcf0.is_finite()
        || !growth.is_finite()
        || !terminal_growth.is_finite()
        || !wacc.is_finite()
        || !net_debt.is_finite()
        || !shares.is_finite()
        || fcf0 <= 0.0
        || shares <= 0.0
        || !(1..=20).contains(&years)
        || wacc <= 0.0
        || wacc >= 1.0
        || terminal_growth <= -0.2
        || terminal_growth >= wacc
        || growth <= -0.95
        || growth >= 5.0
    {
        return None;
    }
    let mut pv_stage = 0.0;
    let mut fcf = fcf0;
    let mut disc = 1.0;
    for _ in 0..years {
        fcf *= 1.0 + growth;
        disc *= 1.0 + wacc;
        pv_stage += fcf / disc;
    }
    let terminal_value = fcf * (1.0 + terminal_growth) / (wacc - terminal_growth);
    let pv_terminal = terminal_value / disc;
    let ev = pv_stage + pv_terminal;
    let equity = ev - net_debt;
    let per_share = equity / shares;
    let out = [pv_stage, pv_terminal, ev, equity, per_share];
    out.iter().all(|v| v.is_finite()).then_some(out)
}

fn solve_reverse_dcf(
    price: f64,
    fcf0: f64,
    terminal_growth: f64,
    wacc: f64,
    years: usize,
    net_debt: f64,
    shares: f64,
) -> Option<f64> {
    if !price.is_finite() || price <= 0.0 {
        return None;
    }
    let mut lo = -0.35_f64;
    let mut hi = 0.80_f64;
    let v_lo = compute_dcf(fcf0, lo, terminal_growth, wacc, years, net_debt, shares)?[4];
    let v_hi = compute_dcf(fcf0, hi, terminal_growth, wacc, years, net_debt, shares)?[4];
    if price < v_lo || price > v_hi {
        return None;
    }
    for _ in 0..80 {
        let mid = 0.5 * (lo + hi);
        let v_mid = compute_dcf(fcf0, mid, terminal_growth, wacc, years, net_debt, shares)?[4];
        if (v_mid - price).abs() <= 1e-8 * price.max(1.0) {
            return Some(mid);
        }
        if v_mid < price {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    Some(0.5 * (lo + hi))
}

fn compute_ddm(dps0: f64, growth: f64, terminal_growth: f64, coe: f64, years: usize) -> Option<f64> {
    if !dps0.is_finite()
        || !growth.is_finite()
        || !terminal_growth.is_finite()
        || !coe.is_finite()
        || dps0 <= 0.0
        || !(0..=20).contains(&years)
        || coe <= 0.0
        || coe >= 1.0
        || terminal_growth >= coe
        || terminal_growth <= -0.2
        || growth <= -0.95
        || growth >= 3.0
    {
        return None;
    }
    if years == 0 {
        let val = dps0 * (1.0 + terminal_growth) / (coe - terminal_growth);
        return val.is_finite().then_some(val);
    }
    let mut pv = 0.0;
    let mut div = dps0;
    let mut disc = 1.0;
    for _ in 0..years {
        div *= 1.0 + growth;
        disc *= 1.0 + coe;
        pv += div / disc;
    }
    let term = div * (1.0 + terminal_growth) / (coe - terminal_growth);
    let total = pv + term / disc;
    total.is_finite().then_some(total)
}

/// # Safety
/// `output` must point to a writable array of 5 f64 values:
/// `[pv_stage, pv_terminal, enterprise_value, equity_value, per_share_value]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_dcf_v1(
    fcf0: f64,
    growth: f64,
    terminal_growth: f64,
    wacc: f64,
    years: usize,
    net_debt: f64,
    shares: f64,
    output: *mut f64,
) -> i32 {
    if output.is_null() {
        return 1;
    }
    match compute_dcf(fcf0, growth, terminal_growth, wacc, years, net_debt, shares) {
        Some(res) => {
            unsafe { std::ptr::copy_nonoverlapping(res.as_ptr(), output, res.len()) };
            0
        }
        None => 2,
    }
}

/// # Safety
/// `output` must point to a writable single f64 receiving implied FCF growth rate.
#[no_mangle]
pub unsafe extern "C" fn atlas_reverse_dcf_v1(
    price: f64,
    fcf0: f64,
    terminal_growth: f64,
    wacc: f64,
    years: usize,
    net_debt: f64,
    shares: f64,
    output: *mut f64,
) -> i32 {
    if output.is_null() {
        return 1;
    }
    match solve_reverse_dcf(price, fcf0, terminal_growth, wacc, years, net_debt, shares) {
        Some(g) => {
            unsafe { *output = g };
            0
        }
        None => 2,
    }
}

/// # Safety
/// `output` must point to a writable single f64 receiving intrinsic value per share.
#[no_mangle]
pub unsafe extern "C" fn atlas_ddm_v1(
    dps0: f64,
    growth: f64,
    terminal_growth: f64,
    coe: f64,
    years: usize,
    output: *mut f64,
) -> i32 {
    if output.is_null() {
        return 1;
    }
    match compute_ddm(dps0, growth, terminal_growth, coe, years) {
        Some(val) => {
            unsafe { *output = val };
            0
        }
        None => 2,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dcf_and_reverse_roundtrip() {
        let dcf = compute_dcf(100.0, 0.14, 0.04, 0.12, 5, 200.0, 10.0).unwrap();
        assert!(dcf[4] > 0.0);
        let implied = solve_reverse_dcf(dcf[4], 100.0, 0.04, 0.12, 5, 200.0, 10.0).unwrap();
        assert!((implied - 0.14).abs() < 1e-6);
    }

    #[test]
    fn dcf_rejects_invalid_rates() {
        assert!(compute_dcf(100.0, 0.10, 0.12, 0.10, 5, 0.0, 10.0).is_none());
        assert!(compute_dcf(-5.0, 0.10, 0.04, 0.12, 5, 0.0, 10.0).is_none());
        assert!(compute_dcf(100.0, 0.10, 0.04, 0.12, 0, 0.0, 10.0).is_none());
        assert!(compute_dcf(100.0, 0.10, 0.04, 0.12, 5, 0.0, 0.0).is_none());
    }

    #[test]
    fn ddm_gordon_and_two_stage() {
        let gordon = compute_ddm(10.0, 0.0, 0.05, 0.10, 0).unwrap();
        assert!((gordon - 210.0).abs() < 1e-9);
        let two_stage = compute_ddm(10.0, 0.12, 0.05, 0.11, 5).unwrap();
        assert!(two_stage > gordon * 0.8);
        assert!(compute_ddm(10.0, 0.10, 0.12, 0.11, 5).is_none());
    }
}
