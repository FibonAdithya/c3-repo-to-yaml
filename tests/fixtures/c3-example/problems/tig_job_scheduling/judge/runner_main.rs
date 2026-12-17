// The harness the submitted solver is compiled into. Runs as the unprivileged user.
// It reads one instance (a TIG job_scheduling Challenge as JSON), calls solver::solve_challenge
// exactly as TIG does, and writes the last saved solution's job_schedule as JSON.
use ahash::RandomState;
use std::cell::RefCell;

// What TIG's tig-algorithms crate provides at its root, so `use crate::{seeded_hasher, HashMap, HashSet}` works.
#[allow(dead_code)]
pub fn seeded_hasher(seed: &[u8; 32]) -> RandomState {
    let seed1 = u64::from_be_bytes(seed[0..8].try_into().unwrap());
    let seed2 = u64::from_be_bytes(seed[8..16].try_into().unwrap());
    let seed3 = u64::from_be_bytes(seed[16..24].try_into().unwrap());
    let seed4 = u64::from_be_bytes(seed[24..32].try_into().unwrap());
    RandomState::with_seeds(seed1, seed2, seed3, seed4)
}
#[allow(dead_code)]
pub(crate) type HashMap<K, V> = std::collections::HashMap<K, V, RandomState>;
#[allow(dead_code)]
pub(crate) type HashSet<T> = std::collections::HashSet<T, RandomState>;

#[allow(dead_code)]
mod solver;

use tig_challenges::job_scheduling::{Challenge, Solution};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let challenge: Challenge =
        serde_json::from_str(&std::fs::read_to_string(&args[1]).expect("read instance")).expect("parse instance");
    let last: RefCell<Option<Solution>> = RefCell::new(None);
    let save = |s: &Solution| -> anyhow::Result<()> {
        *last.borrow_mut() = Some(s.clone());
        Ok(())
    };
    let outcome = solver::solve_challenge(&challenge, &save, &None);
    if let Err(e) = outcome {
        eprintln!("solve_challenge returned an error: {}", e);
        std::process::exit(3);
    }
    match last.into_inner() {
        Some(s) => std::fs::write(&args[2], serde_json::to_vec(&s.job_schedule).unwrap()).expect("write solution"),
        None => {
            eprintln!("solve_challenge returned Ok but never called save_solution");
            std::process::exit(4);
        }
    }
}
