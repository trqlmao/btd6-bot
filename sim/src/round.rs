//! One round being played.

use crate::input::{Aim, Meets, Move, Path, Shot, Unit, Weapon, When, World};

const STEP: f64 = 1.0 / 60.0;
const LONGEST: f64 = 400.0; // seconds after which a round is given up
const CELL: f64 = 24.0; // side of a cell of the grid that bloons are looked up in
const COLUMNS: usize = 18;
const ROWS: usize = 14;
const MOST_SHOTS: usize = 4000; // projectiles in the air at which weapons hold their fire
const MADE_RANGE: f64 = 60.0; // how far projectiles made by others may go before they turn around
const FROZEN: u32 = 16; // the property a frozen bloon has on top of its own: sharp things do not hurt it
const BEHIND: f64 = 2.0; // distance between the bloons that come out of one
const BEHIND_IN_BLIMP: f64 = 6.0;

type Point = (f64, f64);

#[derive(Clone, Copy)]
struct Bloon {
    id: u32,
    kind: usize,
    path: usize,
    leg: usize,
    along: f64,
    at: Point,
    health: f64,
    camo: bool,
    burn: f64,
    burn_every: f64,
    burn_next: f64,
    burn_end: f64,
    slow: f64,
    slow_end: f64,
    slow_layers: u32,
    stop_end: f64,
    stop_layers: u32,
    frozen: bool,
}

impl Bloon {
    fn alive(&self) -> bool {
        self.health > 0.0
    }
}

/// What a projectile keeps from the weapon that sent it.
#[derive(Clone, Copy)]
struct Origin {
    camo: bool,
    pops_all: bool,
    crit: f64,
    damage: f64, // on top of its own
    pierce: f64,
}

/// When a weapon may fire again.
#[derive(Clone, Copy, Default)]
struct Timer {
    ready: f64,
    fired: usize,
    due: usize, // shots of the first weapon after which this one follows
    until: f64, // end of the ability it is part of
    again: f64,
}

/// What changes about a tower during a round.
#[derive(Default)]
struct State {
    timers: Vec<Timer>,
    heat_end: f64,
    heat_damage: f64,
    heat_pierce: f64,
    turbo_end: f64,
    turbo_ready: f64,
}

struct Flying {
    shot: usize,
    origin: Origin,
    at: Point,
    towards: Point,
    age: f64,
    life: f64,
    pierce: f64,
    next_make: f64,
    cleared: f64,
    hit: Vec<u32>,
}

pub struct Round<'a> {
    world: &'a World,
    bloons: Vec<Bloon>,
    flying: Vec<Flying>,
    made: Vec<Flying>,
    grid: Vec<Vec<u32>>,
    used: Vec<usize>, // the cells of the grid that hold bloons
    largest: f64,     // radius of the largest bloon in the grid
    tick: u32,
    now: f64,
    next_id: u32,
    spare: Vec<Vec<u32>>,
}

impl<'a> Round<'a> {
    pub fn new(world: &'a World) -> Self {
        Round {
            world,
            bloons: Vec::with_capacity(512),
            flying: Vec::new(),
            made: Vec::new(),
            grid: vec![Vec::new(); COLUMNS * ROWS],
            used: Vec::new(),
            largest: 0.0,
            tick: 0,
            now: 0.0,
            next_id: 0,
            spare: Vec::new(),
        }
    }

    /// Plays a round of the bloons in `coming`, given as (second, kind). Returns the lives it costs.
    ///
    /// It stops as soon as `most` lives are lost. A `Round` can play any number of them in turn.
    pub fn play(&mut self, coming: &[(f64, usize)], units: &[&Unit], most: f64) -> f64 {
        let world = self.world;
        self.bloons.clear();
        self.made.clear();
        for one in self.flying.drain(..) {
            self.spare.push(one.hit);
        }
        (self.tick, self.now, self.next_id) = (0, 0.0, 0);
        let mut states: Vec<State> = units
            .iter()
            .map(|unit| State {
                timers: unit
                    .weapons
                    .iter()
                    .map(|weapon| Timer {
                        ready: weapon.hold,
                        due: weapon.after,
                        ..Timer::default()
                    })
                    .collect(),
                ..State::default()
            })
            .collect();
        let (mut sent, mut lost, mut touched) = (0, 0.0, Vec::new());
        while (sent < coming.len() || !self.bloons.is_empty()) && self.now < LONGEST && lost < most
        {
            if self.bloons.is_empty() && self.flying.is_empty() {
                self.skip_to(coming[sent].0);
            }
            while sent < coming.len() && coming[sent].0 <= self.now {
                self.add(coming[sent].1, sent % world.paths.len(), 0.0);
                sent += 1;
            }
            self.shoot(units, &mut states);
            self.flying.append(&mut self.made);
            if !self.flying.is_empty() {
                self.fill_grid();
                let mut flying = std::mem::take(&mut self.flying);
                flying.retain_mut(|one| {
                    let on = self.fly(one, &mut touched);
                    if !on {
                        self.spare.push(std::mem::take(&mut one.hit));
                    }
                    on
                });
                self.flying = flying;
            }
            self.burn();
            self.tick += 1;
            self.now = f64::from(self.tick) * STEP;
            lost += self.walk();
        }
        lost
    }

    /// Goes on to the first step at or after `time`.
    fn skip_to(&mut self, time: f64) {
        self.tick = self.tick.max((time / STEP) as u32);
        self.now = f64::from(self.tick) * STEP;
        while self.now < time {
            self.tick += 1;
            self.now = f64::from(self.tick) * STEP;
        }
    }

    fn shoot(&mut self, units: &[&Unit], states: &mut [State]) {
        let now = self.now;
        for number in 0..units.len() {
            let unit = units[number];
            if let Some(turbo) = &unit.turbo
                && states[number].turbo_ready <= now
                && unit
                    .weapons
                    .first()
                    .is_some_and(|weapon| self.target(unit, weapon).is_some())
            {
                states[number].turbo_end = now + turbo.life;
                states[number].turbo_ready = now + turbo.cooldown;
            }
            for (slot, weapon) in unit.weapons.iter().enumerate() {
                let state = &states[number];
                let timer = state.timers[slot];
                let early = weapon.after > 0 && state.timers[0].fired < timer.due;
                let resting = weapon.ability > 0.0 && timer.until <= now && timer.again > now;
                if timer.ready > now || early || resting || self.flying.len() >= MOST_SHOTS {
                    continue;
                }
                let Some(target) = self.target(unit, weapon) else {
                    continue;
                };
                let turbo = unit.turbo.as_ref().filter(|_| state.turbo_end > now);
                let heated = state.heat_end > now;
                let fired = timer.fired + 1;
                let crit = weapon.crit_every > 0 && fired.is_multiple_of(weapon.crit_every);
                let origin = Origin {
                    camo: weapon.camo,
                    pops_all: weapon.pops_all || heated,
                    crit: if crit { weapon.crit_damage } else { 0.0 },
                    damage: turbo.map_or(0.0, |turbo| turbo.damage)
                        + if heated { state.heat_damage } else { 0.0 },
                    pierce: if heated { state.heat_pierce } else { 0.0 },
                };
                let cooldown = weapon.cooldown * turbo.map_or(1.0, |turbo| turbo.factor);
                let due = states[number].timers[0].fired + weapon.after;
                let timer = &mut states[number].timers[slot];
                if weapon.ability > 0.0 && timer.until <= now {
                    (timer.until, timer.again) = (now + weapon.span, now + weapon.ability);
                }
                timer.ready = timer.ready.max(now - STEP) + cooldown;
                (timer.fired, timer.due) = (fired, due);
                if let Some(heat) = &self.world.shots[weapon.shot].heat {
                    let reach = self.world.shots[weapon.shot].radius;
                    for (index, (other, state)) in units.iter().zip(states.iter_mut()).enumerate() {
                        let away = (other.at.0 - unit.at.0).hypot(other.at.1 - unit.at.1);
                        if index != number && away <= reach {
                            state.heat_end = now + heat.life;
                            (state.heat_damage, state.heat_pierce) = (heat.damage, heat.pierce);
                        }
                    }
                }
                let target = if weapon.aim == Aim::Track {
                    unit.drops
                } else {
                    self.bloons[target].at
                };
                self.send(
                    (weapon.shot, weapon.count, weapon.angle),
                    origin,
                    unit.at,
                    target,
                    unit.range,
                );
            }
        }
    }

    /// The bloon a weapon shoots at: of those in sight the one its aim puts before the others.
    fn target(&self, unit: &Unit, weapon: &Weapon) -> Option<usize> {
        let mut found: Option<(usize, (f64, f64))> = None;
        for (index, bloon) in self.bloons.iter().enumerate() {
            if !bloon.alive() || (bloon.camo && !weapon.camo) {
                continue;
            }
            let rank = match weapon.aim {
                Aim::First | Aim::Track => (bloon.along, 0.0),
                Aim::Last => (-bloon.along, 0.0),
                Aim::Close => (-(bloon.at.0 - unit.at.0).hypot(bloon.at.1 - unit.at.1), 0.0),
                Aim::Strong => (self.world.kinds[bloon.kind].lives, bloon.along),
            };
            if found.is_some_and(|(_, best)| rank <= best) {
                continue;
            }
            let seen = |&(path, a, b): &(usize, f64, f64)| {
                path == bloon.path && a <= bloon.along && bloon.along <= b
            };
            if unit.sees.iter().any(seen) {
                found = Some((index, rank));
            }
        }
        found.map(|(index, _)| index)
    }

    /// Sends off projectiles, given as (shot, count, angle), from `at` towards `target`.
    fn send(
        &mut self,
        (shot, count, angle): (usize, usize, f64),
        origin: Origin,
        at: Point,
        target: Point,
        range: f64,
    ) {
        let model = &self.world.shots[shot];
        let ahead = direction(at, target);
        for number in 0..count {
            let full = angle >= 359.0;
            let steps = if full { count } else { count - 1 }.max(1) as f64;
            let off = if count == 1 {
                0.0
            } else {
                angle * (number as f64 / steps - if full { 0.0 } else { 0.5 })
            };
            let mut towards = turned(ahead, off);
            let (mut from, mut life) = (at, model.life);
            match model.moves {
                Move::Lobbed => {
                    let speed = (target.0 - at.0).hypot(target.1 - at.1) / life;
                    towards = (towards.0 * speed, towards.1 * speed);
                }
                Move::Instant => from = target,
                Move::Returning => life = 2.0 * range / model.speed.max(1.0),
                _ => {}
            }
            let mut hit = self.spare.pop().unwrap_or_default();
            hit.clear();
            self.made.push(Flying {
                shot,
                origin,
                at: from,
                towards,
                age: 0.0,
                life,
                pierce: model.pierce + origin.pierce,
                next_make: 0.0,
                cleared: 0.0,
                hit,
            });
        }
    }

    /// Moves a projectile for a step and lets it touch what it meets. Returns whether it flies on.
    fn fly(&mut self, flying: &mut Flying, touched: &mut Vec<(f64, u32)>) -> bool {
        let model = &self.world.shots[flying.shot];
        let before = flying.at;
        self.advance(flying, model);
        if model.rehit > 0.0 && flying.age - flying.cleared >= model.rehit {
            flying.cleared = flying.age;
            flying.hit.clear();
            if model.refills {
                flying.pierce = model.pierce + flying.origin.pierce;
            }
        }
        for makes in model
            .makes
            .iter()
            .filter(|makes| makes.when == When::Interval)
        {
            if flying.age < flying.next_make {
                continue;
            }
            flying.next_make = flying.age + makes.every;
            if let Some(target) = self.nearest(flying) {
                self.send(
                    (makes.shot, makes.count, makes.angle),
                    flying.origin,
                    flying.at,
                    target,
                    MADE_RANGE,
                );
            }
        }
        self.meet(flying, model, before, touched);
        for &(_, index) in touched.iter() {
            if flying.pierce < 1.0 {
                break;
            }
            let index = index as usize;
            if !self.bloons[index].alive() {
                continue;
            }
            flying.pierce -= 1.0;
            let bloon = self.bloons[index];
            flying.hit.push(bloon.id);
            self.touch(model, flying.origin, index, &mut flying.hit);
            let from = if model.moves == Move::Instant {
                bloon.at
            } else {
                flying.at
            };
            self.make(model, When::Touch, flying, from);
        }
        if (flying.pierce >= 1.0 || model.refills) && flying.age < flying.life {
            return true;
        }
        self.make(model, When::End, flying, flying.at);
        false
    }

    /// Sends off what a projectile makes at one point of its life.
    fn make(&mut self, model: &Shot, when: When, flying: &Flying, from: Point) {
        let onward = (from.0 + flying.towards.0, from.1 + flying.towards.1);
        for makes in model.makes.iter().filter(|makes| makes.when == when) {
            self.send(
                (makes.shot, makes.count, makes.angle),
                flying.origin,
                from,
                onward,
                MADE_RANGE,
            );
        }
    }

    fn advance(&self, flying: &mut Flying, model: &Shot) {
        let mut speed = model.speed * STEP;
        match model.moves {
            Move::Still | Move::Instant => speed = 0.0,
            Move::Straight => {}
            Move::Lobbed => speed = STEP, // its direction holds its speed
            Move::Returning => {
                if flying.age >= flying.life / 2.0 {
                    speed = -speed;
                }
            }
            Move::Homing => {
                if let Some(target) = self.nearest(flying) {
                    let (way, wanted) = (flying.towards, direction(flying.at, target));
                    let off = (way.0 * wanted.1 - way.1 * wanted.0)
                        .atan2(way.0 * wanted.0 + way.1 * wanted.1);
                    let most = model.turn * STEP;
                    flying.towards = turned(way, off.to_degrees().clamp(-most, most));
                }
            }
        }
        flying.at.0 += flying.towards.0 * speed;
        flying.at.1 += flying.towards.1 * speed;
        flying.age += STEP;
    }

    /// The living bloon nearest to a projectile that it has not touched.
    fn nearest(&self, flying: &Flying) -> Option<Point> {
        let mut best = (f64::INFINITY, None);
        for bloon in &self.bloons {
            let away = (bloon.at.0 - flying.at.0).powi(2) + (bloon.at.1 - flying.at.1).powi(2);
            let hidden = bloon.camo && !flying.origin.camo;
            if away < best.0 && bloon.alive() && !hidden && !flying.hit.contains(&bloon.id) {
                best = (away, Some(bloon.at));
            }
        }
        best.1
    }

    /// Lists in `touched` the bloons a projectile met on its way from `before`, in the order it met them.
    fn meet(&self, flying: &Flying, model: &Shot, before: Point, touched: &mut Vec<(f64, u32)>) {
        touched.clear();
        if model.meets == Meets::Nothing {
            return;
        }
        let reach = model.radius + self.largest;
        let (left, top) = cell(
            before.0.min(flying.at.0) - reach,
            before.1.min(flying.at.1) - reach,
        );
        let (right, bottom) = cell(
            before.0.max(flying.at.0) + reach,
            before.1.max(flying.at.1) + reach,
        );
        for row in top..=bottom {
            for column in left..=right {
                for &index in &self.grid[row * COLUMNS + column] {
                    let bloon = &self.bloons[index as usize];
                    let kind = &self.world.kinds[bloon.kind];
                    let near = model.radius + kind.radius;
                    let spared = match model.meets {
                        Meets::NoBlimps => kind.blimp,
                        Meets::OnlyBlimps => !kind.blimp,
                        _ => false,
                    };
                    if !bloon.alive()
                        || spared
                        || (bloon.camo && !flying.origin.camo)
                        || off_line(bloon.at, before, flying.at) > near * near
                        || flying.hit.contains(&bloon.id)
                    {
                        continue;
                    }
                    let away = (bloon.at.0 - before.0).powi(2) + (bloon.at.1 - before.1).powi(2);
                    touched.push((away, index));
                }
            }
        }
        touched.sort_unstable_by(|a, b| a.0.total_cmp(&b.0));
    }

    /// What one projectile's touch does to a bloon.
    fn touch(&mut self, shot: &Shot, origin: Origin, index: usize, hit: &mut Vec<u32>) {
        let (now, kind) = (self.now, &self.world.kinds[self.bloons[index].kind]);
        let frozen = self.bloons[index].frozen && self.bloons[index].stop_end > now;
        let properties = kind.properties | if frozen { FROZEN } else { 0 };
        let hurts = |immune: u32| origin.pops_all || immune & properties == 0;
        let bloon = &mut self.bloons[index];
        bloon.camo &= !shot.strips;
        for slow in shot.slows.iter().filter(|slow| slow.blimps || !kind.blimp) {
            if slow.factor == 0.0 {
                bloon.frozen = slow.freezes || (bloon.frozen && bloon.stop_end > now);
                bloon.stop_end = bloon.stop_end.max(now + slow.life);
                bloon.stop_layers = slow.layers;
                continue;
            }
            let running = if bloon.slow_end > now {
                bloon.slow
            } else {
                1.0
            };
            if slow.factor <= running {
                bloon.slow = slow.factor;
                bloon.slow_layers = slow.layers;
                bloon.slow_end = bloon.slow_end.max(now + slow.life);
            }
        }
        for burn in shot.burns.iter().filter(|burn| hurts(burn.immune)) {
            let on_fire = bloon.burn_end > now;
            if on_fire && burn.damage / burn.every < bloon.burn / bloon.burn_every {
                continue;
            }
            if !on_fire {
                bloon.burn_next = now + burn.every;
            }
            (bloon.burn, bloon.burn_every, bloon.burn_end) =
                (burn.damage, burn.every, now + burn.life);
        }
        let damage: f64 = shot
            .hurts
            .iter()
            .filter(|hurt| hurts(hurt.immune))
            .map(|hurt| {
                (hurt.damage + origin.damage).max(origin.crit)
                    + if kind.blimp { hurt.blimp } else { 0.0 }
                    + if kind.ceramic { hurt.ceramic } else { 0.0 }
            })
            .sum();
        if damage > 0.0 {
            self.strike(index, damage, Some(hit));
        }
    }

    /// Takes `damage` off a bloon. What is left over goes on to its children, except from a blimp.
    ///
    /// `hit` is what the projectile remembers: it does not touch the children of what it popped.
    fn strike(&mut self, index: usize, damage: f64, mut hit: Option<&mut Vec<u32>>) {
        self.bloons[index].health -= damage;
        let gone = self.bloons[index];
        if gone.alive() {
            return;
        }
        let kind = &self.world.kinds[gone.kind];
        let gap = if kind.blimp { BEHIND_IN_BLIMP } else { BEHIND };
        for (number, &child) in kind.children.iter().enumerate() {
            let new = self.add(
                child,
                gone.path,
                (gone.along - gap * number as f64).max(0.0),
            );
            if let Some(hit) = hit.as_deref_mut() {
                hit.push(self.bloons[new].id);
            }
            let bloon = &mut self.bloons[new];
            bloon.camo &= gone.camo;
            if kind.blimp {
                continue;
            }
            if gone.slow_layers > 1 {
                (bloon.slow, bloon.slow_end) = (gone.slow, gone.slow_end);
                bloon.slow_layers = gone.slow_layers - 1;
            }
            if gone.stop_layers > 1 {
                (bloon.stop_end, bloon.frozen) = (gone.stop_end, gone.frozen);
                bloon.stop_layers = gone.stop_layers - 1;
            }
            (bloon.burn, bloon.burn_every) = (gone.burn, gone.burn_every);
            (bloon.burn_next, bloon.burn_end) = (gone.burn_next, gone.burn_end);
            if gone.health < 0.0 {
                self.strike(new, -gone.health, hit.as_deref_mut());
            }
        }
    }

    fn burn(&mut self) {
        for index in 0..self.bloons.len() {
            let bloon = &mut self.bloons[index];
            if !bloon.alive() || bloon.burn_next > self.now {
                continue;
            }
            if bloon.burn_end < self.now {
                bloon.burn_next = f64::INFINITY;
                continue;
            }
            bloon.burn_next += bloon.burn_every;
            let damage = bloon.burn;
            self.strike(index, damage, None);
        }
    }

    /// Moves every bloon for a step and takes out what is popped or through. Returns the lives lost.
    fn walk(&mut self) -> f64 {
        let (world, now, mut lost) = (self.world, self.now, 0.0);
        self.bloons.retain_mut(|bloon| {
            if !bloon.alive() {
                return false;
            }
            let (kind, path) = (&world.kinds[bloon.kind], &world.paths[bloon.path]);
            if bloon.stop_end <= now {
                let slow = if bloon.slow_end > now {
                    bloon.slow
                } else {
                    1.0
                };
                bloon.along += kind.speed * STEP * slow;
            }
            let through = path.along.last().is_none_or(|&end| bloon.along >= end);
            if through {
                lost += kind.lives;
            } else {
                put(bloon, path);
            }
            !through
        });
        lost
    }

    fn add(&mut self, kind: usize, path: usize, along: f64) -> usize {
        self.next_id += 1;
        let mut bloon = Bloon {
            id: self.next_id,
            kind,
            path,
            leg: 0,
            along,
            at: (0.0, 0.0),
            health: self.world.kinds[kind].health,
            camo: self.world.kinds[kind].camo,
            burn: 0.0,
            burn_every: 1.0,
            burn_next: f64::INFINITY,
            burn_end: 0.0,
            slow: 1.0,
            slow_end: 0.0,
            slow_layers: 0,
            stop_end: 0.0,
            stop_layers: 0,
            frozen: false,
        };
        put(&mut bloon, &self.world.paths[path]);
        self.bloons.push(bloon);
        self.bloons.len() - 1
    }

    fn fill_grid(&mut self) {
        for at in self.used.drain(..) {
            self.grid[at].clear();
        }
        self.largest = 0.0;
        for (index, bloon) in self.bloons.iter().enumerate() {
            let (column, row) = cell(bloon.at.0, bloon.at.1);
            let at = row * COLUMNS + column;
            if self.grid[at].is_empty() {
                self.used.push(at);
            }
            self.grid[at].push(index as u32);
            self.largest = self.largest.max(self.world.kinds[bloon.kind].radius);
        }
    }
}

/// Works out where a bloon is from how far along its path it is.
fn put(bloon: &mut Bloon, path: &Path) {
    while bloon.leg + 2 < path.along.len() && path.along[bloon.leg + 1] < bloon.along {
        bloon.leg += 1;
    }
    let (a, b) = (path.points[bloon.leg], path.points[bloon.leg + 1]);
    let (begin, end) = (path.along[bloon.leg], path.along[bloon.leg + 1]);
    let part = if end > begin {
        (bloon.along - begin) / (end - begin)
    } else {
        0.0
    };
    bloon.at = (a.0 + (b.0 - a.0) * part, a.1 + (b.1 - a.1) * part);
}

/// The cell of the grid a point lies in; what is off the grid counts to its edge.
fn cell(x: f64, y: f64) -> (usize, usize) {
    let column = ((x + CELL * COLUMNS as f64 / 2.0) / CELL).max(0.0) as usize;
    let row = ((y + CELL * ROWS as f64 / 2.0) / CELL).max(0.0) as usize;
    (column.min(COLUMNS - 1), row.min(ROWS - 1))
}

fn turned((x, y): Point, degrees: f64) -> Point {
    let (sin, cos) = degrees.to_radians().sin_cos();
    (x * cos - y * sin, x * sin + y * cos)
}

/// The vector of length 1 that points from one place to another.
fn direction(from: Point, to: Point) -> Point {
    let (x, y) = (to.0 - from.0, to.1 - from.1);
    let length = x.hypot(y);
    if length < 1e-9 {
        (1.0, 0.0)
    } else {
        (x / length, y / length)
    }
}

/// The squared distance from a point to the line between `a` and `b`.
fn off_line(point: Point, a: Point, b: Point) -> f64 {
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let length = dx * dx + dy * dy;
    let part = if length > 0.0 {
        (((point.0 - a.0) * dx + (point.1 - a.1) * dy) / length).clamp(0.0, 1.0)
    } else {
        0.0
    };
    let (x, y) = (point.0 - a.0 - part * dx, point.1 - a.1 - part * dy);
    x * x + y * y
}
