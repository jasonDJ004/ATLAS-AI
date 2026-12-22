//! Correlated Gaussian Monte Carlo simulation using zero-dependency PRNG.
//! Uses SplitMix64 seeding, xoshiro256** generator, and Marsaglia polar normals.

use std::slice;

const MAX_ASSETS: usize = 500;
const MAX_PATHS: usize = 1_000_000;

struct SplitMix64(u64);

impl SplitMix64 {
    fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^ (z >> 31)
    }
}

/// Fast, deterministic, zero-dependency xoshiro256** PRNG with Marsaglia polar spare.
struct Rng {
    state: [u64; 4],
    spare: f64,
    has_spare: bool,
}

impl Rng {
    fn from_seed(seed: u64) -> Self {
        let mut sm = SplitMix64(seed);
        Self {
            state: [sm.next_u64(), sm.next_u64(), sm.next_u64(), sm.next_u64()],
            spare: 0.0,
            has_spare: false,
        }
    }

    #[inline(always)]
    fn next_u64(&mut self) -> u64 {
        let result = (self.state[1].wrapping_mul(5)).rotate_left(7).wrapping_mul(9);
        let t = self.state[1] << 17;
        self.state[2] ^= self.state[0];
        self.state[3] ^= self.state[1];
        self.state[1] ^= self.state[2];
        self.state[0] ^= self.state[3];
        self.state[2] ^= t;
        self.state[3] = self.state[3].rotate_left(45);
        result
    }

    /// Uniform double in (-1, 1) using 53 bits of entropy.
    #[inline(always)]
    fn next_signed_unit(&mut self) -> f64 {
        let u = (self.next_u64() >> 11) as f64 * (1.0 / ((1u64 << 52) as f64));
        u - 1.0
    }

    /// Marsaglia polar method: no sin/cos calls, two normals per accepted pair.
    #[inline(always)]
    fn next_normal(&mut self) -> f64 {
        if self.has_spare {
            self.has_spare = false;
            return self.spare;
        }
        loop {
            let u = self.next_signed_unit();
            let v = self.next_signed_unit();
            let s = u * u + v * v;
            if s > 0.0 && s < 1.0 {
                let scale = (-2.0 * s.ln() / s).sqrt();
                self.spare = v * scale;
                self.has_spare = true;
                return u * scale;
            }
        }
    }
}

fn simulate_mc(
    mean: &[f64],
    root: &[f64],
    weights: &[f64],
    cash: f64,
    initial: f64,
    assets: usize,
    paths: usize,
    seed: u64,
) -> Option<[f64; 10]> {
    if !cash.is_finite()
        || cash < 0.0
        || !initial.is_finite()
        || initial < 0.0
        || mean.iter().any(|x| !x.is_finite())
        || root.iter().any(|x| !x.is_finite())
        || weights.iter().any(|x| !x.is_finite() || *x < 0.0)
    {
        return None;
    }

    let mut rng = Rng::from_seed(seed);
    let mut terminals = vec![0.0; paths];

    // Compact only active assets so weights[j] == 0 rows are never touched.
    let active_count = weights.iter().filter(|&&w| w > 0.0).count();
    let mut act_weights = Vec::with_capacity(active_count);
    let mut act_means = Vec::with_capacity(active_count);
    let mut act_roots = Vec::with_capacity(active_count * assets);
    for j in 0..assets {
        if weights[j] > 0.0 {
            act_weights.push(weights[j]);
            act_means.push(mean[j]);
            act_roots.extend_from_slice(&root[j * assets..(j + 1) * assets]);
        }
    }

    let mut z = vec![0.0; assets];
    for slot in &mut terminals {
        for zi in &mut z {
            *zi = rng.next_normal();
        }
        let mut total = cash;
        for (a, (&w, &m)) in act_weights.iter().zip(&act_means).enumerate() {
            let row = &act_roots[a * assets..(a + 1) * assets];
            let mut log_ret = m;
            for (&r_jk, &zk) in row.iter().zip(&z) {
                log_ret += r_jk * zk;
            }
            let factor = log_ret.exp();
            if !factor.is_finite() {
                return None;
            }
            total += w * factor;
        }
        if !total.is_finite() || total < 0.0 {
            return None;
        }
        *slot = total;
    }

    crate::summarize(&mut terminals, initial)
}

/// # Safety
/// Caller must supply contiguous aligned arrays:
/// - `mean`: `assets` doubles (drift over horizon)
/// - `root`: `assets * assets` doubles (row-major covariance square root)
/// - `weights`: `assets` doubles (non-negative INR exposures)
/// - `output`: exclusive writable buffer of 10 doubles
///
/// Output layout matches `atlas_summary_v1`:
/// `[p5, p25, median, p75, p95, mean, prob_loss, prob_gain10, prob_gain20, es95]`.
#[no_mangle]
pub unsafe extern "C" fn atlas_mc_simulate_v1(
    mean: *const f64,
    root: *const f64,
    weights: *const f64,
    assets: usize,
    cash: f64,
    initial: f64,
    paths: usize,
    seed: u64,
    output: *mut f64,
) -> i32 {
    if mean.is_null()
        || root.is_null()
        || weights.is_null()
        || output.is_null()
        || !(1..=MAX_ASSETS).contains(&assets)
        || !(1..=MAX_PATHS).contains(&paths)
    {
        return 1;
    }
    let root_len = match assets.checked_mul(assets) {
        Some(n) => n,
        None => return 1,
    };
    let mean = unsafe { slice::from_raw_parts(mean, assets) };
    let root = unsafe { slice::from_raw_parts(root, root_len) };
    let weights = unsafe { slice::from_raw_parts(weights, assets) };
    match simulate_mc(mean, root, weights, cash, initial, assets, paths, seed) {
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
    fn deterministic_and_sane_normal_moments() {
        let mut rng = Rng::from_seed(42);
        let n = 50_000;
        let mut sum = 0.0;
        let mut sq = 0.0;
        for _ in 0..n {
            let z = rng.next_normal();
            assert!(z.is_finite());
            sum += z;
            sq += z * z;
        }
        let mean = sum / n as f64;
        let var = sq / n as f64 - mean * mean;
        assert!(mean.abs() < 0.02, "mean={mean}");
        assert!((var - 1.0).abs() < 0.03, "var={var}");
    }

    #[test]
    fn zero_vol_exact_compounding() {
        let mean = [0.10_f64, 0.20_f64];
        let root = [0.0; 4];
        let weights = [100.0, 200.0];
        let cash = 50.0;
        let initial = 350.0;
        let expected = cash + 100.0 * 0.10_f64.exp() + 200.0 * 0.20_f64.exp();
        let stats = simulate_mc(&mean, &root, &weights, cash, initial, 2, 100, 7).unwrap();
        for i in 0..6 {
            assert!((stats[i] - expected).abs() < 1e-10, "idx={i}");
        }
        assert_eq!(stats[6], 0.0);
        assert!((stats[9] - (initial - expected)).abs() < 1e-10);
    }

    #[test]
    fn reproducible_same_seed_diff_seed_varies() {
        let mean = [0.08, 0.05];
        let root = [0.20, 0.0, 0.05, 0.15];
        let weights = [60_000.0, 40_000.0];
        let a = simulate_mc(&mean, &root, &weights, 10_000.0, 110_000.0, 2, 2000, 42).unwrap();
        let b = simulate_mc(&mean, &root, &weights, 10_000.0, 110_000.0, 2, 2000, 42).unwrap();
        let c = simulate_mc(&mean, &root, &weights, 10_000.0, 110_000.0, 2, 2000, 99).unwrap();
        assert_eq!(a, b);
        assert_ne!(a[5], c[5]);
        assert!(a[0] <= a[1] && a[1] <= a[2] && a[2] <= a[3] && a[3] <= a[4]);
    }

    #[test]
    fn rejects_invalid_inputs() {
        let mut out = [0.0; 10];
        assert_eq!(
            unsafe {
                atlas_mc_simulate_v1(
                    std::ptr::null(),
                    [0.0].as_ptr(),
                    [1.0].as_ptr(),
                    1,
                    0.0,
                    1.0,
                    10,
                    1,
                    out.as_mut_ptr(),
                )
            },
            1
        );
        assert!(simulate_mc(&[f64::NAN], &[0.1], &[1.0], 0.0, 1.0, 1, 10, 1).is_none());
        assert!(simulate_mc(&[0.1], &[0.1], &[-1.0], 0.0, 1.0, 1, 10, 1).is_none());
        assert!(simulate_mc(&[1000.0], &[0.0], &[1.0], 0.0, 1.0, 1, 10, 1).is_none());
    }
}
