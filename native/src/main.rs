//! 確かめる用のコマンド。
//!   resosim_native_cli <build.json> totals [本数]
//!   resosim_native_cli <build.json> trace <seed> <出力>
//!   resosim_native_cli <build.json> bench [本数] [回数]

use resosim_native::{content, rng::to_hex, run_one};
use std::io::Write;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let text = std::fs::read_to_string(&args[1]).expect("読めない");
    let ch = match content::load::load(&text) {
        Ok(ch) => ch,
        Err(e) => { eprintln!("未対応: {}", e.0); std::process::exit(1); }
    };
    match args[2].as_str() {
        "totals" => {
            let n: u64 = args.get(3).map_or(64, |x| x.parse().unwrap());
            for seed in 0..n {
                let (total, _) = run_one(&ch, seed, false);
                println!("{seed} {} {:.6}", to_hex(total), total);
            }
        }
        "trace" => {
            let seed: u64 = args[3].parse().unwrap();
            let (_, trace) = run_one(&ch, seed, true);
            let mut f = std::fs::File::create(&args[4]).unwrap();
            for line in trace.unwrap() { writeln!(f, "{line}").unwrap(); }
        }
        "sizes" => sizes(),
        "bench" => {
            let n: u64 = args.get(3).map_or(64, |x| x.parse().unwrap());
            let reps: usize = args.get(4).map_or(3, |x| x.parse().unwrap());
            let mut best = f64::INFINITY;
            for _ in 0..reps {
                let t = std::time::Instant::now();
                let mut sum = 0.0;
                for seed in 0..n { sum += run_one(&ch, seed, false).0; }
                let ms = t.elapsed().as_secs_f64() * 1000.0 / n as f64;
                if ms < best { best = ms; }
                std::hint::black_box(sum);
            }
            println!("{best:.3} ms/run");
        }
        other => panic!("mode: {other}"),
    }
}

#[allow(dead_code)]
fn sizes() {
    eprintln!("Event {} Attack {} ModEntry {} Beh {} Skill {} Ctx {}", std::mem::size_of::<resosim_native::sim::Event>(),
              std::mem::size_of::<resosim_native::sim::Attack>(), std::mem::size_of::<resosim_native::sim::ModEntry>(),
              std::mem::size_of::<resosim_native::content::Beh>(), std::mem::size_of::<resosim_native::sim::Skill>(),
              std::mem::size_of::<resosim_native::sim::Ctx>());
}
