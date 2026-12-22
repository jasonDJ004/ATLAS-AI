//! Deterministic forensic accounting & earnings-quality kernels. No deps, I/O, or network.

/// Piotroski F-Score (0..=9) from current vs prior period fundamentals.
/// `inputs` order (12 floats):
/// 0: roa_cur, 1: roa_prev, 2: ocf_cur, 3: net_income_cur,
/// 4: leverage_cur (LT debt/assets), 5: leverage_prev,
/// 6: current_ratio_cur, 7: current_ratio_prev,
/// 8: shares_cur, 9: shares_prev,
/// 10: gross_margin_cur, 11: gross_margin_prev,
/// 12: asset_turnover_cur, 13: asset_turnover_prev.
fn piotroski(inp: &[f64; 14]) -> Option<[f64; 4]> {
    if inp.iter().any(|x| !x.is_finite()) {
        return None;
    }
    let profitability = (inp[0] > 0.0) as i32
        + (inp[2] > 0.0) as i32
        + (inp[0] > inp[1]) as i32
        + (inp[2] > inp[3]) as i32;
    let leverage = (inp[4] < inp[5]) as i32
        + (inp[6] > inp[7]) as i32
        + (inp[8] <= inp[9]) as i32;
    let efficiency = (inp[10] > inp[11]) as i32 + (inp[12] > inp[13]) as i32;
    let total = profitability + leverage + efficiency;
    Some([
        total as f64,
        profitability as f64,
        leverage as f64,
        efficiency as f64,
    ])
}

/// Altman Z-Score (manufacturing/non-financial):
/// Z = 1.2*X1 + 1.4*X2 + 3.3*X3 + 0.6*X4 + 1.0*X5
/// Zone code: 0.0 = Distress (<1.81), 1.0 = Grey (1.81..2.99), 2.0 = Safe (>2.99).
fn altman_z(
    working_capital: f64,
    retained_earnings: f64,
    ebit: f64,
    market_cap: f64,
    revenue: f64,
    total_assets: f64,
    total_liabilities: f64,
) -> Option<[f64; 2]> {
    if [
        working_capital,
        retained_earnings,
        ebit,
        market_cap,
        revenue,
        total_assets,
        total_liabilities,
    ]
    .iter()
    .any(|x| !x.is_finite())
        || total_assets <= 0.0
        || total_liabilities <= 0.0
    {
        return None;
    }
    let z = 1.2 * (working_capital / total_assets)
        + 1.4 * (retained_earnings / total_assets)
        + 3.3 * (ebit / total_assets)
        + 0.6 * (market_cap / total_liabilities)
        + 1.0 * (revenue / total_assets);
    if !z.is_finite() {
        return None;
    }
    let zone = if z < 1.81 {
        0.0
    } else if z <= 2.99 {
        1.0
    } else {
        2.0
    };
    Some([z, zone])
}

/// Beneish M-Score from 8 classic ratios:
/// `[dsri, gmi, aqi, sgi, depi, sgai, lvgi, tata]`.
/// Output: `[m_score, flag]` where `flag == 1.0` if `m_score > -1.78`.
fn beneish_m(r: &[f64; 8]) -> Option<[f64; 2]> {
    if r.iter().any(|x| !x.is_finite()) {
        return None;
    }
    let m = -4.84
        + 0.92 * r[0]
        + 0.528 * r[1]
        + 0.404 * r[2]
        + 0.892 * r[3]
        + 0.115 * r[4]
        - 0.172 * r[5]
        + 4.679 * r[7]
        - 0.327 * r[6];
    if !m.is_finite() {
        return None;
    }
    Some([m, (m > -1.78) as i32 as f64])
}

/// # Safety
/// `input` must point to 14 readable f64 values; `output` must point to 4 writable f64 values
/// `[total, profitability, leverage_liquidity, efficiency]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_piotroski_v1(input: *const f64, output: *mut f64) -> i32 {
    if input.is_null() || output.is_null() {
        return 1;
    }
    let slice = unsafe { std::slice::from_raw_parts(input, 14) };
    let arr: [f64; 14] = slice.try_into().unwrap();
    match piotroski(&arr) {
        Some(res) => {
            unsafe { std::ptr::copy_nonoverlapping(res.as_ptr(), output, res.len()) };
            0
        }
        None => 2,
    }
}

/// # Safety
/// `output` must point to 2 writable f64 values `[z_score, zone_code]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_altman_z_v1(
    working_capital: f64,
    retained_earnings: f64,
    ebit: f64,
    market_cap: f64,
    revenue: f64,
    total_assets: f64,
    total_liabilities: f64,
    output: *mut f64,
) -> i32 {
    if output.is_null() {
        return 1;
    }
    match altman_z(
        working_capital,
        retained_earnings,
        ebit,
        market_cap,
        revenue,
        total_assets,
        total_liabilities,
    ) {
        Some(res) => {
            unsafe { std::ptr::copy_nonoverlapping(res.as_ptr(), output, res.len()) };
            0
        }
        None => 2,
    }
}

/// # Safety
/// `ratios` must point to 8 readable f64 values; `output` must point to 2 writable f64 values
/// `[m_score, flag_gt_minus_1_78]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_beneish_m_v1(ratios: *const f64, output: *mut f64) -> i32 {
    if ratios.is_null() || output.is_null() {
        return 1;
    }
    let slice = unsafe { std::slice::from_raw_parts(ratios, 8) };
    let arr: [f64; 8] = slice.try_into().unwrap();
    match beneish_m(&arr) {
        Some(res) => {
            unsafe { std::ptr::copy_nonoverlapping(res.as_ptr(), output, res.len()) };
            0
        }
        None => 2,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn piotroski_full_and_weak() {
        let strong = [0.12, 0.08, 150.0, 100.0, 0.1, 0.2, 2.5, 2.0, 100.0, 100.0, 0.45, 0.40, 1.3, 1.1];
        assert_eq!(piotroski(&strong).unwrap(), [9.0, 4.0, 3.0, 2.0]);
        let weak = [-0.05, 0.01, -10.0, 5.0, 0.5, 0.4, 0.8, 1.1, 120.0, 100.0, 0.20, 0.25, 0.7, 0.9];
        assert_eq!(piotroski(&weak).unwrap(), [0.0, 0.0, 0.0, 0.0]);
    }

    #[test]
    fn altman_zones() {
        let safe = altman_z(300.0, 400.0, 200.0, 1500.0, 1200.0, 1000.0, 300.0).unwrap();
        assert_eq!(safe[1], 2.0);
        let distress = altman_z(-100.0, -50.0, 10.0, 100.0, 200.0, 1000.0, 900.0).unwrap();
        assert_eq!(distress[1], 0.0);
        assert!(altman_z(1.0, 1.0, 1.0, 1.0, 1.0, 0.0, 1.0).is_none());
    }

    #[test]
    fn beneish_flagging() {
        let clean = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, -0.02];
        let res_clean = beneish_m(&clean).unwrap();
        assert_eq!(res_clean[1], 0.0);
        let aggressive = [1.6, 1.3, 1.4, 1.8, 1.1, 0.9, 1.2, 0.15];
        let res_bad = beneish_m(&aggressive).unwrap();
        assert_eq!(res_bad[1], 1.0);
        assert!(beneish_m(&[f64::NAN; 8]).is_none());
    }
}
