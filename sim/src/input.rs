//! The map, rounds, projectiles and defences, read from lines of numbers.
//!
//! ```text
//! bloon HEALTH SPEED CAMO PROPERTIES BLIMP CERAMIC RADIUS CHILD...
//! path                                            a track; its points follow
//! point X Y
//! group ROUND BLOON COUNT START END               seconds
//! shot MOVE SPEED LIFE RADIUS PIERCE TURN REHIT MEETS REFILLS   a projectile; MOVE counts through `Move`,
//!                                                 MEETS through `Meets`; its pierce REFILLS at each REHIT
//! hurt DAMAGE BLIMP_BONUS CERAMIC_BONUS IMMUNE    what its touch does
//! burn DAMAGE EVERY LIFE IMMUNE
//! slow FACTOR LIFE BLIMPS LAYERS FREEZES          LAYERS of a bloon it lasts for
//! heat PIERCE DAMAGE LIFE                         helps the other towers in its radius, which pop all
//! strip                                           takes camo off
//! makes WHEN SHOT COUNT ANGLE EVERY               projectiles it makes; WHEN counts through `When`
//! unit FROM TO X Y RANGE                          a tower as it is in rounds FROM to TO
//! sees PATH A B                                   a stretch of a path it sees
//! turbo COOLDOWN LIFE FACTOR DAMAGE               an ability that multiplies its cooldowns for a while
//! weapon COOLDOWN CAMO POPS_ALL SHOT COUNT ANGLE CRIT_EVERY CRIT_DAMAGE AIM ABILITY SPAN AFTER HOLD
//!                                                 AIM counts through `Aim`; with ABILITY it only fires
//!                                                 for SPAN seconds every ABILITY seconds, with AFTER
//!                                                 once the first weapon has fired that many times;
//!                                                 it stays silent for the first HOLD seconds
//! drops X Y                                       where weapons that aim at the track hit it
//! lives LIVES                                     a plan that loses this many is not played on
//! plan UNIT...                                    a defence, as the numbers of its units
//! ```
//!
//! `rules/simulator.py` writes them.

#[derive(Clone, Copy, PartialEq)]
pub enum Move {
    Still,
    Straight,
    Homing,
    Lobbed,
    Instant,
    Returning,
}

#[derive(Clone, Copy, PartialEq)]
pub enum When {
    Touch,
    End,
    Interval,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Meets {
    All,
    NoBlimps,
    OnlyBlimps,
    Nothing,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Aim {
    First,
    Last,
    Close,
    Strong,
    Track,
}

pub struct Heat {
    pub pierce: f64,
    pub damage: f64,
    pub life: f64,
}

pub struct Turbo {
    pub cooldown: f64,
    pub life: f64,
    pub factor: f64,
    pub damage: f64,
}

pub struct Kind {
    pub health: f64,
    pub speed: f64,
    pub camo: bool,
    pub properties: u32,
    pub blimp: bool,
    pub ceramic: bool,
    pub radius: f64,
    pub children: Vec<usize>,
    pub lives: f64,
}

#[derive(Default)]
pub struct Path {
    pub points: Vec<(f64, f64)>,
    pub along: Vec<f64>,
}

pub struct Group {
    pub round: usize,
    pub kind: usize,
    pub count: usize,
    pub start: f64,
    pub end: f64,
}

pub struct Hurt {
    pub damage: f64,
    pub blimp: f64,
    pub ceramic: f64,
    pub immune: u32,
}

pub struct Burn {
    pub damage: f64,
    pub every: f64,
    pub life: f64,
    pub immune: u32,
}

pub struct Slow {
    pub factor: f64,
    pub life: f64,
    pub blimps: bool,
    pub layers: u32,
    pub freezes: bool,
}

pub struct Makes {
    pub when: When,
    pub shot: usize,
    pub count: usize,
    pub angle: f64,
    pub every: f64,
}

pub struct Shot {
    pub moves: Move,
    pub speed: f64,
    pub life: f64,
    pub radius: f64,
    pub pierce: f64,
    pub turn: f64,
    pub rehit: f64,
    pub meets: Meets,
    pub refills: bool,
    pub heat: Option<Heat>,
    pub hurts: Vec<Hurt>,
    pub burns: Vec<Burn>,
    pub slows: Vec<Slow>,
    pub strips: bool,
    pub makes: Vec<Makes>,
}

pub struct Weapon {
    pub cooldown: f64,
    pub camo: bool,
    pub pops_all: bool,
    pub shot: usize,
    pub count: usize,
    pub angle: f64,
    pub crit_every: usize,
    pub crit_damage: f64,
    pub aim: Aim,
    pub ability: f64,
    pub span: f64,
    pub after: usize,
    pub hold: f64,
}

pub struct Unit {
    pub from: usize,
    pub to: usize,
    pub at: (f64, f64),
    pub range: f64,
    pub sees: Vec<(usize, f64, f64)>,
    pub weapons: Vec<Weapon>,
    pub turbo: Option<Turbo>,
    pub drops: (f64, f64),
}

#[derive(Default)]
pub struct World {
    pub kinds: Vec<Kind>,
    pub paths: Vec<Path>,
    pub groups: Vec<Group>,
    pub shots: Vec<Shot>,
    pub units: Vec<Unit>,
    pub plans: Vec<Vec<usize>>,
    pub lives: Option<f64>,
}

/// Reads the whole input. Panics with the line that makes no sense.
pub fn read(text: &str) -> World {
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
            "bloon" => world.kinds.push(Kind {
                health: n[0],
                speed: n[1],
                camo: n[2] != 0.0,
                properties: n[3] as u32,
                blimp: n[4] != 0.0,
                ceramic: n[5] != 0.0,
                radius: n[6],
                children: n[7..].iter().map(|&child| child as usize).collect(),
                lives: 0.0,
            }),
            "path" => world.paths.push(Path::default()),
            "point" => add_point(world.paths.last_mut().expect("a path first"), (n[0], n[1])),
            "group" => world.groups.push(Group {
                round: n[0] as usize,
                kind: n[1] as usize,
                count: n[2] as usize,
                start: n[3],
                end: n[4],
            }),
            "shot" => world.shots.push(Shot {
                moves: match n[0] as u32 {
                    0 => Move::Still,
                    1 => Move::Straight,
                    2 => Move::Homing,
                    3 => Move::Lobbed,
                    4 => Move::Instant,
                    _ => Move::Returning,
                },
                speed: n[1],
                life: n[2],
                radius: n[3],
                pierce: n[4],
                turn: n[5],
                rehit: n[6],
                meets: match n[7] as u32 {
                    0 => Meets::All,
                    1 => Meets::NoBlimps,
                    2 => Meets::OnlyBlimps,
                    _ => Meets::Nothing,
                },
                refills: n[8] != 0.0,
                heat: None,
                hurts: Vec::new(),
                burns: Vec::new(),
                slows: Vec::new(),
                strips: false,
                makes: Vec::new(),
            }),
            "hurt" | "burn" | "slow" | "strip" | "heat" | "makes" => {
                add_effect(world.shots.last_mut().expect("a shot first"), what, &n)
            }
            "lives" => world.lives = Some(n[0]),
            "plan" => world
                .plans
                .push(n.iter().map(|&unit| unit as usize).collect()),
            "unit" => world.units.push(Unit {
                from: n[0] as usize,
                to: n[1] as usize,
                at: (n[2], n[3]),
                range: n[4],
                sees: Vec::new(),
                weapons: Vec::new(),
                turbo: None,
                drops: (n[2], n[3]),
            }),
            "drops" => world.units.last_mut().expect("a unit first").drops = (n[0], n[1]),
            "turbo" => {
                let unit = world.units.last_mut().expect("a unit first");
                unit.turbo = Some(Turbo {
                    cooldown: n[0],
                    life: n[1],
                    factor: n[2],
                    damage: n[3],
                });
            }
            "sees" | "weapon" => {
                let unit = world.units.last_mut().expect("a unit first");
                if what == "sees" {
                    unit.sees.push((n[0] as usize, n[1], n[2]));
                } else {
                    unit.weapons.push(Weapon {
                        cooldown: n[0].max(0.005),
                        camo: n[1] != 0.0,
                        pops_all: n[2] != 0.0,
                        shot: n[3] as usize,
                        count: n[4] as usize,
                        angle: n[5],
                        crit_every: n[6] as usize,
                        crit_damage: n[7],
                        aim: match n[8] as u32 {
                            0 => Aim::First,
                            1 => Aim::Last,
                            2 => Aim::Close,
                            3 => Aim::Strong,
                            _ => Aim::Track,
                        },
                        ability: n[9],
                        span: n[10],
                        after: n[11] as usize,
                        hold: n[12],
                    });
                }
            }
            _ => panic!("unknown line: {line}"),
        }
    }
    for kind in 0..world.kinds.len() {
        world.kinds[kind].lives = lives(&world.kinds, kind);
    }
    world
}

fn add_point(path: &mut Path, point: (f64, f64)) {
    let along = match (path.points.last(), path.along.last()) {
        (Some(last), Some(along)) => along + (point.0 - last.0).hypot(point.1 - last.1),
        _ => 0.0,
    };
    path.points.push(point);
    path.along.push(along);
}

fn add_effect(shot: &mut Shot, what: &str, n: &[f64]) {
    match what {
        "hurt" => shot.hurts.push(Hurt {
            damage: n[0],
            blimp: n[1],
            ceramic: n[2],
            immune: n[3] as u32,
        }),
        "burn" => shot.burns.push(Burn {
            damage: n[0],
            every: n[1].max(0.01),
            life: n[2],
            immune: n[3] as u32,
        }),
        "strip" => shot.strips = true,
        "heat" => {
            shot.heat = Some(Heat {
                pierce: n[0],
                damage: n[1],
                life: n[2],
            });
        }
        "slow" => shot.slows.push(Slow {
            factor: n[0],
            life: n[1],
            blimps: n[2] != 0.0,
            layers: n[3] as u32,
            freezes: n[4] != 0.0,
        }),
        _ => shot.makes.push(Makes {
            when: match n[0] as u32 {
                0 => When::Touch,
                1 => When::End,
                _ => When::Interval,
            },
            shot: n[1] as usize,
            count: n[2] as usize,
            angle: n[3],
            every: n[4].max(0.016),
        }),
    }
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
