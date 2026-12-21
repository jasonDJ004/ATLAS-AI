//! Rank complete stock research rows using configurable factor weights.

/// # Safety
/// The caller supplies contiguous arrays of rows * cols grades, cols weights,
/// and two exclusive output arrays of rows scores and indices.
#[no_mangle]
pub unsafe extern "C" fn atlas_screen_v1(
    grades: *const f64,
    weights: *const f64,
    scores: *mut f64,
    order: *mut usize,
    rows: usize,
    cols: usize,
) -> i32 {
    if !(1..=100_000).contains(&rows)
        || !(1..=64).contains(&cols)
        || grades.is_null()
        || weights.is_null()
        || scores.is_null()
        || order.is_null()
    {
        return 1;
    }
    let grades = unsafe { std::slice::from_raw_parts(grades, rows * cols) };
    let weights = unsafe { std::slice::from_raw_parts(weights, cols) };
    let scores = unsafe { std::slice::from_raw_parts_mut(scores, rows) };
    let order = unsafe { std::slice::from_raw_parts_mut(order, rows) };
    let total: f64 = weights.iter().sum();
    if !total.is_finite() || total <= 0.0 || weights.iter().any(|w| *w < 0.0) {
        return 2;
    }
    for (index, grades) in grades.chunks_exact(cols).enumerate() {
        if grades.iter().any(|g| !(0.0..=100.0).contains(g)) {
            return 2;
        }
        scores[index] = grades.iter().zip(weights).map(|(g, w)| g * (w / total)).sum();
        order[index] = index;
    }
    order.sort_unstable_by(|&a, &b| scores[b].total_cmp(&scores[a]).then(a.cmp(&b)));
    0
}
