//! Plays rounds against defences and says what leaks.
//!
//! Bloons move along a track and towers send projectiles after them, in two
//! dimensions and 60 steps a second, with the speeds, sizes, lifetimes and
//! pierce the game itself uses. Nothing is random: the same input always
//! gives the same result.
//!
//! Reads lines of numbers on stdin, described in `input.rs`. Prints a line
//! per plan: the lives each round costs, as ROUND:LIVES.

mod input;
mod round;

use std::io::{self, Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;

fn main() {
    let mut text = String::new();
    io::stdin()
        .read_to_string(&mut text)
        .expect("stdin can be read");
    let world = input::read(&text);
    let mut rounds: Vec<usize> = world.groups.iter().map(|group| group.round).collect();
    rounds.sort_unstable();
    rounds.dedup();
    let jobs = world.plans.len() * rounds.len();
    let next = AtomicUsize::new(0);
    let mut results = vec![0.0; jobs];
    let workers = thread::available_parallelism()
        .map_or(1, |count| count.get())
        .min(jobs.max(1));
    thread::scope(|scope| {
        let handles: Vec<_> = (0..workers)
            .map(|_| {
                scope.spawn(|| {
                    let mut done = Vec::new();
                    loop {
                        let job = next.fetch_add(1, Ordering::Relaxed);
                        if job >= jobs {
                            return done;
                        }
                        let (plan, number) = (job / rounds.len(), rounds[job % rounds.len()]);
                        let units: Vec<_> = world.plans[plan]
                            .iter()
                            .filter(|unit| unit.from <= number && number <= unit.to)
                            .collect();
                        done.push((job, round::Round::new(&world).play(number, &units)));
                    }
                })
            })
            .collect();
        for handle in handles {
            for (job, lost) in handle.join().expect("a worker finishes") {
                results[job] = lost;
            }
        }
    });
    let mut out = io::stdout().lock();
    for plan in results.chunks(rounds.len().max(1)) {
        let line: Vec<String> = rounds
            .iter()
            .zip(plan)
            .map(|(round, lost)| format!("{round}:{lost}"))
            .collect();
        writeln!(out, "{}", line.join(" ")).expect("stdout can be written");
    }
}
