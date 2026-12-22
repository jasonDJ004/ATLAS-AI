//! Local portfolio valuation and terminal statistics. No dependencies, files or network.
mod valuation;
mod screen;
mod intelligence;
mod mc;
mod peers;
mod portfolio;
mod risk;
mod stress;
mod technical;
mod valuation_models;
mod forensics;
mod backtest;
use std::cmp::Ordering;

// Partition once per requested rank, retaining the already partitioned prefix.
fn select(values: &mut [f64], rank: usize, start: &mut usize) -> f64 {
    if rank >= *start {
        values[*start..].select_nth_unstable_by(rank - *start, |a, b| {
            a.partial_cmp(b).unwrap_or(Ordering::Equal)
        });
        *start = rank + 1;
    }
    values[rank]
}

fn summarize(values: &mut [f64], initial: f64) -> Option<[f64; 10]> {
    if values.is_empty() || !initial.is_finite() || initial < 0.0 {
        return None;
    }
    let n = values.len() as f64;
    let mut out = [0.0; 10];
    let mut counts = [0usize; 3];
    let mut correction = 0.0;
    for &x in values.iter() {
        if !x.is_finite() || x < 0.0 {
            return None;
        }
        // Compensated accumulation for wide price distributions.
        let y = x - correction;
        let sum = out[5] + y;
        correction = (sum - out[5]) - y;
        out[5] = sum;
        counts[0] += (x < initial) as usize;
        counts[1] += (x >= initial * 1.1) as usize;
        counts[2] += (x >= initial * 1.2) as usize;
    }
    out[5] /= n;
    for (i, count) in counts.iter().enumerate() {
        out[6 + i] = *count as f64 / n;
    }
    let mut start = 0;
    for (i, q) in [0.05, 0.25, 0.5, 0.75, 0.95].iter().enumerate() {
        let rank = (n - 1.0) * q;
        let lo = select(values, rank.floor() as usize, &mut start);
        let hi = select(values, rank.ceil() as usize, &mut start);
        out[i] = lo + (hi - lo) * rank.fract();
    }
    // The 5th percentile partition also bounds the worst 5% of paths.
    let mass = n * 0.05;
    let whole = mass.floor() as usize;
    let losses: f64 = values[..whole].iter().map(|&x| initial - x).sum();
    out[9] = (losses + mass.fract() * (initial - values[whole])) / mass;
    out.iter().all(|x| x.is_finite()).then_some(out)
}

/// # Safety
/// Input must be an exclusive, aligned array of len doubles. Output must
/// be a separate writable array of ten doubles. Input is reordered in place.
#[no_mangle]
pub unsafe extern "C" fn atlas_summary_v1(
    input: *mut f64, len: usize, initial: f64, output: *mut f64,
) -> i32 {
    if input.is_null() || output.is_null() || !(1..=1_000_000).contains(&len) {
        return 1;
    }
    let values = unsafe { std::slice::from_raw_parts_mut(input, len) };
    match summarize(values, initial) {
        Some(stats) => {
            unsafe { std::ptr::copy_nonoverlapping(stats.as_ptr(), output, stats.len()) };
            0
        }
        None => 2,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fractional_shortfall() {
        let mut data: Vec<_> = (0..30).rev().map(|x| x as f64).collect();
        let stats = summarize(&mut data, 10.0).unwrap();
        assert_eq!(stats[2], 14.5);
        assert!((stats[9] - 29.0 / 3.0).abs() < 1e-12);
    }

    #[test]
    fn rejects_invalid() {
        assert!(summarize(&mut [f64::NAN], 1.0).is_none());
        assert!(summarize(&mut [], 1.0).is_none());
    }
}

#[cfg(test)]
mod regression;
