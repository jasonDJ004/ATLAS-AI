//! Robust location and dispersion statistics for peer valuation comparison.

use std::cmp::Ordering;
use std::slice;

const MAX_VALUES: usize = 1_000_000;

fn quantile_in_place(values: &mut [f64], q: f64, start: &mut usize) -> f64 {
    let rank = (values.len() as f64 - 1.0) * q;
    let lo_idx = rank.floor() as usize;
    let hi_idx = rank.ceil() as usize;
    if lo_idx >= *start {
        values[*start..].select_nth_unstable_by(lo_idx - *start, |a, b| {
            a.partial_cmp(b).unwrap_or(Ordering::Equal)
        });
        *start = lo_idx + 1;
    }
    let lo = values[lo_idx];
    if hi_idx >= *start {
        values[*start..].select_nth_unstable_by(hi_idx - *start, |a, b| {
            a.partial_cmp(b).unwrap_or(Ordering::Equal)
        });
        *start = hi_idx + 1;
    }
    let hi = values[hi_idx];
    lo + (hi - lo) * rank.fract()
}

fn robust_stats(values: &mut [f64]) -> Option<[f64; 7]> {
    if values.is_empty() || values.iter().any(|x| !x.is_finite()) {
        return None;
    }
    let n = values.len();
    let nf = n as f64;

    // Compensated mean.
    let mut sum = 0.0;
    let mut corr = 0.0;
    for &x in values.iter() {
        let y = x - corr;
        let t = sum + y;
        corr = (t - sum) - y;
        sum = t;
    }
    let mean = sum / nf;
    if !mean.is_finite() {
        return None;
    }

    let sample_std = if n > 1 {
        let mut ss = 0.0;
        for &x in values.iter() {
            let d = x - mean;
            ss += d * d;
        }
        (ss / (nf - 1.0)).sqrt()
    } else {
        0.0
    };

    let mut start = 0;
    let p25 = quantile_in_place(values, 0.25, &mut start);
    let med = quantile_in_place(values, 0.50, &mut start);
    let p75 = quantile_in_place(values, 0.75, &mut start);
    let iqr = p75 - p25;

    // Median absolute deviation (MAD) reuses the slice in place.
    for x in values.iter_mut() {
        *x = (*x - med).abs();
    }
    let mut mad_start = 0;
    let mad = quantile_in_place(values, 0.50, &mut mad_start);

    let out = [med, mad, p25, p75, iqr, mean, sample_std];
    out.iter().all(|x| x.is_finite()).then_some(out)
}

/// # Safety
/// Caller supplies `values` (exclusive aligned writable array of `len` doubles,
/// overwritten in place) and `output` (separate exclusive writable array of 7 doubles).
///
/// Output layout: `[median, mad, p25, p75, iqr, mean, sample_std]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_robust_stats_v1(
    values: *mut f64,
    len: usize,
    output: *mut f64,
) -> i32 {
    if values.is_null() || output.is_null() || !(1..=MAX_VALUES).contains(&len) {
        return 1;
    }
    let data = unsafe { slice::from_raw_parts_mut(values, len) };
    match robust_stats(data) {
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
    fn peer_median_and_mad_with_outlier() {
        let mut data = [10.0, 12.0, 11.0, 13.0, 100.0];
        let out = robust_stats(&mut data).unwrap();
        assert!((out[0] - 12.0).abs() < 1e-12); // median unaffected by outlier
        assert!((out[1] - 1.0).abs() < 1e-12); // MAD of |[-2, -1, 0, 1, 88]| = 1
        assert!((out[2] - 11.0).abs() < 1e-12); // p25
        assert!((out[3] - 13.0).abs() < 1e-12); // p75
        assert!((out[4] - 2.0).abs() < 1e-12); // iqr
        assert!((out[5] - 29.2).abs() < 1e-12); // mean
        assert!(out[6] > 39.0);
    }

    #[test]
    fn single_and_reject_invalid() {
        let out = robust_stats(&mut [42.0]).unwrap();
        assert_eq!(out, [42.0, 0.0, 42.0, 42.0, 0.0, 42.0, 0.0]);
        assert!(robust_stats(&mut []).is_none());
        assert!(robust_stats(&mut [f64::NAN]).is_none());
        assert!(robust_stats(&mut [f64::INFINITY]).is_none());
    }
}
