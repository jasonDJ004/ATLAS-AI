//! End-of-session technical indicators matching engine/technical_analysis.py.

use std::slice;

const MAX_BARS: usize = 100_000;
const LEVEL_WINDOW: usize = 20;

fn sma_last(values: &[f64], n: usize) -> f64 {
    if values.len() < n {
        return f64::NAN;
    }
    let slice = &values[values.len() - n..];
    slice.iter().sum::<f64>() / n as f64
}

fn std_ddof0_last(values: &[f64], n: usize, mean: f64) -> f64 {
    if values.len() < n || !mean.is_finite() {
        return f64::NAN;
    }
    let slice = &values[values.len() - n..];
    let var = slice.iter().map(|&x| (x - mean) * (x - mean)).sum::<f64>() / n as f64;
    var.sqrt()
}

/// Wilder RSI(n) with arithmetic seed on delta[1..=n], matching pandas implementation.
fn rsi_last(close: &[f64], n: usize) -> f64 {
    if close.len() <= n {
        return f64::NAN;
    }
    let nf = n as f64;
    let alpha = 1.0 / nf;
    let mut up = 0.0;
    let mut down = 0.0;
    for i in 1..=n {
        let d = close[i] - close[i - 1];
        if d > 0.0 {
            up += d;
        } else {
            down -= d;
        }
    }
    up /= nf;
    down /= nf;
    for i in (n + 1)..close.len() {
        let d = close[i] - close[i - 1];
        let gain = if d > 0.0 { d } else { 0.0 };
        let loss = if d < 0.0 { -d } else { 0.0 };
        up = alpha * gain + (1.0 - alpha) * up;
        down = alpha * loss + (1.0 - alpha) * down;
    }
    let total = up + down;
    if total == 0.0 {
        50.0
    } else {
        100.0 * up / total
    }
}

/// Matches pandas `s.ewm(span=n, min_periods=n, adjust=False).mean()` for last bar
/// and computes MACD(12, 26), Signal(9), Histogram in a single pass.
fn macd_last(close: &[f64]) -> (f64, f64, f64) {
    let n = close.len();
    if n < 26 {
        return (f64::NAN, f64::NAN, f64::NAN);
    }
    let a12 = 2.0 / 13.0;
    let a26 = 2.0 / 27.0;
    let a9 = 2.0 / 10.0;

    let mut e12 = close[0];
    let mut e26 = close[0];
    let mut sig = 0.0;
    let mut macd = f64::NAN;
    let mut valid_macd_count = 0usize;

    for (i, &c) in close.iter().enumerate().skip(1) {
        e12 = a12 * c + (1.0 - a12) * e12;
        e26 = a26 * c + (1.0 - a26) * e26;
        if i >= 25 {
            macd = e12 - e26;
            if valid_macd_count == 0 {
                sig = macd;
            } else {
                sig = a9 * macd + (1.0 - a9) * sig;
            }
            valid_macd_count += 1;
        }
    }
    if valid_macd_count < 9 {
        (macd, f64::NAN, f64::NAN)
    } else {
        (macd, sig, macd - sig)
    }
}

/// Wilder ATR(14) matching `_wilder(tr, 14)` where `tr[0] = high[0] - low[0]`.
fn atr14_last(close: &[f64], high: &[f64], low: &[f64]) -> f64 {
    let n = close.len();
    if n < 14 {
        return f64::NAN;
    }
    let tr_at = |i: usize| -> f64 {
        let hl = high[i] - low[i];
        if i == 0 {
            hl
        } else {
            let hc = (high[i] - close[i - 1]).abs();
            let lc = (low[i] - close[i - 1]).abs();
            hl.max(hc).max(lc)
        }
    };
    let mut seed = 0.0;
    for i in 0..14 {
        seed += tr_at(i);
    }
    seed /= 14.0;
    for i in 14..n {
        seed += (tr_at(i) - seed) / 14.0;
    }
    seed
}

/// Prior 20-bar support/resistance strictly excluding the latest bar.
fn prior_levels_last(high: &[f64], low: &[f64]) -> (f64, f64) {
    let n = high.len();
    if n < LEVEL_WINDOW + 1 {
        return (f64::NAN, f64::NAN);
    }
    let start = n - 1 - LEVEL_WINDOW;
    let end = n - 1;
    let mut sup = f64::INFINITY;
    let mut res = f64::NEG_INFINITY;
    for i in start..end {
        if low[i] < sup {
            sup = low[i];
        }
        if high[i] > res {
            res = high[i];
        }
    }
    (sup, res)
}

fn max_drawdown_close(close: &[f64]) -> f64 {
    let mut peak = close[0];
    let mut dd = 0.0_f64;
    for &c in close.iter().skip(1) {
        if c > peak {
            peak = c;
        }
        let cur = c / peak - 1.0;
        if cur < dd {
            dd = cur;
        }
    }
    dd
}

fn compute_technical(
    close: &[f64],
    high: Option<&[f64]>,
    low: Option<&[f64]>,
) -> Option<[f64; 13]> {
    if close.is_empty() || close.iter().any(|&c| !c.is_finite() || c <= 0.0) {
        return None;
    }
    let (atr14, support, resistance) = match (high, low) {
        (Some(hi), Some(lo)) => {
            if hi.len() != close.len() || lo.len() != close.len() {
                return None;
            }
            for i in 0..close.len() {
                if !hi[i].is_finite()
                    || !lo[i].is_finite()
                    || lo[i] <= 0.0
                    || hi[i] < close[i]
                    || lo[i] > close[i]
                {
                    return None;
                }
            }
            let (s, r) = prior_levels_last(hi, lo);
            (atr14_last(close, hi, lo), s, r)
        }
        (None, None) => (f64::NAN, f64::NAN, f64::NAN),
        _ => return None,
    };

    let sma20 = sma_last(close, 20);
    let sma50 = sma_last(close, 50);
    let sma200 = sma_last(close, 200);
    let rsi14 = rsi_last(close, 14);
    let (macd, signal, histogram) = macd_last(close);
    let spread = 2.0 * std_ddof0_last(close, 20, sma20);
    let lower = sma20 - spread;
    let upper = sma20 + spread;
    let mdd = max_drawdown_close(close);

    Some([
        sma20, sma50, sma200, rsi14, macd, signal, histogram, lower, upper, atr14, support,
        resistance, mdd,
    ])
}

/// # Safety
/// Caller supplies:
/// - `close`: aligned array of `len` strictly positive finite doubles
/// - `high`, `low`: either both null or both aligned arrays of `len` doubles
/// - `output`: exclusive writable array of 13 doubles
///
/// Output layout (`NaN` where window is incomplete or OHLC unavailable):
/// `[sma20, sma50, sma200, rsi14, macd, signal, histogram, lower, upper, atr14, support, resistance, max_drawdown]`
#[no_mangle]
pub unsafe extern "C" fn atlas_technical_v1(
    close: *const f64,
    high: *const f64,
    low: *const f64,
    len: usize,
    output: *mut f64,
) -> i32 {
    if close.is_null()
        || output.is_null()
        || !(1..=MAX_BARS).contains(&len)
        || (high.is_null() != low.is_null())
    {
        return 1;
    }
    let c = unsafe { slice::from_raw_parts(close, len) };
    let h = if high.is_null() {
        None
    } else {
        Some(unsafe { slice::from_raw_parts(high, len) })
    };
    let l = if low.is_null() {
        None
    } else {
        Some(unsafe { slice::from_raw_parts(low, len) })
    };
    match compute_technical(c, h, l) {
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
    fn prior_levels_exclude_latest_bar() {
        let mut close = vec![100.0; 21];
        let mut high = vec![105.0; 21];
        let mut low = vec![95.0; 21];
        // Make latest bar an extreme breakout — must NOT affect prior 20-bar range.
        close[20] = 150.0;
        high[20] = 200.0;
        low[20] = 10.0;
        let out = compute_technical(&close, Some(&high), Some(&low)).unwrap();
        assert_eq!(out[10], 95.0);
        assert_eq!(out[11], 105.0);
    }

    #[test]
    fn fewer_than_21_bars_gives_nan_levels() {
        let close = vec![100.0; 20];
        let high = vec![101.0; 20];
        let low = vec![99.0; 20];
        let out = compute_technical(&close, Some(&high), Some(&low)).unwrap();
        assert!(out[10].is_nan());
        assert!(out[11].is_nan());
        assert_eq!(out[0], 100.0); // sma20 valid
        assert!(out[1].is_nan()); // sma50 NaN
        assert_eq!(out[3], 50.0); // flat rsi14 == 50
        assert!((out[9] - 2.0).abs() < 1e-12); // flat atr14 == 2.0
    }

    #[test]
    fn monotonically_rising_rsi_is_100() {
        let close: Vec<f64> = (1..=40).map(|x| x as f64 * 10.0).collect();
        let out = compute_technical(&close, None, None).unwrap();
        assert!((out[3] - 100.0).abs() < 1e-12);
        assert!(out[4].is_finite()); // macd valid at len 40
        assert!(out[5].is_finite()); // signal valid at len >= 34
        assert!((out[6] - (out[4] - out[5])).abs() < 1e-12);
        assert_eq!(out[12], 0.0); // no drawdown
    }

    #[test]
    fn drawdown_exact_peak_to_trough() {
        let close = [100.0, 200.0, 100.0, 150.0];
        let out = compute_technical(&close, None, None).unwrap();
        assert!((out[12] + 0.5).abs() < 1e-12);
    }

    #[test]
    fn rejects_inconsistent_ohlc_and_null_mismatch() {
        let mut out = [0.0; 13];
        assert_eq!(
            unsafe {
                atlas_technical_v1(
                    [10.0].as_ptr(),
                    [11.0].as_ptr(),
                    std::ptr::null(),
                    1,
                    out.as_mut_ptr(),
                )
            },
            1
        );
        // high < close
        assert!(compute_technical(&[10.0], Some(&[9.0]), Some(&[8.0])).is_none());
        // low > close
        assert!(compute_technical(&[10.0], Some(&[12.0]), Some(&[11.0])).is_none());
        // non-positive close
        assert!(compute_technical(&[0.0], None, None).is_none());
        assert!(compute_technical(&[f64::NAN], None, None).is_none());
    }
}
