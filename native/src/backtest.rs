//! Point-in-time walk-forward backtester with Indian equity fee & slippage realism.
//! Zero external deps, no file I/O, no network.

/// Simulates a single-asset or portfolio daily strategy:
/// - `returns[i]` is the realized simple return on bar `i`.
/// - `positions[i]` is the target exposure in `[0.0, 1.0]` decided *before* bar `i` (no look-ahead).
/// - `cost_bps` is one-way transaction cost + slippage in basis points (e.g., 15 bps for delivery + STT).
///
/// Output (9 doubles):
/// `[final_equity, total_return, cagr, ann_vol, sharpe, sortino, max_drawdown, win_rate, turnover]`
fn run_backtest(
    returns: &[f64],
    positions: &[f64],
    initial_capital: f64,
    cost_bps: f64,
    rf_annual: f64,
) -> Option<[f64; 9]> {
    let n = returns.len();
    if n < 2
        || positions.len() != n
        || !initial_capital.is_finite()
        || initial_capital <= 0.0
        || !cost_bps.is_finite()
        || cost_bps < 0.0
        || cost_bps > 1000.0
        || !rf_annual.is_finite()
    {
        return None;
    }
    let cost_rate = cost_bps * 1e-4;
    let rf_daily = rf_annual / 252.0;

    let mut equity = initial_capital;
    let mut peak = initial_capital;
    let mut max_dd = 0.0_f64;
    let mut prev_pos = 0.0_f64;
    let mut turnover = 0.0_f64;
    let mut active_bars = 0usize;
    let mut wins = 0usize;

    let mut sum_r = 0.0;
    let mut sum_ex = 0.0;
    let mut sum_sq = 0.0;
    let mut sum_down_sq = 0.0;

    for i in 0..n {
        let r = returns[i];
        let p = positions[i];
        if !r.is_finite() || r <= -1.0 || !p.is_finite() || !(0.0..=1.0).contains(&p) {
            return None;
        }
        let delta_pos = (p - prev_pos).abs();
        turnover += delta_pos;
        let fee = delta_pos * cost_rate;
        let net_r = p * r - fee;
        if net_r <= -1.0 {
            equity = 0.0;
            max_dd = -1.0;
            break;
        }
        equity *= 1.0 + net_r;
        if equity > peak {
            peak = equity;
        }
        let dd = equity / peak - 1.0;
        if dd < max_dd {
            max_dd = dd;
        }
        if p > 0.0 {
            active_bars += 1;
            if net_r > 0.0 {
                wins += 1;
            }
        }
        sum_r += net_r;
        let ex = net_r - rf_daily;
        sum_ex += ex;
        sum_sq += net_r * net_r;
        if ex < 0.0 {
            sum_down_sq += ex * ex;
        }
        prev_pos = p;
    }

    let nf = n as f64;
    let total_return = equity / initial_capital - 1.0;
    let years = nf / 252.0;
    let cagr = if equity > 0.0 {
        (equity / initial_capital).powf(1.0 / years) - 1.0
    } else {
        -1.0
    };
    let mean_r = sum_r / nf;
    let var_r = ((sum_sq - nf * mean_r * mean_r) / (nf - 1.0)).max(0.0);
    let ann_vol = var_r.sqrt() * 252.0_f64.sqrt();
    let mean_ex = sum_ex / nf;
    let sharpe = if var_r > 0.0 {
        mean_ex / var_r.sqrt() * 252.0_f64.sqrt()
    } else {
        0.0
    };
    let down_dev = (sum_down_sq / nf).sqrt();
    let sortino = if down_dev > 0.0 {
        mean_ex / down_dev * 252.0_f64.sqrt()
    } else {
        0.0
    };
    let win_rate = if active_bars > 0 {
        wins as f64 / active_bars as f64
    } else {
        0.0
    };

    let out = [
        equity,
        total_return,
        cagr,
        ann_vol,
        sharpe,
        sortino,
        max_dd,
        win_rate,
        turnover,
    ];
    out.iter().all(|v| v.is_finite()).then_some(out)
}

/// # Safety
/// `returns` and `positions` must each point to `len` readable f64 values.
/// `output` must point to 9 writable f64 values.
#[no_mangle]
pub unsafe extern "C" fn atlas_backtest_v1(
    returns: *const f64,
    positions: *const f64,
    len: usize,
    initial_capital: f64,
    cost_bps: f64,
    rf_annual: f64,
    output: *mut f64,
) -> i32 {
    if returns.is_null() || positions.is_null() || output.is_null() || !(2..=500_000).contains(&len) {
        return 1;
    }
    let r = unsafe { std::slice::from_raw_parts(returns, len) };
    let p = unsafe { std::slice::from_raw_parts(positions, len) };
    match run_backtest(r, p, initial_capital, cost_bps, rf_annual) {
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
    fn flat_cash_preserves_capital() {
        let r = [0.02, -0.03, 0.01, -0.02];
        let p = [0.0, 0.0, 0.0, 0.0];
        let out = run_backtest(&r, &p, 100_000.0, 15.0, 0.0).unwrap();
        assert!((out[0] - 100_000.0).abs() < 1e-9);
        assert_eq!(out[1], 0.0);
        assert_eq!(out[6], 0.0);
        assert_eq!(out[8], 0.0);
    }

    #[test]
    fn charges_turnover_costs_and_tracks_drawdown() {
        let r = [0.05, -0.10, 0.04, 0.02];
        let p = [1.0, 1.0, 1.0, 0.0];
        let zero_cost = run_backtest(&r, &p, 100.0, 0.0, 0.0).unwrap();
        let with_cost = run_backtest(&r, &p, 100.0, 20.0, 0.0).unwrap();
        assert!(with_cost[0] < zero_cost[0]);
        assert!((with_cost[8] - 2.0).abs() < 1e-12); // enter + exit
        assert!(with_cost[6] < -0.09);
    }

    #[test]
    fn rejects_invalid_inputs() {
        assert!(run_backtest(&[0.01], &[1.0], 100.0, 0.0, 0.0).is_none());
        assert!(run_backtest(&[0.01, f64::NAN], &[1.0, 1.0], 100.0, 0.0, 0.0).is_none());
        assert!(run_backtest(&[0.01, 0.02], &[1.5, 0.0], 100.0, 0.0, 0.0).is_none());
    }
}
