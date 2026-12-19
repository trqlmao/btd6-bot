//! Plays rounds against defences and says what leaks.
//!
//! Bloons are points that move along a track; a tower sees stretches of it
//! and hits the bloon that is furthest along, and others close to it.
//! Projectiles arrive at once. Slows, knockback and abilities are left out.
//!
//! Reads lines of numbers on stdin, in this order (see rules/simulator.py):
//!
//! ```text
//! span S                                   track length one shot can spread over
//! bloon HEALTH SPEED CAMO PROPERTIES BLIMP CERAMIC CHILD...
//! path LENGTH
//! group ROUND BLOON COUNT START END        seconds
//! plan                                     a new defence; what follows belongs to it
//! unit FROM TO                             a tower as it is in rounds FROM to TO
//! sees PATH A B                            a stretch of a path it sees
//! weapon COOLDOWN CAMO
//! hit DAMAGE BLIMP_BONUS CERAMIC_BONUS TARGETS IMMUNE EVERY
//! ```
//!
//! Prints a line per plan: the lives each round costs, as ROUND:LIVES.

use std::io::{self, Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;

const STEP: f64 = 1.0 / 30.0;
const LONGEST: f64 = 600.0;

struct Kind {
    health: f64,
    speed: f64,
    camo: bool,
    properties: u32,
    blimp: bool,
    ceramic: bool,
    children: Vec<usize>,
    lives: f64,
}

struct Group {
    round: usize,
    kind: usize,
    count: usize,
    start: f64,
    end: f64,
}

struct Hit {
    damage: f64,
    blimp: f64,
    ceramic: f64,
    targets: usize,
    immune: u32,
    every: f64,
}

struct Weapon {
    cooldown: f64,
    camo: bool,
    hits: Vec<Hit>,
}

struct Unit {
    from: usize,
    to: usize,
    sees: Vec<(usize, f64, f64)>,
    weapons: Vec<Weapon>,
}

#[derive(Default)]
struct World {
    span: f64,
    kinds: Vec<Kind>,
    paths: Vec<f64>,
    groups: Vec<Group>,
    plans: Vec<Vec<Unit>>,
}

#[derive(Clone, Copy)]
struct Bloon {
    kind: usize,
    path: usize,
    at: f64,
    health: f64,
    burn: f64,
    every: f64,
    next_burn: f64,
}

impl Bloon {
    fn new(kind: usize, path: usize, at: f64, world: &World) -> Self {
        let health = world.kinds[kind].health;
        Self {
            kind,
            path,
            at,
            health,
            burn: 0.0,
            every: 0.0,
            next_burn: f64::INFINITY,
        }
    }
}

/// Takes `damage` off bloon `index`. What is left over goes on to its children, except from a blimp.
fn strike(bloons: &mut Vec<Bloon>, index: usize, damage: f64, world: &World) {
    bloons[index].health -= damage;
    if bloons[index].health > 0.0 {
        return;
    }
    let gone = bloons[index];
    bloons[index].health = f64::NEG_INFINITY; // swept out at the end of the step
    let kind = &world.kinds[gone.kind];
    let over = if kind.blimp { 0.0 } else { -gone.health };
    for (number, &child) in kind.children.iter().enumerate() {
        bloons.push(Bloon::new(
            child,
            gone.path,
            (gone.at - number as f64).max(0.0),
            world,
        ));
        if over > 0.0 {
            let last = bloons.len() - 1;
            strike(bloons, last, over, world);
        }
    }
}

fn worth(hit: &Hit, kind: &Kind) -> f64 {
    if hit.immune & kind.properties != 0 {
        return 0.0;
    }
    hit.damage
        + if kind.blimp { hit.blimp } else { 0.0 }
        + if kind.ceramic { hit.ceramic } else { 0.0 }
}

/// Fires a weapon once. Returns whether there was anything to shoot at.
fn fire(
    unit: &Unit,
    weapon: &Weapon,
    bloons: &mut Vec<Bloon>,
    now: f64,
    world: &World,
    near: &mut Vec<(f64, usize)>,
) -> bool {
    let mut first: Option<usize> = None;
    for (index, bloon) in bloons.iter().enumerate() {
        if !bloon.health.is_finite() || (world.kinds[bloon.kind].camo && !weapon.camo) {
            continue;
        }
        let seen = unit
            .sees
            .iter()
            .any(|&(path, a, b)| path == bloon.path && a <= bloon.at && bloon.at <= b);
        if seen && first.is_none_or(|best| bloon.at > bloons[best].at) {
            first = Some(index);
        }
    }
    let Some(first) = first else { return false };
    let (path, at) = (bloons[first].path, bloons[first].at);
    for hit in &weapon.hits {
        near.clear();
        if hit.targets == 1 {
            near.push((0.0, first));
        } else {
            for (index, bloon) in bloons.iter().enumerate() {
                let away = (bloon.at - at).abs();
                let hidden = world.kinds[bloon.kind].camo && !weapon.camo;
                if bloon.health.is_finite() && bloon.path == path && away <= world.span && !hidden {
                    near.push((away, index));
                }
            }
            if near.len() > hit.targets {
                near.select_nth_unstable_by(hit.targets - 1, |a, b| a.0.total_cmp(&b.0));
                near.truncate(hit.targets);
            }
        }
        for &(_, index) in near.iter() {
            if !bloons[index].health.is_finite() {
                continue;
            }
            let damage = worth(hit, &world.kinds[bloons[index].kind]);
            if damage <= 0.0 {
                continue;
            }
            if hit.every > 0.0 {
                let bloon = &mut bloons[index];
                if bloon.burn <= damage {
                    if bloon.burn == 0.0 {
                        bloon.next_burn = now + hit.every;
                    }
                    (bloon.burn, bloon.every) = (damage, hit.every);
                }
            } else {
                strike(bloons, index, damage, world);
            }
        }
    }
    true
}

/// Plays one round. Returns the lives it costs.
fn play(world: &World, round: usize, units: &[&Unit]) -> f64 {
    let mut coming: Vec<(f64, usize)> = Vec::new();
    for group in world.groups.iter().filter(|group| group.round == round) {
        let gap = (group.end - group.start) / (group.count.max(2) - 1) as f64;
        coming
            .extend((0..group.count).map(|number| (group.start + gap * number as f64, group.kind)));
    }
    coming.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut ready: Vec<Vec<f64>> = units
        .iter()
        .map(|unit| vec![0.0; unit.weapons.len()])
        .collect();
    let (mut bloons, mut near) = (Vec::<Bloon>::with_capacity(512), Vec::new());
    let (mut sent, mut now, mut lost) = (0, 0.0, 0.0);
    while (sent < coming.len() || !bloons.is_empty()) && now < LONGEST {
        while sent < coming.len() && coming[sent].0 <= now {
            bloons.push(Bloon::new(
                coming[sent].1,
                sent % world.paths.len(),
                0.0,
                world,
            ));
            sent += 1;
        }
        for (unit, ready) in units.iter().zip(&mut ready) {
            for (weapon, ready) in unit.weapons.iter().zip(ready) {
                while *ready <= now {
                    if !fire(unit, weapon, &mut bloons, now, world, &mut near) {
                        *ready = now + STEP;
                        break;
                    }
                    *ready = ready.max(now - STEP) + weapon.cooldown;
                }
            }
        }
        for index in 0..bloons.len() {
            if bloons[index].next_burn <= now && bloons[index].health.is_finite() {
                bloons[index].next_burn += bloons[index].every;
                let burn = bloons[index].burn;
                strike(&mut bloons, index, burn, world);
            }
        }
        now += STEP;
        bloons.retain_mut(|bloon| {
            if !bloon.health.is_finite() {
                return false;
            }
            bloon.at += world.kinds[bloon.kind].speed * STEP;
            let through = bloon.at >= world.paths[bloon.path];
            if through {
                lost += world.kinds[bloon.kind].lives;
            }
            !through
        });
    }
    lost
}

fn read(text: &str) -> World {
    let mut world = World::default();
    for line in text.lines() {
        let mut words = line.split_ascii_whitespace();
        let Some(what) = words.next() else { continue };
        let n: Vec<f64> = words
            .map(|word| {
                word.parse()
                    .unwrap_or_else(|_| panic!("not a number in: {line}"))
            })
            .collect();
        match what {
            "span" => world.span = n[0],
            "bloon" => world.kinds.push(Kind {
                health: n[0],
                speed: n[1],
                camo: n[2] != 0.0,
                properties: n[3] as u32,
                blimp: n[4] != 0.0,
                ceramic: n[5] != 0.0,
                children: n[6..].iter().map(|&child| child as usize).collect(),
                lives: 0.0,
            }),
            "path" => world.paths.push(n[0]),
            "group" => world.groups.push(Group {
                round: n[0] as usize,
                kind: n[1] as usize,
                count: n[2] as usize,
                start: n[3],
                end: n[4],
            }),
            "plan" => world.plans.push(Vec::new()),
            "unit" => {
                let unit = Unit {
                    from: n[0] as usize,
                    to: n[1] as usize,
                    sees: Vec::new(),
                    weapons: Vec::new(),
                };
                world.plans.last_mut().expect("a plan first").push(unit);
            }
            _ => {
                let unit = world
                    .plans
                    .last_mut()
                    .and_then(|plan| plan.last_mut())
                    .expect("a unit first");
                match what {
                    "sees" => unit.sees.push((n[0] as usize, n[1], n[2])),
                    "weapon" => unit.weapons.push(Weapon {
                        cooldown: n[0].max(0.005),
                        camo: n[1] != 0.0,
                        hits: Vec::new(),
                    }),
                    "hit" => unit
                        .weapons
                        .last_mut()
                        .expect("a weapon first")
                        .hits
                        .push(Hit {
                            damage: n[0],
                            blimp: n[1],
                            ceramic: n[2],
                            targets: (n[3] as usize).max(1),
                            immune: n[4] as u32,
                            every: n[5],
                        }),
                    _ => panic!("unknown line: {line}"),
                }
            }
        }
    }
    for kind in 0..world.kinds.len() {
        world.kinds[kind].lives = lives(&world.kinds, kind);
    }
    world
}

/// The lives a bloon costs: its health and that of everything inside it.
fn lives(kinds: &[Kind], kind: usize) -> f64 {
    kinds[kind].health
        + kinds[kind]
            .children
            .iter()
            .map(|&child| lives(kinds, child))
            .sum::<f64>()
}

fn main() {
    let mut text = String::new();
    io::stdin()
        .read_to_string(&mut text)
        .expect("stdin can be read");
    let world = read(&text);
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
                        let (plan, round) = (job / rounds.len(), rounds[job % rounds.len()]);
                        let units: Vec<&Unit> = world.plans[plan]
                            .iter()
                            .filter(|unit| unit.from <= round && round <= unit.to)
                            .collect();
                        done.push((job, play(&world, round, &units)));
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
