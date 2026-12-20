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
use std::time::Instant;

use input::World;

/// The bloons of one round as (second, kind), and how many plans it has finished off.
struct Wave {
    number: usize,
    coming: Vec<(f64, usize)>,
    kills: AtomicUsize,
}

fn main() {
    let mut text = String::new();
    io::stdin()
        .read_to_string(&mut text)
        .expect("stdin can be read");
    let world = input::read(&text);
    let started = Instant::now();
    let waves = waves(&world);
    let threads = std::env::args().nth(1).and_then(|count| count.parse().ok());
    let workers = threads
        .unwrap_or_else(|| thread::available_parallelism().map_or(1, |count| count.get()))
        .min(world.plans.len().max(1));
    let next = AtomicUsize::new(0);
    let mut lines = vec![String::new(); world.plans.len()];
    thread::scope(|scope| {
        let handles: Vec<_> = (0..workers)
            .map(|_| scope.spawn(|| work(&world, &waves, &next)))
            .collect();
        for handle in handles {
            for (plan, line) in handle.join().expect("a worker finishes") {
                lines[plan] = line;
            }
        }
    });
    let took = started.elapsed().as_secs_f64();
    eprintln!(
        "{} plans in {took:.3} s on {workers} threads",
        world.plans.len()
    );
    let mut out = io::stdout().lock();
    for line in lines {
        writeln!(out, "{line}").expect("stdout can be written");
    }
}

/// The rounds of the input, first to last.
fn waves(world: &World) -> Vec<Wave> {
    let mut numbers: Vec<usize> = world.groups.iter().map(|group| group.round).collect();
    numbers.sort_unstable();
    numbers.dedup();
    let wave = |number| {
        let mut coming: Vec<(f64, usize)> = Vec::new();
        for group in world.groups.iter().filter(|group| group.round == number) {
            let gap = (group.end - group.start) / (group.count.max(2) - 1) as f64;
            coming.extend((0..group.count).map(|one| (group.start + gap * one as f64, group.kind)));
        }
        coming.sort_by(|a, b| a.0.total_cmp(&b.0));
        Wave {
            number,
            coming,
            kills: AtomicUsize::new(0),
        }
    };
    numbers.into_iter().map(wave).collect()
}

/// Plays plans until none are left. Returns the line to print for each.
///
/// With a limit on lives, the rounds that finished off most plans so far go first. A plan that is
/// out of lives is dropped there, so what it loses in the other rounds is not printed.
fn work(world: &World, waves: &[Wave], next: &AtomicUsize) -> Vec<(usize, String)> {
    let mut round = round::Round::new(world);
    let (mut done, mut order) = (Vec::new(), (0..waves.len()).collect::<Vec<_>>());
    loop {
        let plan = next.fetch_add(1, Ordering::Relaxed);
        if plan >= world.plans.len() {
            return done;
        }
        if world.lives.is_some() {
            order
                .sort_by_cached_key(|&wave| usize::MAX - waves[wave].kills.load(Ordering::Relaxed));
        }
        let mut left = world.lives.unwrap_or(f64::INFINITY);
        let mut results = Vec::with_capacity(waves.len());
        for &wave in &order {
            let wave = &waves[wave];
            let units: Vec<_> = world.plans[plan]
                .iter()
                .map(|&unit| &world.units[unit])
                .filter(|unit| unit.from <= wave.number && wave.number <= unit.to)
                .collect();
            let lost = round.play(&wave.coming, &units, left);
            results.push((wave.number, lost));
            left -= lost;
            if left <= 0.0 {
                wave.kills.fetch_add(1, Ordering::Relaxed);
                break;
            }
        }
        results.sort_unstable_by_key(|&(number, _)| number);
        let line: Vec<String> = results
            .iter()
            .map(|(number, lost)| format!("{number}:{lost}"))
            .collect();
        done.push((plan, line.join(" ")));
    }
}
