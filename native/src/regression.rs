//! Exercise the native interfaces with synthetic data and exact, independent expectations.
use super::{
    atlas_summary_v1, intelligence::*, screen::atlas_screen_v1, valuation::atlas_value_v1,
};

fn close(actual: f64, expected: f64) {
    assert!((actual - expected).abs() < 1e-10, "{actual} != {expected}");
}

// Keep each fixture separately discoverable and runnable by cargo test.
macro_rules! cases {
    ($($name:ident: $check:expr;)+) => {$(
        #[test]
        fn $name() { $check }
    )+};
}

mod summary {
    use super::*;

    fn run(mut values: Vec<f64>, initial: f64) -> Result<[f64; 10], i32> {
        let mut out = [f64::NAN; 10];
        // SAFETY: exclusive, separate buffers, sized from the input and ABI.
        let code = unsafe {
            atlas_summary_v1(values.as_mut_ptr(), values.len(), initial, out.as_mut_ptr())
        };
        if code == 0 {
            Ok(out)
        } else {
            Err(code)
        }
    }

    fn stats(values: &[f64]) -> [f64; 10] {
        run(values.to_vec(), 10.).unwrap()
    }

    cases! {
        empty_batch: assert_eq!(run(vec![],10.),Err(1));
        path_limit: assert_eq!(run(vec![0.;1_000_001],10.),Err(1));
        negative_initial: assert_eq!(run(vec![1.],-1.),Err(2));
        nan_initial: assert_eq!(run(vec![1.],f64::NAN),Err(2));
        infinite_initial: assert_eq!(run(vec![1.],f64::INFINITY),Err(2));
        negative_terminal: assert_eq!(run(vec![1.,-0.01],10.),Err(2));
        infinite_terminal: assert_eq!(run(vec![f64::INFINITY],10.),Err(2));
        sum_overflow: assert_eq!(run(vec![f64::MAX;2],1.),Err(2));
        single_path: assert_eq!(&stats(&[4.])[..6], &[4.;6]);
        interpolated_tails: assert_eq!(&stats(&[20.,0.])[..5], &[1.,5.,10.,15.,19.]);
        exact_quartiles: assert_eq!(&stats(&[8.,4.,2.,6.,0.])[1..4], &[2.,4.,6.]);
        repeated_median: close(stats(&[9.,1.,9.,2.,9.,10.])[2],9.);
        compensated_mean: assert_eq!(stats(&[1e16,1.,1.,2.])[5],(1e16+4.)/4.);
        breakeven_is_not_loss: close(stats(&[9.,10.,11.,10.])[6],0.25);
        ten_percent_inclusive: close(stats(&[10.99,11.,12.])[7],2./3.);
        twenty_percent_inclusive: close(stats(&[11.99,12.])[8],0.5);
        wipeout_shortfall: close(stats(&[0.,12.])[9],10.);
        profitable_tail: close(stats(&[12.,15.])[9],-2.);
        two_whole_tail_paths: close(run((1..=40).rev().map(f64::from).collect(),10.).unwrap()[9],8.5);
        permutation_invariance: assert_eq!(stats(&[8.,1.,5.,3.]),stats(&[3.,5.,1.,8.]));
    }
}

mod valuation {
    use super::*;

    fn value(
        paths: usize,
        assets: usize,
        portfolios: usize,
        factors: &[f64],
        weights: &[f64],
    ) -> Result<Vec<f64>, i32> {
        assert_eq!(factors.len(), paths * assets);
        assert_eq!(weights.len(), portfolios * (assets + 1));
        let mut out = vec![f64::NAN; paths * portfolios];
        // SAFETY: lengths checked above and output is independently allocated.
        let code = unsafe {
            atlas_value_v1(
                factors.as_ptr(),
                weights.as_ptr(),
                out.as_mut_ptr(),
                assets,
                paths,
                portfolios,
            )
        };
        if code == 0 {
            Ok(out)
        } else {
            Err(code)
        }
    }

    cases! {
        no_paths: assert_eq!(value(0,1,1,&[],&[1.,0.]),Err(1));
        no_portfolios: assert_eq!(value(1,1,0,&[1.],&[]),Err(1));
        too_many_portfolios: assert_eq!(value(1,0,5,&[],&[1.;5]),Err(1));
        too_many_paths: assert_eq!(value(8193,0,1,&[],&[1.]),Err(1));
        maximum_paths: assert_eq!(value(8192,0,1,&[],&[7.]).unwrap(),vec![7.;8192]);
        factor_limit: assert_eq!(value(1000,501,1,&vec![1.;501000],&[1.;502]),Err(1));
        maximum_factors: assert_eq!(value(1000,500,1,&vec![1.;500000],&[1.;501]).unwrap(),vec![501.;1000]);
        cash_only: assert_eq!(value(2,0,2,&[],&[3.,9.]).unwrap(),[3.,3.,9.,9.]);
        zero_allocation: assert_eq!(value(1,1,1,&[99.],&[0.,0.]).unwrap(),[0.]);
        loss_keeps_cash: assert_eq!(value(1,1,1,&[0.],&[50.,7.]).unwrap(),[7.]);
        fractional_position: assert_eq!(value(1,1,1,&[1.5],&[0.25,0.]).unwrap(),[0.375]);
        unheld_asset_ignored: assert_eq!(value(1,2,1,&[f64::NAN,2.],&[0.,3.,1.]).unwrap(),[7.]);
        three_asset_mix: assert_eq!(value(1,3,1,&[0.5,1.,2.],&[4.,6.,8.,1.]).unwrap(),[25.]);
        independent_paths: assert_eq!(value(3,2,1,&[1.,2.,3.,4.,5.,6.],&[1.,10.,2.]).unwrap(),[43.,54.,65.]);
        four_portfolios: assert_eq!(value(1,1,4,&[2.],&[1.,0.,2.,1.,3.,2.,4.,3.]).unwrap(),[2.,5.,8.,11.]);
    }
}

mod screening {
    use super::*;

    fn rank(rows: usize, grades: &[f64], weights: &[f64]) -> Result<(Vec<f64>, Vec<usize>), i32> {
        assert_eq!(grades.len(), rows * weights.len());
        let mut scores = vec![f64::NAN; rows];
        let mut order = vec![usize::MAX; rows];
        // SAFETY: both outputs have one slot per row and the matrix is rectangular.
        let code = unsafe {
            atlas_screen_v1(
                grades.as_ptr(),
                weights.as_ptr(),
                scores.as_mut_ptr(),
                order.as_mut_ptr(),
                rows,
                weights.len(),
            )
        };
        if code == 0 {
            Ok((scores, order))
        } else {
            Err(code)
        }
    }

    cases! {
        empty_universe: assert_eq!(rank(0,&[],&[1.]),Err(1));
        no_factors: assert_eq!(rank(1,&[],&[]),Err(1));
        too_many_factors: assert_eq!(rank(1,&[1.;65],&[1.;65]),Err(1));
        too_many_candidates: assert_eq!(rank(100001,&vec![1.;100001],&[1.]),Err(1));
        max_factors: assert_eq!(rank(1,&[50.;64],&[1.;64]).unwrap().0,[50.]);
        zero_weight_sum: assert_eq!(rank(1,&[20.,40.],&[0.,0.]),Err(2));
        negative_weight_positive_sum: assert_eq!(rank(1,&[20.,40.],&[-1.,2.]),Err(2));
        nan_weight: assert_eq!(rank(1,&[20.],&[f64::NAN]),Err(2));
        weight_overflow: assert_eq!(rank(1,&[0.,1.],&[f64::MAX;2]),Err(2));
        grade_below_floor: assert_eq!(rank(1,&[-0.01],&[1.]),Err(2));
        grade_above_ceiling: assert_eq!(rank(2,&[90.,100.01],&[1.]),Err(2));
        nan_grade: assert_eq!(rank(1,&[f64::NAN],&[1.]),Err(2));
        invalid_unweighted_grade: assert_eq!(rank(1,&[10.,f64::INFINITY],&[1.,0.]),Err(2));
        inclusive_endpoints: assert_eq!(rank(2,&[0.,100.],&[1.]).unwrap().0,[0.,100.]);
        weighted_average: assert_eq!(rank(1,&[20.,80.],&[1.,3.]).unwrap().0,[65.]);
        zero_weight_ignored: assert_eq!(rank(1,&[20.,80.],&[1.,0.]).unwrap().0,[20.]);
        equal_scores_keep_order: assert_eq!(rank(3,&[0.,100.,50.,50.,100.,0.],&[1.,1.]).unwrap().1,[0,1,2]);
        descending_with_ties: assert_eq!(rank(4,&[30.,60.,30.,90.],&[1.]).unwrap().1,[3,1,0,2]);
        unrounded_ranking: assert_eq!(rank(2,&[80.,80.0001],&[1.]).unwrap().1,[1,0]);
        scale_invariant: assert_eq!(rank(2,&[0.,20.,10.,40.],&[1.,3.]),rank(2,&[0.,20.,10.,40.],&[25.,75.]));
    }
}

mod ownership {
    use super::atlas_ownership_v1 as change;
    use super::close;

    cases! {
        new_holder: close(change(12.5,0.),12.5);
        complete_exit: close(change(0.,13.),-13.);
        unchanged: close(change(45.,45.),0.);
        fractional_points: close(change(5.01,4.99),0.02);
        full_acquisition: close(change(100.,0.),100.);
        negative_current: assert!(change(-0.1,0.).is_nan());
        negative_previous: assert!(change(0.,-0.1).is_nan());
        previous_over_limit: assert!(change(10.,100.01).is_nan());
        missing_current: assert!(change(f64::NAN,1.).is_nan());
        infinite_previous: assert!(change(1.,f64::INFINITY).is_nan());
    }
}

type Day = [f64; 3];
fn history(rows: &[Day], horizon: usize, scenario: u32) -> Result<[f64; 6], i32> {
    let mut out = [f64::NAN; 6];
    // SAFETY: one contiguous triple per session and six separate output slots.
    let code = unsafe {
        atlas_history_v1(
            rows.as_ptr(),
            rows.len(),
            horizon,
            scenario,
            out.as_mut_ptr(),
        )
    };
    if code == 0 {
        Ok(out)
    } else {
        Err(code)
    }
}

mod metrics {
    use super::*;

    cases! {
        empty_history: assert_eq!(history(&[],1,0),Err(1));
        too_many_sessions: assert_eq!(history(&vec![[0.;3];50001],1,0),Err(1));
        zero_horizon: assert_eq!(history(&[[0.;3]],0,0),Err(1));
        incomplete_horizon: assert_eq!(history(&[[0.;3]],2,0),Err(1));
        beyond_year: assert_eq!(history(&[[0.;3];253],253,0),Err(1));
        unsupported_case: assert_eq!(history(&[[0.;3]],1,6),Err(1));
        total_loss: assert_eq!(history(&[[-1.,0.,0.]],1,0),Err(2));
        sector_below_minus_one: assert_eq!(history(&[[0.,-1.01,0.]],1,0),Err(2));
        missing_market: assert_eq!(history(&[[0.,0.,f64::NAN]],1,0),Err(2));
        compound_overflow: assert_eq!(history(&[[1e200,0.,0.];2],2,0),Err(3));
        trailing_window_only: assert_eq!(&history(&[[0.5;3],[0.25,-0.5,0.125]],1,0).unwrap()[..3],&[0.25,-0.5,0.125]);
        peak_before_recovery: close(history(&[[0.5;3],[-0.25;3],[-0.2;3],[1.;3]],4,0).unwrap()[3],0.4);
        annualized_sample_volatility: close(history(&[[0.1;3],[-0.1;3]],2,0).unwrap()[4],5.04_f64.sqrt());
        flat_sector_undefined_beta: assert!(history(&[[0.2,0.,0.],[-0.1,0.,0.]],2,0).unwrap()[5].is_nan());
        inverse_beta: close(history(&[[-0.2,0.1,0.],[0.2,-0.1,0.]],2,0).unwrap()[5],-2.);
    }
}

mod scenarios {
    use super::*;
    const UP: Day = [0.01, 0., 0.01];
    const DOWN: Day = [-0.01, 0., -0.01];

    fn simulate(rows: &[Day], h: usize, case: u32) -> [f64; 6] {
        history(rows, h, case).unwrap()
    }

    cases! {
        flat_market_excluded: assert_eq!(simulate(&[[0.;3];20],1,1),[0.;6]);
        good_day_uses_market: close(simulate(&[[-0.01,0.,0.01];10],1,1)[4],1.);
        bad_day_can_gain: close(simulate(&[[0.01,0.,-0.01];10],1,2)[2],0.01);
        nine_paths_suppressed: assert_eq!(simulate(&[UP;9],1,1),[9.,0.,0.,0.,0.,0.]);
        ten_paths_estimated: close(simulate(&[UP;10],1,1)[1],0.01);
        bull_needs_prior_sessions: close(simulate(&[UP;30],1,3)[0],10.);
        bear_trailing_window: close(simulate(&[DOWN;35],5,4)[0],11.);
        weak_trend_excluded: close(simulate(&[[0.,0.,0.001];50],1,3)[0],0.);
        crash_exact_threshold: close(simulate(&[[0.,-0.03,0.];10],1,5)[0],10.);
        mild_sector_decline: close(simulate(&[[0.,-0.029,0.];10],1,5)[0],0.);
        sixty_day_compounding: close(simulate(&[UP;69],60,1)[3],1.01_f64.powi(60)-1.);
        no_lookahead: {
            let mut rows=[[0.;3];21];
            rows[20]=[0.,0.,0.2];
            assert_eq!(simulate(&rows,1,3)[0],0.);
            rows[20]=[0.,0.,-0.2];
            assert_eq!(simulate(&rows,1,4)[0],0.);
        };
        contiguous_recovery: {
            let rows=[[-0.5,0.,0.01],[1.,0.,-0.01]].repeat(10);
            assert_eq!(simulate(&rows,2,1),[10.,0.,0.,0.,0.,0.5]);
        };
        seeded_mixed_distribution: {
            let rows=[[-0.25,0.,0.01],[0.5,0.,0.01]].repeat(20);
            let result=simulate(&rows,1,1);
            assert_eq!(result,simulate(&rows,1,1));
            assert_eq!((result[1],result[3]),(-0.25,0.5));
            assert!((0.47..0.53).contains(&result[4]));
        };
    }
}
