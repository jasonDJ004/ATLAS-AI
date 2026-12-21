//! Value several portfolios against the same batch of market factors.
fn value(factors: &[f64], weights: &[f64], assets: usize, paths: usize, out: &mut [f64]) {
    // Contiguous path slices let LLVM vectorize without reassociating sums.
    for (portfolio, dest) in weights.chunks_exact(assets + 1).zip(out.chunks_exact_mut(paths)) {
        dest.fill(0.0);
        for (row, &amount) in factors.chunks_exact(paths).zip(&portfolio[..assets]) {
            if amount == 0.0 {
                continue;
            }
            for (total, &factor) in dest.iter_mut().zip(row) {
                *total += amount * factor;
            }
        }
        let cash = portfolio[assets];
        if cash != 0.0 {
            for total in dest {
                *total += cash;
            }
        }
    }
}

/// # Safety
/// Supply aligned contiguous arrays of doubles. Factors are assets by paths,
/// weights are portfolios by (assets + 1) including cash, and the exclusive
/// output buffer is portfolios by paths. No buffer may change during the call.
#[no_mangle]
pub unsafe extern "C" fn atlas_value_v1(
    factors: *const f64, weights: *const f64, output: *mut f64,
    assets: usize, paths: usize, portfolios: usize,
) -> i32 {
    if factors.is_null() || weights.is_null() || output.is_null()
        || !(1..=8192).contains(&paths) || !(1..=4).contains(&portfolios)
        || assets > 500_000 / paths
    {
        return 1;
    }
    unsafe {
        value(
            std::slice::from_raw_parts(factors, assets * paths),
            std::slice::from_raw_parts(weights, portfolios * (assets + 1)),
            assets, paths,
            std::slice::from_raw_parts_mut(output, portfolios * paths),
        );
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn same_market_different_allocations() {
        let mut out = [0.; 6];
        value(&[0.5, 1.5, 2., 1.], &[10., 5., 1., 0., 4., 2., 0., 0., 7.],
              2, 2, &mut out);
        assert_eq!(out, [16., 21., 10., 6., 7., 7.]);
    }

    #[test]
    fn rejects_excessive_sizes_before_read() {
        let mut x = 0.;
        assert_eq!(unsafe { atlas_value_v1(&x, &x, &mut x, usize::MAX, 2, 1) }, 1);
    }
}
