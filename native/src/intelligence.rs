//! Aligned daily fractional price returns: stock, sector, Nifty 50.
use std::slice;

#[no_mangle]
pub extern "C" fn atlas_ownership_v1(current: f64, previous: f64) -> f64 {
    if [current, previous]
        .iter()
        .all(|x| (0.0..=100.0).contains(x))
    {
        current - previous
    } else {
        f64::NAN
    }
}

fn path(rows: &[[f64; 3]]) -> ([f64; 3], f64) {
    let mut value = [1.0; 3];
    let mut peak = 1.0_f64;
    let mut drawdown = 0.0_f64;
    for row in rows {
        for j in 0..3 {
            value[j] *= 1.0 + row[j];
        }
        peak = peak.max(value[0]);
        drawdown = drawdown.max(1.0 - value[0] / peak);
    }
    (value.map(|x| x - 1.0), drawdown)
}

fn metrics(rows: &[[f64; 3]], out: &mut [f64]) {
    let (returns, dd) = path(rows);
    out[..3].copy_from_slice(&returns);
    out[3] = dd;
    let n = rows.len() as f64;
    let mean = |i: usize| rows.iter().map(|r| r[i]).sum::<f64>() / n;
    let (x, y) = (mean(0), mean(1));
    let mut xx = 0.;
    let mut xy = 0.;
    let mut yy = 0.;
    for r in rows {
        xx += (r[0] - x).powi(2);
        xy += (r[0] - x) * (r[1] - y);
        yy += (r[1] - y).powi(2);
    }
    out[4] = if n > 1. {
        (252. * xx / (n - 1.)).sqrt()
    } else {
        f64::NAN
    };
    out[5] = if yy > 1e-20 { xy / yy } else { f64::NAN };
}

// Condition on the first session or the preceding 20-session market trend.
// Only complete contiguous windows enter the empirical distribution.
fn simulate(rows: &[[f64; 3]], h: usize, case: u32, out: &mut [f64]) {
    let mut samples = Vec::new();
    for (i, window) in rows.windows(h).enumerate() {
        let hit = match case {
            1 => window[0][2] > 0.,
            2 => window[0][2] < 0.,
            3 | 4 if i >= 20 => {
                let trend = path(&rows[i - 20..i]).0[2];
                if case == 3 {
                    trend >= 0.05
                } else {
                    trend <= -0.05
                }
            }
            5 => window[0][1] <= -0.03,
            _ => false,
        };
        if hit {
            samples.push(path(window));
        }
    }
    out[0] = samples.len() as f64;
    if samples.len() < 10 {
        return;
    }
    const RUNS: usize = 10000;
    let mut seed = 0x12345678abcdef_u64;
    let mut returns = Vec::with_capacity(RUNS);
    let mut worst = 0.0_f64;
    let mut losses = 0;
    for _ in 0..RUNS {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        let (r, dd) = samples[(seed >> 32) as usize % samples.len()];
        returns.push(r[0]);
        worst = worst.max(dd);
        losses += usize::from(r[0] < 0.);
    }
    returns.sort_unstable_by(f64::total_cmp);
    out[1..].copy_from_slice(&[
        returns[499],
        returns[4999],
        returns[9499],
        losses as f64 / RUNS as f64,
        worst,
    ]);
}

/// # Safety
/// Caller provides n contiguous triples and six exclusive writable doubles.
/// Case 0 computes trailing metrics. Cases 1..5 bootstrap historical windows.
#[no_mangle]
pub unsafe extern "C" fn atlas_history_v1(
    data: *const [f64; 3],
    n: usize,
    h: usize,
    case: u32,
    output: *mut f64,
) -> i32 {
    if data.is_null()
        || output.is_null()
        || !(1..=50000).contains(&n)
        || !(1..=n.min(252)).contains(&h)
        || case > 5
    {
        return 1;
    }
    let rows = unsafe { slice::from_raw_parts(data, n) };
    if rows.iter().flatten().any(|&x| !x.is_finite() || x <= -1.) {
        return 2;
    }
    let out = unsafe { slice::from_raw_parts_mut(output, 6) };
    out.fill(0.);
    if case == 0 {
        metrics(&rows[n - h..], out);
    } else {
        simulate(rows, h, case, out);
    }
    if out
        .iter()
        .enumerate()
        .any(|(i, v)| !v.is_finite() && !(case == 0 && i >= 4 && v.is_nan()))
    {
        return 3;
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn compound_and_beta() {
        let mut out = [0.; 6];
        metrics(&[[0.2, 0.1, 0.], [-0.2, -0.1, 0.]], &mut out);
        assert!((out[0] + 0.04).abs() < 1e-10 && (out[3] - 0.2).abs() < 1e-10);
        assert_eq!(out[5], 2.);
        assert_eq!(atlas_ownership_v1(2., 4.), -2.);
        assert!(atlas_ownership_v1(101., 0.).is_nan());
    }
    #[test]
    fn only_complete_paths() {
        let mut out = [0.; 6];
        simulate(&[[-0.1, -0.04, -0.02]; 14], 5, 5, &mut out);
        assert_eq!(out[0], 10.);
        assert_eq!(out[4], 1.);
        assert!((out[5] - (1. - 0.9_f64.powi(5))).abs() < 1e-10);
    }
}
