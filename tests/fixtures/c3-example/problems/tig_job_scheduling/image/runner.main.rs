mod solver;
fn main() { let _ = (ahash::RandomState::new(), ndarray::Array1::<f64>::zeros(1), rand::random::<u8>()); let _f: fn(&tig_challenges::job_scheduling::Challenge, &dyn Fn(&tig_challenges::job_scheduling::Solution) -> anyhow::Result<()>, &Option<serde_json::Map<String, serde_json::Value>>) -> anyhow::Result<()> = solver::solve_challenge; }
