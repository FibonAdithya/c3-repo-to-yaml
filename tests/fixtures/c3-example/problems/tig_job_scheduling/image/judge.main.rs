// The judge's own binary (root only). Uses TIG's unhidden verification code.
//   judge gen  <seed_hex> <scenario>                 -> the Challenge as JSON on stdout
//   judge base <seed_hex> <scenario>                 -> {"greedy","sota"} makespans on stdout
//   judge eval <seed_hex> <scenario> <solution.json> -> {"makespan","quality"} or {"error"} on stdout
use serde_json::json;
use tig_challenges::job_scheduling::{Challenge, Solution, Track};

const N: usize = 50; // Track.n; this version of generate_instance fixes 50 jobs whatever n is

fn instance(seed_hex: &str, scenario: &str) -> Challenge {
    let bytes: Vec<u8> = (0..64).step_by(2).map(|i| u8::from_str_radix(&seed_hex[i..i + 2], 16).unwrap()).collect();
    let seed: [u8; 32] = bytes.try_into().unwrap();
    let track: Track = serde_json::from_value(json!(format!("n={},s={}", N, scenario))).unwrap();
    Challenge::generate_instance(&seed, &track).unwrap()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let challenge = instance(&args[2], &args[3]);
    match args[1].as_str() {
        "gen" => println!("{}", serde_json::to_string(&challenge).unwrap()),
        "base" => {
            let greedy = challenge.evaluate_makespan(&challenge.compute_greedy_baseline().unwrap()).unwrap();
            let sota = challenge.evaluate_makespan(&challenge.compute_sota_baseline().unwrap()).unwrap();
            println!("{}", json!({"greedy": greedy, "sota": sota}));
        }
        "eval" => {
            let parsed: Result<Vec<Vec<(usize, u32)>>, _> =
                std::fs::read_to_string(&args[4]).map_err(|e| e.to_string()).and_then(|t| serde_json::from_str(&t).map_err(|e| e.to_string()));
            let out = match parsed {
                Err(e) => json!({"error": format!("unreadable solution: {}", e)}),
                Ok(job_schedule) => {
                    let solution = Solution { job_schedule };
                    match challenge.evaluate_makespan(&solution) {
                        Err(e) => json!({"error": e.to_string()}),
                        // TIG's own scoring: Err when worse than greedy, else (sota - makespan) / sota scaled by 1e6
                        Ok(makespan) => match challenge.evaluate_solution(&solution) {
                            Err(e) => json!({"makespan": makespan, "error": e.to_string()}),
                            Ok(q) => json!({"makespan": makespan, "quality": q as f64 / 1_000_000.0}),
                        },
                    }
                }
            };
            println!("{}", out);
        }
        other => panic!("unknown command {}", other),
    }
}
