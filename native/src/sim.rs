//! 戦闘の本体（Python の `engine/` を写したもの）。計算の順番は Python の式と同じにしてある
//! （浮動小数の足す順・掛ける順を変えると値が変わる）。
//!
//! Modifier・スキル・バフ・実行中のものは `Sim` の配列に置いて番号で指す（フックの中から戦闘の状態を
//! 書き換えるので、参照を持ち合う形は借用規則に合わない）。コンテンツの振る舞いは `content` にある。

use crate::content::{Beh, Periodic, SBeh, St};
use crate::data::*;
use crate::fields::{FinalStat, WorkingStat};
use crate::rng::PyRandom;
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap};
use std::rc::Rc;

pub const EPS: f64 = 1e-9;
pub const INF: f64 = f64::INFINITY;

/// Python の max(a, b)（等しければ a）
#[inline] pub fn pmax(a: f64, b: f64) -> f64 { if b > a { b } else { a } }
/// Python の min(a, b)（等しければ a）
#[inline] pub fn pmin(a: f64, b: f64) -> f64 { if b < a { b } else { a } }

// フックのビット（Modifier）
pub const H_RAW: u32 = 1 << 0;
pub const H_FINAL: u32 = 1 << 1;
pub const H_ARAW: u32 = 1 << 2;
pub const H_AFINAL: u32 = 1 << 3;
pub const H_HIT: u32 = 1 << 4;
pub const H_CAST: u32 = 1 << 5;
pub const H_RGAIN: u32 = 1 << 6;
pub const H_RSPEND: u32 = 1 << 7;
pub const H_BSTART: u32 = 1 << 8;
pub const H_KILL: u32 = 1 << 9;
pub const H_ADJUST: u32 = 1 << 10;
pub const H_SETTLED: u32 = 1 << 11;

pub fn hook_bits(hooks: &[String]) -> u32 {
    let mut bits = 0;
    for h in hooks {
        bits |= match h.as_str() {
            "modify_raw" => H_RAW, "modify_final" => H_FINAL, "modify_settled" => H_SETTLED, "modify_active_raw" => H_ARAW,
            "modify_active_final" => H_AFINAL, "on_hit" => H_HIT, "on_cast" => H_CAST,
            "on_resource_gain" => H_RGAIN, "on_resource_spend" => H_RSPEND, "on_battle_start" => H_BSTART,
            "on_kill" => H_KILL, "adjust_target_bonuses" => H_ADJUST, _ => 0,
        };
    }
    bits
}

// ---------------------------------------------------------------- 種類

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum SkillType { None, Basic, Special, Mastery, Ultimate, Imagine, Other }

impl SkillType {
    pub fn parse(s: Option<&str>) -> SkillType {
        match s {
            None => SkillType::None, Some("basic") => SkillType::Basic, Some("special") => SkillType::Special,
            Some("mastery") => SkillType::Mastery, Some("ultimate") => SkillType::Ultimate,
            Some("imagine") => SkillType::Imagine, Some(_) => SkillType::Other,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Elem { Fire, Ice, Thunder, Light, Wind, Other }

impl Elem {
    pub fn parse(s: &str) -> Elem {
        match s { "fire" => Elem::Fire, "ice" => Elem::Ice, "thunder" => Elem::Thunder, "light" => Elem::Light,
                  "wind" => Elem::Wind, _ => Elem::Other }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Tag { Single, Area, Full }

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Scaling { Atk, Defense, Hp, SeasonStrength }

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Attack {
    pub ratio: f64,
    pub fixed: f64,
    pub delay: f64,
    pub at: Option<f64>,
    pub max_targets: Option<usize>,
    /// どの攻撃か（`attack is skill.attacks[0]` のような同一性の判定に使う）。上位8ビットが並び、下位が番号
    pub tag: u32,
}

pub const TAG_ATTACKS: u32 = 0;
pub const TAG_CHANNEL: u32 = 1 << 24;

pub fn read_attacks(list: &[serde_json::Value], tag_base: u32) -> Vec<Attack> {
    list.iter().enumerate().map(|(i, a)| Attack {
        ratio: vnum(&a["ratio"]),
        fixed: vnum(&a["fixed"]),
        delay: num(&a["delay"]).unwrap_or(0.0),
        at: num(&a["at"]),
        max_targets: num(&a["max_targets"]).map(|x| x as usize),
        tag: tag_base | i as u32,
    }).collect()
}

/// スキルの静的な値（クラスの属性。インスタンスで変わるものは `Skill` が持つ）
#[derive(Clone, Debug)]
pub struct SkillData {
    pub name: u32,
    pub stype: SkillType,
    pub chant: bool,
    pub cast_time: f64,
    pub chant_time: f64,
    pub fixed_cast_time: bool,
    pub recast: f64,
    pub charge_time: f64,
    pub max_charges: i32,
    pub use_delay: f64,
    pub hit_delay: f64,
    pub channel: bool,
    pub channel_interval: f64,
    pub channel_duration: Option<f64>,
    pub channel_first_delay: f64,
    pub channel_uses_attack_speed: bool,
    pub self_use_block: bool,
    pub attacks: Vec<Attack>,
    pub channel_attacks: Vec<Attack>,
    pub costs: Vec<(usize, f64)>,
    pub can_be_lucky: bool,
    pub tag: Tag,
    pub max_targets: Option<usize>,
    pub separate_target_hits: bool,
    pub falloff: Option<Vec<(usize, f64)>>,
    pub always_crit: bool,
    pub can_crit: bool,
    pub element: Option<Elem>,
    pub scaling: Scaling,
    pub luck_effect: bool,
    pub is_melee: bool,
    /// ダメージ型のマスタリースキルを使ったと数える派生スキルか（最後の一撃）
    pub used_as_mastery: bool,
    /// 召喚物の攻撃か（特殊攻撃のスタックが乗らない）
    pub by_summon: bool,
}

/// スキルのクラスの数（戦闘中に何度も読むもの。props を毎回引かないように）
#[derive(Clone, Debug, Default)]
pub struct SkillK {
    pub heal_rate: f64,
    pub frame_energy: f64,
    pub hp_conversion: f64,
    pub lifesteal: f64,
    pub lifesteal_duration: f64,
    pub duration: f64,
    pub hit_keep_time: f64,
    pub frame_energy_cost: f64,
    pub recast_speed: f64,
    pub fast_raw: f64,
    pub fast: f64,
    pub buff_delay: f64,
    pub follow_up_window: f64,
    pub payment_interval: f64,
    pub hits_per_spin: f64,
    pub end_lockout_lag: f64,
    pub end_lockout: f64,
    pub crit: f64,
    pub crit_raw: f64,
    pub end_recovery: f64,
    pub hp_gate: f64,
    pub cost_rate: f64,
    pub stamina_cost: f64,
}

impl SkillK {
    pub fn read(p: &Props) -> Self {
        SkillK {
            heal_rate: p.fd("HEAL_RATE", 0.0),
            frame_energy: p.fd("FRAME_ENERGY", 0.0),
            hp_conversion: p.fd("HP_CONVERSION", 0.0),
            lifesteal: p.fd("LIFESTEAL", 0.0),
            lifesteal_duration: p.fd("LIFESTEAL_DURATION", 0.0),
            duration: p.fd("duration", 0.0),
            hit_keep_time: p.fd("HIT_KEEP_TIME", 0.0),
            frame_energy_cost: p.fd("FRAME_ENERGY_COST", 0.0),
            recast_speed: p.fd("RECAST_SPEED", 0.0),
            fast_raw: p.fd("FAST_RAW", 0.0),
            fast: p.fd("FAST", 0.0),
            crit: p.fd("CRIT", 0.0),
            crit_raw: p.fd("CRIT_RAW", 0.0),
            buff_delay: p.fd("BUFF_DELAY", 0.0),
            follow_up_window: p.fd("FOLLOW_UP_WINDOW", 0.0),
            payment_interval: p.fd("PAYMENT_INTERVAL", 0.0),
            hits_per_spin: p.fd("HITS_PER_SPIN", 0.0),
            end_lockout_lag: p.fd("END_LOCKOUT_LAG", 0.0),
            end_lockout: p.fd("END_LOCKOUT", 0.0),
            end_recovery: p.fd("END_RECOVERY", 0.0),
            hp_gate: p.fd("HP_GATE", 0.0),
            cost_rate: p.fd("COST_RATE", 0.0),
            stamina_cost: p.fd("STAMINA_COST", 0.0),
        }
    }
}

#[derive(Clone)]
pub struct Skill {
    pub cls: u32,
    pub d: Rc<SkillData>,
    pub beh: SBeh,
    pub hooks: u32,
    pub in_character: bool,
    pub damage_weight: f64,
    pub flat_damage: Option<f64>,
    pub target_indices: Option<Rc<Vec<usize>>>,
    pub props: Rc<Props>,
    pub k: Rc<SkillK>,
}

impl Skill {
    pub fn uses_hit_fractions(&self) -> bool { self.d.attacks.iter().any(|a| a.at.is_some()) }
}

#[derive(Clone)]
pub struct ModEntry {
    pub beh: Beh,
    pub cls: u32,
    pub hooks: u32,
    pub affects_recast_speed: bool,
    pub stacks: f64,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ActivityKind { Cast, Chant, Channel }

#[derive(Clone, Copy)]
pub struct Activity {
    pub skill: usize,
    pub kind: ActivityKind,
    pub start_time: f64,
    pub end_time: Option<f64>,
    pub cancelled_in_cast: bool,
    pub tick_timing: Option<(f64, SkillTiming)>,
}

#[derive(Clone, Copy)]
pub struct SkillTiming {
    pub use_delay: f64,
    pub activation_time: f64,
    pub hit_delay: f64,
    pub channel_interval: f64,
    pub channel_duration: Option<f64>,
    pub channel_first_delay: f64,
    pub final_stat: Option<FinalStat>,
}

impl SkillTiming {
    pub fn busy_time(&self) -> f64 { self.use_delay + self.activation_time }
}

pub struct Ctx {
    pub skill: usize,
    pub attack: Option<Attack>,
    pub ws: WorkingStat,
    pub fs: FinalStat,
    pub luck_stat: Option<FinalStat>,
    /// 直前に計算したダメージのうち、幸運の一撃の部分（`DamageCalculator.luck_part`）
    pub luck_part: f64,
    pub crit_excess: Vec<(f64, f64, f64)>,
    // FinalStat.general_attack_speed_to: (行き先, しきい値, 1あたり)。行き先 0=skill_dmg_bonus 1=crimson_gauge_up
    pub speed_to: Vec<(u8, f64, f64)>,
    /// FinalStat.primary_rate_additions: (0=会心 1=ファスト 2=幸運 3=器用さ 4=万能, 量)
    pub primary_additions: Vec<(u8, f64)>,
    /// どのキャラクターのステータスで組むか（`NO_VIEW` は本来のキャラクター、それ以外は `Character.shadows` の番号）
    pub view: usize,
}

pub const NO_VIEW: usize = usize::MAX;

impl Ctx {
    pub fn new(skill: usize, attack: Option<Attack>) -> Self {
        Ctx { skill, attack, ws: WorkingStat::default(), fs: FinalStat::default(), luck_stat: None, luck_part: 0.0, crit_excess: Vec::new(), speed_to: Vec::new(), primary_additions: Vec::new(), view: NO_VIEW }
    }
}

#[derive(Clone)]
pub struct AttackResult {
    pub damage: f64,
    pub critical: bool,
    pub lucky: bool,
    /// `damage`（1体ぶん）のうち幸運の一撃の部分（複数の敵に当たったときも減衰しない）
    pub luck_damage: f64,
    pub target_damages: Option<Vec<f64>>,
    pub target_indices: Option<Vec<usize>>,
}

impl AttackResult {
    pub fn primary_damage(&self) -> f64 {
        match &self.target_damages { Some(d) if !d.is_empty() => d[0], _ => self.damage }
    }
}

#[derive(Clone, Copy)]
pub struct Active { pub modifier: usize, pub expire_time: f64 }

// ---------------------------------------------------------------- 対象

#[derive(Clone)]
pub struct TargetDef {
    pub max_hp: f64,
    pub invulnerable_ratio: f64,
    pub initial_ratio: f64,
    pub season_strength: Option<f64>,
    pub past_season: bool,
    pub count: usize,
    pub mortal: bool,
    pub judgment_echo_miss_chance: f64,
    pub elite: bool,
    pub boss: bool,
    pub season_defense: bool,
    /// スキルごとの当たる敵の数の上限（スキル名の番号, 体数）。`Skill.max_targets` の代わりに使う
    pub skill_reach: Vec<(u32, usize)>,
    /// HPが時間で減る対象: 最初のヒットからこの秒数で0まで減る（`Target.decline_seconds`）
    pub decline_seconds: Option<f64>,
}

/// 範囲タグ: 当たった体数 → 1体あたりの倍率（`target.area_falloff`）
pub fn area_falloff(reached: usize) -> f64 {
    match reached {
        0 => 0.0,
        1..=3 => 1.0,
        n => ((n - 2) as f64).powf(-0.3),
    }
}

/// 単体タグ: 当たった体数 → 2体目以降の1体あたりの倍率（`target.single_falloff_rate`）
pub fn single_falloff_rate(reached: usize) -> f64 {
    if reached <= 1 { 1.0 } else { pmax(0.2, 1.9 / reached as f64) }
}

pub struct TargetState {
    pub def: TargetDef,
    pub hps: Vec<f64>,
    pub defeated: Vec<bool>,
}

/// もう1体に当たるとしたときの倍率（`target.extra_target_rate`）
pub fn extra_target_rate(tag: Tag, reached: usize) -> f64 {
    match tag {
        Tag::Full => 1.0,
        Tag::Area => area_falloff(reached + 1) / area_falloff(reached.max(1)),
        Tag::Single => single_falloff_rate(reached + 1),
    }
}

impl TargetState {
    pub fn new(def: TargetDef) -> Self {
        let floor = def.max_hp * def.invulnerable_ratio;
        let start = pmax(floor, def.max_hp * def.initial_ratio);
        TargetState { hps: vec![start; def.count], defeated: vec![false; def.count], def }
    }
    pub fn multi(&self) -> bool { self.def.count > 1 || self.def.mortal }
    pub fn lead(&self) -> usize { self.defeated.iter().position(|d| !d).unwrap_or(0) }
    pub fn alive_count(&self) -> usize { self.defeated.iter().filter(|d| !**d).count() }
    pub fn alive_indices(&self) -> Vec<usize> { (0..self.def.count).filter(|&i| !self.defeated[i]).collect() }
    pub fn ratio_of(&self, i: usize) -> f64 { self.hps[i] / self.def.max_hp }
    pub fn hp(&self) -> f64 { self.hps[self.lead()] }
    pub fn floor(&self) -> f64 { self.def.max_hp * self.def.invulnerable_ratio }
    pub fn ratio(&self) -> f64 { self.hp() / self.def.max_hp }
    pub fn lost_ratio(&self) -> f64 { 1.0 - self.ratio() }
    /// そのスキルが当たる敵の数の上限（`TargetState.skill_limit`）
    pub fn skill_limit(&self, skill: &Skill) -> Option<usize> {
        match self.def.skill_reach.iter().find(|(name, _)| *name == skill.d.name) {
            Some(&(_, reach)) => Some(reach),
            None => skill.d.max_targets,
        }
    }
    pub fn struck_indices(&self, skill: &Skill, attack: Option<&Attack>) -> Vec<usize> {
        let alive: Vec<usize> = match &skill.target_indices {
            None => self.alive_indices(),
            Some(ix) => ix.iter().copied().filter(|&i| !self.defeated[i]).collect(),
        };
        let mut reached = alive.len();
        if let Some(l) = self.skill_limit(skill) { reached = reached.min(l); }
        if let Some(a) = attack { if let Some(l) = a.max_targets { reached = reached.min(l); } }
        alive[..reached].to_vec()
    }
    pub fn reach(&self, skill: &Skill, attack: Option<&Attack>) -> usize { self.struck_indices(skill, attack).len() }
    pub fn spread(&self, damage: f64, skill: &Skill, attack: Option<&Attack>, tag: Tag) -> Vec<f64> {
        let reached = self.reach(skill, attack);
        if reached == 0 { return Vec::new(); }
        match tag {
            Tag::Full => vec![damage; reached],
            Tag::Area => vec![damage * area_falloff(reached); reached],
            Tag::Single => {
                let (full, rate) = match &skill.d.falloff {
                    Some(table) => table[reached.min(table.len() - 1)],
                    None => (1, single_falloff_rate(reached)),
                };
                let full = full.min(reached);
                let mut out = vec![damage; full];
                out.extend(std::iter::repeat(damage * rate).take(reached - full));
                out
            }
        }
    }
    /// `TargetState.decline`
    pub fn decline(&mut self, elapsed: f64) {
        let Some(seconds) = self.def.decline_seconds else { return };
        let hp = pmax(self.floor(), self.def.max_hp * self.def.initial_ratio * (1.0 - elapsed / seconds));
        self.hps.fill(hp);
    }
    pub fn take(&mut self, damage: f64) -> f64 {
        if self.def.decline_seconds.is_some() { return 0.0; }
        let lead = self.lead();
        let before = self.hps[lead];
        self.hps[lead] = pmax(self.floor(), before - damage);
        before - self.hps[lead]
    }
    pub fn hit(&mut self, damages: &[f64], indices: &[usize]) -> usize {
        if self.def.decline_seconds.is_some() { return 0; }
        let mut kills = 0;
        let floor = self.floor();
        for (&index, &damage) in indices.iter().zip(damages.iter()) {
            self.hps[index] = pmax(floor, self.hps[index] - damage);
            if self.def.mortal && floor <= 0.0 && self.hps[index] <= 0.0 {
                self.defeated[index] = true;
                kills += 1;
            }
        }
        kills
    }
}

// ---------------------------------------------------------------- イベント

/// `rotation.CHANNEL_POLL`
const CHANNEL_POLL: f64 = 0.05;
/// 周回の上限（戦闘が打ち切られないとき）と、時間のかからない周が続いたときの間隔（`engine/rotation/rotation.py`）
const CYCLE_REPEATS: usize = 30;
const EMPTY_LAP_LIMIT: usize = 30;
const EMPTY_LAP_POLL: f64 = 0.05;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum EvType { Attack, SkillUse, ActStart, ActFinish, ChannelTick, BuffExpire, Periodic, RotationStep, AutoAssist }

/// キューに積むイベント（ヒープで何度も動かすので小さく持つ。攻撃・周期の効果は番号で指す）
#[derive(Clone)]
pub struct Event {
    pub time: f64,
    pub seq: u64,
    pub since: Option<f64>,
    pub skill: usize,
    pub index: usize,
    pub active: u32,
    pub activity: u32,
    pub payload: u32,
    pub accepted: u32,
    pub etype: EvType,
    pub free: bool,
}

pub const NONE32: u32 = u32::MAX;

/// 使用が受理されたときの数え上げ（押した回数・出た手の番号）
#[derive(Clone, Copy)]
pub struct Accepted { pub counted: bool, pub probe: Option<usize> }

impl Accepted {
    /// Event.accepted へ詰める（NONE32 は無し）
    pub fn pack(&self) -> u32 {
        let probe = self.probe.map_or(0x7fff_fffe, |p| p as u32);
        (probe << 1) | self.counted as u32
    }
    pub fn unpack(v: u32) -> Option<Accepted> {
        if v == NONE32 { return None; }
        let probe = v >> 1;
        Some(Accepted { counted: v & 1 != 0, probe: if probe == 0x7fff_fffe { None } else { Some(probe as usize) } })
    }
}

impl Event {
    pub fn new(time: f64, etype: EvType) -> Self {
        Event {
            time, seq: 0, since: None, skill: 0, index: 0, active: 0, activity: NONE32, payload: NONE32,
            accepted: NONE32, etype, free: false,
        }
    }
    pub fn activity(&self) -> Option<usize> { if self.activity == NONE32 { None } else { Some(self.activity as usize) } }
}

impl PartialEq for Event { fn eq(&self, other: &Self) -> bool { self.cmp(other) == Ordering::Equal } }
impl Eq for Event {}
impl PartialOrd for Event { fn partial_cmp(&self, other: &Self) -> Option<Ordering> { Some(self.cmp(other)) } }
impl Ord for Event {
    // BinaryHeap は最大を出すので、(時刻, 投入順) の逆順にする
    fn cmp(&self, other: &Self) -> Ordering {
        other.time.partial_cmp(&self.time).unwrap().then(other.seq.cmp(&self.seq))
    }
}

// ---------------------------------------------------------------- リキャスト

#[derive(Clone, Copy, Default)]
pub struct RecastState {
    pub cls: u32,
    pub charges: i32,
    pub recast_remaining: f64,
    pub charge_remaining: Option<f64>,
    /// リキャストの始まりを待っている間の、始まる時刻（RecastManager.hold）
    pub held_until: Option<f64>,
    pub skill: usize,
    pub rate: f64,
    pub rate_version: Option<u64>,
    pub rate_skill: usize,
}

impl RecastState {
    fn idle(&self) -> bool { self.recast_remaining <= 0.0 && self.charge_remaining.is_none() }
}

// ---------------------------------------------------------------- ローテーション

#[derive(Clone, Copy, Debug)]
pub enum Op { Lt, Le, Gt, Ge }

pub fn compare(op: Op, a: f64, b: f64) -> bool {
    match op { Op::Lt => a < b, Op::Le => a <= b, Op::Gt => a > b, Op::Ge => a >= b }
}

#[derive(Clone, Debug)]
pub enum Cond {
    Ready(usize),
    /// ラッシュのボタンが最後の一撃に派生しているか
    FinalStrikeReady,
    /// 「押す」が待てば出るか（`rotation_script.waitable`）
    Waitable(usize),
    /// 使えるか、待っても出ないと分かったか（`rotation_script.ready_or_hopeless`）
    ReadyOrHopeless(usize),
    Active(usize),
    ImagineExpired(usize),
    Channeling(u32),
    TargetPct(Op, f64),
    Psychoscope(Op, f64),
    Effect(Vec<u32>),
    EffectRemaining(Vec<u32>, Op, f64),
    EffectStacks(Vec<u32>, Op, f64),
    Resource(usize, Op, f64),
    ResourcePct(usize, Op, f64),
    Remaining(usize, Op, f64),
    Charges(usize, Op, f64),
    ChargeRemaining(usize, Op, f64),
    Buff(usize, Op, f64),
    Uses(usize, Op, f64),
    Not(Box<Cond>),
    And(Vec<Cond>),
    Or(Vec<Cond>),
    /// 1つも無い `and`/`or`
    Const(bool),
    Boiling,
    WaitRemaining(usize, f64),
    CancelReady(usize, f64),
    /// そのスキルのコストを今払えるか（`basic_cancel` が通常攻撃を押す前に見る）
    Affordable(usize),
    /// 双炎ランクS（双炎型の `formless_rank_s`）
    FormlessRankS,
    /// クリムゾンブロウに派生しているか（`crimson_blow_ready`）
    CrimsonBlowReady,
    /// スタミナを回復させてから判定する（双炎型の `_stamina_aware`）
    Regen(Box<Cond>),
}

/// 双炎型のオートアシストの優先順位で使う番号（`scenarios/formless_auto_assist` の `PRIORITY_*` の名前）。
/// crimson_blow は手順には書かず、spiral_blow（特殊攻撃）を有効にすると一緒に入る
pub const AUTO_SKILLS: [&str; AUTO_KEYS] = [
    "crimson_blow", "twin_rush", "spiral_blow", "@imagine1", "@imagine2", "axe_spiral", "burning_gear",
    "wrath_axe", "vortex_impact", "blazing_swing",
];
pub const AUTO_KEYS: usize = 10;
/// 有効なスキルごとの装備しているスキル（無効・装備していないものは None。クリムゾンブロウはスパイラルブロウ）
pub type AutoAssistSkills = [Option<usize>; AUTO_KEYS];

#[derive(Clone, Copy, Debug)]
pub enum CallKind { Crimson, WrathAxe, FinalStrike, CrimsonBlow, AxeTap }

#[derive(Clone, Debug)]
pub enum Action {
    /// skill: 押すスキル（None なら装備している通常攻撃）
    SkillUse { skill: usize, interrupt: bool, counted: bool, probe: Option<usize> },
    WaitUntil { cond: Cond, timeout: Option<f64>, poll: f64 },
    When { cond: Cond, action: Box<Action> },
    Guard { cond: Cond, count: usize, waits_for_idle: bool },
    Call(CallKind),
    /// 双炎型のオートアシストを入れる（有効なスキル）/切る（None）。`scenarios/formless_auto_assist.AutoAssistToggle`
    AutoAssist(Option<AutoAssistSkills>),
}

impl Action {
    pub fn waits_for_idle(&self) -> bool {
        match self {
            Action::SkillUse { interrupt, .. } => !*interrupt,
            Action::When { action, .. } => action.waits_for_idle(),
            Action::WaitUntil { .. } => false,
            Action::Guard { waits_for_idle, .. } => *waits_for_idle,
            Action::Call(_) => true,
            Action::AutoAssist(_) => false,
        }
    }
}

// ---------------------------------------------------------------- 戦闘の状態

#[derive(Clone, Copy, Default)]
pub struct Resource { pub current: f64, pub maximum: f64 }
impl Resource {
    pub fn percent(&self) -> f64 { if self.maximum != 0.0 { self.current / self.maximum * 100.0 } else { 0.0 } }
}

pub fn py_floordiv(vx: f64, wx: f64) -> f64 {
    let mut m = vx % wx;
    let mut div = (vx - m) / wx;
    if m != 0.0 && ((wx < 0.0) != (m < 0.0)) {
        m += wx;
        div -= 1.0;
    }
    let _ = m;
    if div != 0.0 {
        let mut floordiv = div.floor();
        if div - floordiv > 0.5 { floordiv += 1.0; }
        floordiv
    } else {
        0.0f64.copysign(vx / wx)
    }
}

/// `battle_helpers.Progress.take`
pub fn progress_take(value: &mut f64, amount: f64, step: f64) -> i64 {
    if step <= 0.0 { return 0; }
    *value += amount;
    let count = py_floordiv(*value, step) as i64;
    *value -= count as f64 * step;
    count
}

pub fn speed_rate(speed: f64) -> f64 { 1.0 + pmax(speed, -0.99) }
pub fn speed_apply(base: f64, speed: f64) -> f64 { if base <= 0.0 { 0.0 } else { base / speed_rate(speed) } }

// ---------------------------------------------------------------- キャラクター（戦闘をまたいで変わらない）

pub struct Conversion {
    pub crit_den: f64, pub fast_den: f64, pub luck_den: f64, pub mastery_den: f64, pub versatility_den: f64,
    pub element_den: f64, pub amp_den: f64, pub agility_to_fast: f64, pub crit_base: f64, pub luck_base: f64,
    pub mastery_base: f64,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum MainStat { Strength, Agility, Intellect }

pub struct Job {
    pub physical: bool,
    pub element: Elem,
    pub main_stat: Option<MainStat>,
    pub main_stat_rate: f64,
    pub fast_to_attack_speed: f64,
    pub fast_to_chant_speed: f64,
    pub mastery_element_bonus_rate: f64,
    pub endurance_to_hp_rate: f64,
    pub conv: Conversion,
    pub defense_physical: f64,
    pub defense_magic: f64,
    pub season_defense: Option<f64>,
    pub season_defense_den: f64,
    pub target_tags: Vec<(u32, Tag)>,
    pub flame_spin_overlap_drops: bool,
    /// 同時に存在できるフレイムスピンの数（0 なら上限なし）と、1つが残る秒（Season.flame_spin_max_active / lifetime）
    pub flame_spin_max_active: usize,
    pub flame_spin_lifetime: f64,
    pub imagine_buff_delay: f64,
}

/// 影のキャラクター: そのフィールドだけ増やした（または武器改造の効果を足した）キャラクターのステータス
pub struct Shadow {
    pub template: WorkingStat,
    pub raw: Vec<usize>,
    pub final_: Vec<usize>,
    pub settled: Vec<usize>,
}

pub struct Character {
    pub job: Job,
    pub classes: Classes,
    pub names: Names,
    pub working_template: WorkingStat,
    /// 影のキャラクター（`optimizer/stat_weights.py` の影の評価。ひな形と、ステータスのフックの並びだけが違う）
    pub shadows: Vec<Shadow>,
    pub mods: Vec<ModEntry>,
    pub skills: Vec<Skill>,
    /// キャラクターの Modifier のうちフックを上書きしているもの（並びは CharacterModifiers と同じ）
    pub raw: Vec<usize>, pub final_: Vec<usize>, pub settled: Vec<usize>, pub hit: Vec<usize>, pub cast: Vec<usize>, pub gain: Vec<usize>,
    pub spend: Vec<usize>, pub bstart: Vec<usize>, pub kill: Vec<usize>, pub adjust: Vec<usize>,
    /// 装備しているスキル（`character.skills` の並び）の `skills` での番号
    pub equipped: Vec<usize>,
    pub factor_modifiers: Vec<usize>,
    pub factors: Vec<usize>,
    pub abilities: Vec<usize>,
    pub equipment_modifiers: Vec<usize>,
    pub resource_names: Vec<String>,
    pub resources: Vec<Resource>,
    pub target: Option<TargetDef>,
    pub duration: f64,
    pub clock_from_first_hit: bool,
    /// 開始状態の双炎ランク（戦闘の条件の `start_formless_rank`。0 なら無し。`optimizer.battle.setup`）
    pub start_formless_rank: f64,
    /// 開幕と周回（手の番号は周をまたいで増え続ける。`rotation_action`）
    pub rotation: Vec<Action>,
    pub rotation_cycle: Vec<Action>,
    /// ローテーションの手順の数（一度も出ない手を数える `Sim.probed` の長さ）
    pub rotation_steps: usize,
    pub imagine_names: Vec<String>,
    pub content: crate::content::CharContent,
    /// クラスの番号 → 親のクラスの番号（`isinstance` に使う）
    pub ancestors: Vec<Vec<u32>>,
    /// `ancestors` をビットの表にしたもの（クラス × クラス）
    pub isa: Vec<u64>,
    pub isa_words: usize,
}

impl Character {
    /// `Rotation.action`
    pub fn rotation_action(&self, index: usize) -> &Action {
        let opening = self.rotation.len();
        if index < opening { &self.rotation[index] } else { &self.rotation_cycle[(index - opening) % self.rotation_cycle.len()] }
    }
    /// 装備しているスキルを名前で引く
    pub fn equipped_skill(&self, name: u32) -> Option<usize> {
        self.equipped.iter().copied().find(|&s| self.skills[s].d.name == name)
    }
}

/// 名前（スキルの名前など）の番号
#[derive(Default)]
pub struct Names { pub ids: HashMap<String, u32>, pub names: Vec<String> }
impl Names {
    pub fn intern(&mut self, name: &str) -> u32 {
        if let Some(&i) = self.ids.get(name) { return i; }
        let i = self.names.len() as u32;
        self.names.push(name.to_string());
        self.ids.insert(name.to_string(), i);
        i
    }
    pub fn get(&self, name: &str) -> Option<u32> { self.ids.get(name).copied() }
}

pub const NO_NAME: u32 = 0;

/// フックを呼ぶ Modifier の並び（たいてい少ないので配列に置く）
pub struct HookList { buf: [usize; 40], len: usize, more: Vec<usize> }

impl HookList {
    #[inline] pub fn new() -> Self { HookList { buf: [0; 40], len: 0, more: Vec::new() } }
    #[inline] pub fn push(&mut self, m: usize) {
        if self.len < 40 { self.buf[self.len] = m; } else { self.more.push(m); }
        self.len += 1;
    }
}

impl IntoIterator for HookList {
    type Item = usize;
    type IntoIter = std::iter::Chain<std::iter::Take<std::array::IntoIter<usize, 40>>, std::vec::IntoIter<usize>>;
    fn into_iter(self) -> Self::IntoIter {
        let n = self.len.min(40);
        self.buf.into_iter().take(n).chain(self.more)
    }
}

// ---------------------------------------------------------------- 1回の戦闘

pub struct ShadowAcc {
    pub base_total: f64,
    pub totals: Vec<f64>,
    pub ratios: Vec<f64>,
}

pub struct Sim<'a> {
    pub ch: &'a Character,
    pub mods: Vec<ModEntry>,
    pub skills: Vec<Skill>,
    pub actives: Vec<usize>,
    pub active_pool: Vec<Active>,
    pub activities: Vec<Activity>,

    pub time: f64,
    pub resources: Vec<Resource>,
    pub resources_registered: bool,
    pub activity: Option<usize>,
    pub busy_until: f64,
    pub last_pressed: Option<usize>,
    pub modifier_version: u64,
    pub target: Option<TargetState>,

    pub recasts: Vec<RecastState>,
    pub recast_index: crate::data::FxMap<u32, usize>,
    pub max_charge_bonus: crate::data::FxMap<u32, i32>,
    pub recast_time: f64,

    pub total_damage: f64,
    pub first_hit_time: Option<f64>,
    /// 今の周が始まった時刻と、時間のかからない周が続いた数（`rotation._Laps`）
    pub lap_started: Option<f64>,
    pub empty_laps: usize,
    pub uses: Vec<f64>,
    pub probed: Option<Vec<bool>>,
    pub attack_count: u64,
    /// スキル別の合計ダメージと回数（名前の番号 → (ダメージ, 回数, 幸運の一撃の回数, ダメージのうち幸運の一撃の分)。`detail` のときだけ）。並びは最初に記録した順
    pub skill_stats: Option<(Vec<u32>, crate::data::FxMap<u32, (f64, u64, u64, f64)>)>,
    /// 影の評価の積み上げ（`ShadowAttackResolver`）
    pub shadow_acc: Option<ShadowAcc>,
    /// 期待値の1本道（`Simulator(expected_damage=True)` で `sample_events=False`。`accumulate_events`）: 出来事を
    /// 抽選せず確率を積む。偽（既定）なら `Scenario.mean()` と同じ「ダメージだけ期待値・出来事は乱数」
    pub accumulate: bool,

    pub events: BinaryHeap<Event>,
    /// 予約した攻撃（Event.payload が指す）
    pub attack_pool: Vec<Attack>,
    /// 周期の効果と間隔（Event.payload が指す）
    pub periodic_pool: Vec<(Periodic, f64)>,
    pub seq: u64,
    /// キューに残っている、バフの失効・周期の効果以外のイベントの数（`battle_ongoing`）
    pub real_events: i64,

    pub seed: u64,
    pub streams: Vec<PyRandom>,
    pub stream_index: crate::data::FxMap<String, usize>,
    pub crit_streams: Vec<Option<(usize, usize)>>,

    pub st: St,
    pub trace: Option<Vec<String>>,
}

impl<'a> Sim<'a> {
    pub fn new(ch: &'a Character, seed: u64) -> Self {
        Sim {
            ch, mods: ch.mods.clone(), skills: ch.skills.clone(), actives: Vec::new(), active_pool: Vec::new(),
            activities: Vec::new(), time: 0.0, resources: ch.resources.clone(), resources_registered: true,
            activity: None, busy_until: 0.0, last_pressed: None, modifier_version: 0,
            target: ch.target.clone().map(TargetState::new),
            recasts: Vec::new(), recast_index: Default::default(), max_charge_bonus: Default::default(), recast_time: 0.0,
            total_damage: 0.0, first_hit_time: None, lap_started: None, empty_laps: 0, uses: vec![0.0; ch.skills.len()], probed: None,
            attack_count: 0, skill_stats: None, shadow_acc: None, accumulate: false,
            events: BinaryHeap::new(), attack_pool: Vec::new(), periodic_pool: Vec::new(), seq: 0, real_events: 0, seed, streams: Vec::new(),
            stream_index: Default::default(), crit_streams: vec![None; ch.names.names.len()], st: St::default(), trace: None,
        }
    }

    // ---- 乱数
    /// `battle_helpers.progress(state, key).take(amount, step)`
    pub fn take_progress(&mut self, key: &str, amount: f64, step: f64) -> i64 {
        let value = self.st.progress.entry(key.to_string()).or_insert(0.0);
        progress_take(value, amount, step)
    }

    /// `battle_helpers.roll_chance`: 確率で1回起きる事象の回数。期待値の1本道では確率を積み、1に届くごとに1回
    pub fn roll_chance(&mut self, chance: f64, key: &str) -> i64 {
        if chance <= 0.0 { return 0; }
        if self.accumulate { return self.take_progress(key, chance, 1.0); }
        if self.random(key) < chance { 1 } else { 0 }
    }

    /// `battle_helpers.outcome_events`: 会心・幸運の一撃を何回ぶんと数えるか（期待値の1本道では確率を積む）
    pub fn outcome_events(&mut self, happened: bool, probability: f64, key: &str) -> i64 {
        if !self.accumulate { return happened as i64; }
        self.take_progress(key, pmin(pmax(probability, 0.0), 1.0), 1.0)
    }

    /// `battle_helpers.lucky_events`（`key` は期待値の1本道のときだけ作る）
    pub fn lucky_events(&mut self, ctx: &Ctx, result: &AttackResult, key: impl FnOnce(&Self) -> String) -> i64 {
        if !self.accumulate { return result.lucky as i64; }
        let p = if ctx.fs.lucky_disabled { 0.0 } else { ctx.fs.luck };
        let key = key(self);
        self.outcome_events(result.lucky, p, &key)
    }

    /// `battle_helpers.critical_events`（必ず会心/会心しないスキルはその確率で積む）
    pub fn critical_events(&mut self, ctx: &Ctx, result: &AttackResult, key: impl FnOnce(&Self) -> String) -> i64 {
        if !self.accumulate { return result.critical as i64; }
        let d = &self.skills[ctx.skill].d;
        let p = if d.always_crit { 1.0 } else if !d.can_crit { 0.0 } else { ctx.fs.crit };
        let key = key(self);
        self.outcome_events(result.critical, p, &key)
    }

    pub fn stream(&mut self, key: &str) -> usize {
        if let Some(&i) = self.stream_index.get(key) { return i; }
        self.streams.push(PyRandom::new(&format!("{}/{}", self.seed, key)));
        let i = self.streams.len() - 1;
        self.stream_index.insert(key.to_string(), i);
        i
    }
    pub fn random(&mut self, key: &str) -> f64 {
        let i = self.stream(key);
        self.streams[i].random()
    }
    pub fn random_at(&mut self, stream: usize) -> f64 { self.streams[stream].random() }
    /// 用途の決まった乱数（`slot` ごとに流れの番号を覚えておく）
    #[inline]
    pub fn random_slot(&mut self, slot: usize, key: &str) -> f64 {
        let i = match self.st.stream_slots[slot] {
            Some(i) => i,
            None => { let i = self.stream(key); self.st.stream_slots[slot] = Some(i); i }
        };
        self.streams[i].random()
    }
    pub fn stream_slot(&mut self, slot: usize, key: &str) -> usize {
        match self.st.stream_slots[slot] {
            Some(i) => i,
            None => { let i = self.stream(key); self.st.stream_slots[slot] = Some(i); i }
        }
    }

    // ---- イベント
    pub fn schedule(&mut self, mut e: Event) {
        e.seq = self.seq;
        self.seq += 1;
        if e.etype != EvType::BuffExpire && e.etype != EvType::Periodic { self.real_events += 1; }
        self.events.push(e);
    }
    pub fn battle_ongoing(&self) -> bool { self.real_events > 0 }
    pub fn trigger_skill(&mut self, skill: usize, delay: f64) {
        let mut e = Event::new(self.time + delay, EvType::SkillUse);
        e.skill = skill;
        e.free = true;
        self.schedule(e);
    }
    pub fn schedule_periodic(&mut self, interval: f64, kind: Periodic, delay: Option<f64>) {
        let mut e = Event::new(self.time + delay.unwrap_or(interval), EvType::Periodic);
        self.periodic_pool.push((kind, interval));
        e.payload = (self.periodic_pool.len() - 1) as u32;
        self.schedule(e);
    }
    pub fn add_skill(&mut self, skill: Skill) -> usize {
        self.skills.push(skill);
        self.skills.len() - 1
    }
    pub fn add_mod(&mut self, entry: ModEntry) -> usize {
        self.mods.push(entry);
        self.mods.len() - 1
    }
    pub fn name_of(&self, skill: usize) -> u32 { self.skills[skill].d.name }

    // ---- 読み出し
    pub fn resource_percent(&self, r: usize) -> f64 {
        if self.resources_registered { self.resources[r].percent() } else { 0.0 }
    }
    pub fn resource_amount(&self, r: usize) -> f64 {
        if self.resources_registered { self.resources[r].current } else { 0.0 }
    }
    pub fn resource_is_full(&self, r: usize) -> bool {
        if !self.resources_registered { return false; }
        let x = self.resources[r];
        x.maximum > 0.0 && x.current >= x.maximum
    }
    #[inline]
    pub fn is_a(&self, cls: u32, base: u32) -> bool {
        if cls == base { return true; }
        let w = self.ch.isa_words;
        let (c, b) = (cls as usize, base as usize);
        if c >= self.ch.ancestors.len() || b >= w * 64 { return false; }
        (self.ch.isa[c * w + b / 64] >> (b % 64)) & 1 != 0
    }
    /// `count_active`: その型（の部分型）の有効なバフのスタック数の合計
    pub fn count_active(&self, base: u32) -> f64 {
        let mut total = 0.0;
        for &a in &self.actives {
            let m = &self.mods[self.active_pool[a].modifier];
            if self.is_a(m.cls, base) { total += m.stacks; }
        }
        total
    }
    pub fn has_active(&self, base: u32) -> bool {
        self.actives.iter().any(|&a| self.is_a(self.mods[self.active_pool[a].modifier].cls, base))
    }
    pub fn remaining_of(&self, bases: &[u32]) -> f64 {
        let mut best: Option<f64> = None;
        for &a in &self.actives {
            let x = self.active_pool[a];
            let cls = self.mods[x.modifier].cls;
            if bases.iter().any(|&b| self.is_a(cls, b)) {
                let r = x.expire_time - self.time;
                best = Some(match best { None => r, Some(b) => pmax(b, r) });
            }
        }
        best.unwrap_or(0.0)
    }

    // ---- リソース
    pub fn gain_resource(&mut self, name: usize, amount: f64) -> f64 {
        let r = &mut self.resources[name];
        let before = r.current;
        r.current = pmin(r.maximum, r.current + amount);
        let gained = r.current - before;
        let list = self.hook_list(&self.ch.gain, None, H_RGAIN);
        for m in list { self.mod_on_gain(m, name, gained); }
        gained
    }

    pub fn spend_resource(&mut self, name: usize, amount: f64) -> f64 {
        let r = &mut self.resources[name];
        let before = r.current;
        r.current = pmax(0.0, r.current - amount);
        let spent = before - r.current;
        let list = self.hook_list(&self.ch.spend, None, H_RSPEND);
        for m in list { self.mod_on_spend(m, name, spent); }
        spent
    }

    /// `gather_hook_modifiers`: キャラクターの並び＋（キャラクターに無ければ）使っているスキル＋有効なバフ。
    /// 返すのは Modifier の番号（スキルは `usize::MAX - スキル番号`）
    pub fn hook_list(&self, base: &[usize], skill: Option<usize>, bit: u32) -> HookList {
        let mut list = HookList::new();
        for &m in base { list.push(m); }
        if let Some(s) = skill {
            let sk = &self.skills[s];
            if !sk.in_character && sk.hooks & bit != 0 { list.push(usize::MAX - s); }
        }
        for &a in &self.actives {
            let m = self.active_pool[a].modifier;
            if self.mods[m].hooks & bit != 0 { list.push(m); }
        }
        list
    }

    // ---- ステータス（StatCalculator）
    pub fn final_stat(&self, skill: usize) -> FinalStat {
        let mut ctx = Ctx::new(skill, None);
        self.build_stat(&mut ctx);
        ctx.fs
    }

    pub fn build_stat(&self, ctx: &mut Ctx) {
        let raw = if ctx.view == NO_VIEW {
            ctx.ws = self.ch.working_template;
            &self.ch.raw
        } else {
            let shadow = &self.ch.shadows[ctx.view];
            ctx.ws = shadow.template;
            &shadow.raw
        };
        for &m in raw { self.mod_raw(m, ctx); }
        let skill = &self.skills[ctx.skill];
        if skill.hooks & H_RAW != 0 && !skill.in_character { self.skill_raw(ctx.skill, ctx); }
        for &a in &self.actives {
            let m = self.active_pool[a].modifier;
            if self.mods[m].hooks & H_RAW != 0 { self.mod_raw(m, ctx); }
        }
        for &a in &self.actives {
            let m = self.active_pool[a].modifier;
            if self.mods[m].hooks & H_ARAW != 0 { self.mod_active_raw(m, ctx); }
        }
        self.build_final(ctx);
    }

    fn against_boss(&self) -> bool {
        match &self.target { None => true, Some(t) => t.def.boss }
    }

    pub fn build_final(&self, ctx: &mut Ctx) {
        let job = &self.ch.job;
        let conv = &job.conv;
        {
            let s = &mut ctx.ws;
            s.fast_raw += s.agility * (1.0 + s.agility_up) * conv.agility_to_fast;
            if s.highest_primary_bonus != 0.0 {
                let values = [s.crit_raw, s.fast_raw, s.luck_raw, s.mastery_raw, s.versatility_raw];
                let mut best = 0;
                for i in 1..5 { if values[i] > values[best] { best = i; } }
                let bonus = s.highest_primary_bonus;
                match best {
                    0 => s.crit_raw += bonus, 1 => s.fast_raw += bonus, 2 => s.luck_raw += bonus,
                    3 => s.mastery_raw += bonus, _ => s.versatility_raw += bonus,
                }
            }
            if let Some(main) = job.main_stat {
                let (value, up) = match main {
                    MainStat::Strength => (s.strength, s.strength_up),
                    MainStat::Agility => (s.agility, s.agility_up),
                    MainStat::Intellect => (s.intellect, s.intellect_up),
                };
                let main_stat_value = value * (1.0 + up + s.main_stat_up);
                let mut contribution = job.main_stat_rate * main_stat_value;
                if s.main_stat_rate_bonus != 0.0 {
                    contribution += (main_stat_value * s.main_stat_rate_bonus).floor();
                }
                if job.physical { s.atk += contribution; } else { s.atk_magic += contribution; }
            }
        }
        let s = ctx.ws;
        let rate = |stat: f64, mult: f64, den: f64| { let stat = stat * mult; stat / (stat + den) };

        let fast = rate(s.fast_raw, s.fast_conversion_multiplier, conv.fast_den) + s.fast_bonus;
        let attack_speed = fast * (job.fast_to_attack_speed + s.fast_to_attack_speed_up) + s.attack_speed_bonus;
        let luck = rate(s.luck_raw, s.luck_conversion_multiplier, conv.luck_den) + conv.luck_base;
        let mastery = rate(s.mastery_raw, s.mastery_conversion_multiplier, conv.mastery_den) + conv.mastery_base
            + s.mastery_bonus;
        let mastery_element_bonus = job.mastery_element_bonus_rate * mastery;
        let hp = (4.0 + s.hp_bonus + s.endurance * (1.0 + s.endurance_up) * job.endurance_to_hp_rate) * (1.0 + s.hp_up);

        let mut f = FinalStat::default();
        f.atk_magic = s.atk_magic * (1.0 + s.atk_magic_up) + s.matk_flat;
        f.atk_refinement = s.atk_refinement;
        f.atk_all_element = s.atk_all_element;
        f.atk = s.atk * (1.0 + s.atk_up + s.atk_up_per_mastery * mastery) + s.atk_flat;
        f.matk_refinement = s.matk_refinement;
        f.atk_fire_element = s.atk_fire_element * (1.0 + s.atk_fire_element_up);
        f.atk_ice_element = s.atk_ice_element * (1.0 + s.atk_ice_element_up);
        f.crit = rate(s.crit_raw, s.crit_conversion_multiplier, conv.crit_den) + conv.crit_base;
        f.fast = fast;
        f.luck = luck;
        f.mastery = mastery;
        f.versatility = rate(s.versatility_raw, s.versatility_conversion_multiplier, conv.versatility_den);
        f.dmg_crit = s.dmg_crit;
        f.dmg_luck = s.dmg_luck;
        f.dmg_genmou = s.dmg_genmou;
        f.season_strength = s.season_strength;
        f.season_defense_ignore = s.season_defense_ignore;
        f.refinement_up = s.refinement_up;
        f.all_element_bonus = rate(s.all_element_strength, 1.0, conv.element_den) + s.all_element_bonus;
        f.fire_element_bonus = rate(s.fire_element_strength, 1.0, conv.element_den) + s.fire_element_bonus
            + if job.element == Elem::Fire { mastery_element_bonus } else { 0.0 };
        f.ice_element_bonus = rate(s.ice_element_strength, 1.0, conv.element_den) + s.ice_element_bonus
            + if job.element == Elem::Ice { mastery_element_bonus } else { 0.0 };
        f.thunder_element_bonus = s.thunder_element_bonus;
        f.light_element_bonus = s.light_element_bonus;
        f.wind_element_bonus = s.wind_element_bonus;
        f.dmg_bonus = s.dmg_bonus + if self.against_boss() { s.boss_dmg_bonus } else { 0.0 };
        f.skill_dmg_bonus = s.skill_dmg_bonus;
        f.skill_element_bonus = s.skill_element_bonus;
        f.physical_amp = rate(s.physical_amp_strength, 1.0, conv.amp_den);
        f.magic_amp = rate(s.magic_amp_strength, 1.0, conv.amp_den);
        f.final_dmg_bonus = s.final_dmg_bonus;
        f.defense = s.defense * (1.0 + s.defense_up);
        f.defense_down = s.defense_down;
        f.defense_ignore = s.defense_ignore;
        f.defense_ignore_crit = s.defense_ignore_crit;
        f.attack_speed = attack_speed;
        f.general_attack_speed = attack_speed;
        f.chant_speed = fast * (job.fast_to_chant_speed + s.fast_to_chant_speed_up) + s.chant_speed_bonus;
        f.recast_speed = s.recast_speed_bonus;
        f.hp = hp;
        f.crimson_gauge_rate = s.crimson_gauge_rate;
        f.crimson_gauge_up = s.crimson_gauge_up;
        f.crimson_gauge_final_up = s.crimson_gauge_final_up;
        f.crimson_gauge_cost_rate = s.crimson_gauge_cost_rate;
        f.frame_energy_max_bonus = s.frame_energy_max_bonus;
        f.frame_energy_up = s.frame_energy_up;
        ctx.fs = f;
        ctx.crit_excess.clear();
        ctx.speed_to.clear();
        ctx.primary_additions.clear();

        let finals = if ctx.view == NO_VIEW { &self.ch.final_ } else { &self.ch.shadows[ctx.view].final_ };
        for &m in finals { self.mod_final(m, ctx); }
        let skill = &self.skills[ctx.skill];
        if skill.hooks & H_FINAL != 0 && !skill.in_character { self.skill_final(ctx.skill, ctx); }
        for &a in &self.actives {
            let m = self.active_pool[a].modifier;
            if self.mods[m].hooks & H_FINAL != 0 { self.mod_final(m, ctx); }
        }
        for &a in &self.actives {
            let m = self.active_pool[a].modifier;
            if self.mods[m].hooks & H_AFINAL != 0 { self.mod_active_final(m, ctx); }
        }

        let f = &mut ctx.fs;
        // StatCalculator._add_primary_rate
        let add_primary = |f: &mut FinalStat, name: u8, value: f64| {
            match name {
                0 => f.crit += value, 1 => f.fast += value, 2 => f.luck += value, 3 => f.mastery += value,
                _ => f.versatility += value,
            }
            if name == 1 {
                let added = value * (job.fast_to_attack_speed + s.fast_to_attack_speed_up);
                f.attack_speed += added;
                f.general_attack_speed += added;
                f.chant_speed += value * (job.fast_to_chant_speed + s.fast_to_chant_speed_up);
            } else if name == 3 {
                let bonus = job.mastery_element_bonus_rate * value;
                if job.element == Elem::Fire { f.fire_element_bonus += bonus; }
                else if job.element == Elem::Ice { f.ice_element_bonus += bonus; }
            }
        };
        for &(name, value) in &ctx.primary_additions { add_primary(f, name, value); }
        if f.highest_primary_rate_bonus != 0.0 {
            let value = f.highest_primary_rate_bonus;
            // 会心は会心率に掛かる割合（crit_up）を掛けた後の値で比べる（FinalStat.highest_primary_name）
            let values = [f.crit * (1.0 + f.crit_up), f.fast, f.luck, f.mastery, f.versatility];
            let mut best = 0;
            for i in 1..5 { if values[i] > values[best] { best = i; } }
            add_primary(f, best as u8, value);
        }
        // 攻撃速度に応じた効果は「最も高い率」の行き先が決まった後で（StatCalculator と同じ）
        for &(to, threshold, per) in &ctx.speed_to {
            let v = pmax(0.0, f.general_attack_speed - threshold) * per;
            if to == 0 { f.skill_dmg_bonus += v; } else { f.crimson_gauge_up += v; }
        }
        f.dmg_luck += f.luck * 0.25;
        f.dmg_luck += pmax(f.luck, 0.0) * f.dmg_luck_per_luck;
        if f.crit_up != 0.0 { f.crit *= 1.0 + f.crit_up; }
        // 会心率のしきい値を超えた分（会心の矢の「2倍」などの前。StatCalculator と同じ）
        for &(threshold, rate, cap) in &ctx.crit_excess {
            let amount = pmin(pmax(0.0, f.crit - threshold) * rate, cap);
            f.dmg_crit += amount;
            f.crit_excess_dmg_crit += amount;
        }

        // 決まった後の率を読む効果（「会心1%につき〜」など）
        let settled = if ctx.view == NO_VIEW { &self.ch.settled } else { &self.ch.shadows[ctx.view].settled };
        for &m in settled { self.mod_settled(m, ctx); }
        let skill = &self.skills[ctx.skill];
        if skill.hooks & H_SETTLED != 0 && !skill.in_character { self.skill_settled(ctx.skill, ctx); }
        for &a in &self.actives {
            let m = self.active_pool[a].modifier;
            if self.mods[m].hooks & H_SETTLED != 0 { self.mod_settled(m, ctx); }
        }

        let f = &mut ctx.fs;
        if f.refinement_up != 0.0 {
            f.atk_refinement *= 1.0 + f.refinement_up;
            f.matk_refinement *= 1.0 + f.refinement_up;
        }
        if !self.skills[ctx.skill].d.can_be_lucky { f.lucky_disabled = true; }
    }

    // ---- 時間（TimingCalculator）
    pub fn by_attack_speed(&self, skill: usize, base: f64) -> f64 {
        speed_apply(base, self.final_stat(skill).attack_speed)
    }

    pub fn for_skill(&self, skill: usize) -> SkillTiming {
        let s = &self.skills[skill].d;
        let mut uses_speed = if s.chant { s.chant_time > 0.0 } else { !s.fixed_cast_time && s.cast_time > 0.0 };
        if !uses_speed && s.channel_interval > 0.0 { uses_speed = true; }
        if !uses_speed && matches!(s.channel_duration, Some(d) if d > 0.0) { uses_speed = true; }
        let (mut attack_speed, mut chant_speed, mut final_stat) = (0.0, 0.0, None);
        if uses_speed {
            let f = self.final_stat(skill);
            attack_speed = f.attack_speed;
            chant_speed = f.chant_speed;
            final_stat = Some(f);
        }
        let activation_time = if s.chant {
            speed_apply(s.chant_time, chant_speed)
        } else if s.fixed_cast_time {
            s.cast_time
        } else {
            speed_apply(s.cast_time, attack_speed)
        };
        let channel_speed = if s.channel_uses_attack_speed { attack_speed } else { chant_speed };
        SkillTiming {
            use_delay: s.use_delay,
            activation_time,
            hit_delay: s.hit_delay,
            channel_interval: speed_apply(s.channel_interval, channel_speed),
            channel_duration: s.channel_duration.map(|d| speed_apply(d, channel_speed)),
            channel_first_delay: speed_apply(s.channel_first_delay, channel_speed),
            final_stat,
        }
    }

    // ---- リキャスト（RecastManager）
    pub fn max_charges(&self, skill: usize) -> i32 {
        let s = &self.skills[skill];
        s.d.max_charges + self.max_charge_bonus.get(&s.cls).copied().unwrap_or(0)
    }
    fn charge_time_of(&self, skill: usize) -> f64 {
        let s = &self.skills[skill].d;
        if s.charge_time != 0.0 { s.charge_time } else { s.recast }
    }
    pub fn set_max_charge_bonus(&mut self, skill: usize, amount: i32) {
        self.max_charge_bonus.insert(self.skills[skill].cls, amount);
    }
    pub fn recast_state(&mut self, skill: usize, now: f64) -> usize {
        self.recast_advance(now);
        let cls = self.skills[skill].cls;
        match self.recast_index.get(&cls) {
            Some(&i) => { self.recasts[i].skill = skill; i }
            None => {
                let charges = self.max_charges(skill);
                self.recasts.push(RecastState { cls, charges, skill, rate: 1.0, ..Default::default() });
                let i = self.recasts.len() - 1;
                self.recast_index.insert(cls, i);
                i
            }
        }
    }
    fn recast_rate(&mut self, i: usize) -> f64 {
        let state = self.recasts[i];
        if state.rate_version == Some(self.modifier_version) && state.rate_skill == state.skill {
            return state.rate;
        }
        let rate = speed_rate(self.final_stat(state.skill).recast_speed);
        let state = &mut self.recasts[i];
        state.rate = rate;
        state.rate_version = Some(self.modifier_version);
        state.rate_skill = state.skill;
        rate
    }
    pub fn recast_advance(&mut self, now: f64) {
        let dt = now - self.recast_time;
        if dt <= 0.0 { return; }
        for i in 0..self.recasts.len() {
            if self.recasts[i].idle() { continue; }
            let mut elapsed = dt;
            if let Some(until) = self.recasts[i].held_until {
                if now <= until { continue; }
                elapsed = now - until;
                self.recasts[i].held_until = None;
            }
            let progress = elapsed * self.recast_rate(i);
            self.recasts[i].recast_remaining -= progress;
            self.recover_charges(i, progress);
        }
        self.recast_time = now;
    }
    fn recover_charges(&mut self, i: usize, progress: f64) {
        let skill = self.recasts[i].skill;
        let Some(mut remaining) = self.recasts[i].charge_remaining else { return };
        let maximum = self.max_charges(skill);
        let charge_time = self.charge_time_of(skill);
        let state = &mut self.recasts[i];
        remaining -= progress;
        while remaining <= 0.0 && state.charges < maximum {
            state.charges += 1;
            remaining += charge_time;
        }
        state.charge_remaining = if state.charges >= maximum { None } else { Some(remaining) };
    }
    pub fn recast_ready(&mut self, skill: usize) -> bool {
        let i = self.recast_state(skill, self.time);
        let s = &self.recasts[i];
        s.charges > 0 && s.recast_remaining <= EPS
    }
    pub fn charges(&mut self, skill: usize) -> i32 {
        let i = self.recast_state(skill, self.time);
        self.recasts[i].charges
    }
    pub fn displayed_remaining(&mut self, skill: usize) -> f64 {
        let i = self.recast_state(skill, self.time);
        let s = &self.recasts[i];
        let mut work = pmax(0.0, s.recast_remaining);
        if s.charges <= 0 {
            match s.charge_remaining {
                None => return INF,
                Some(c) => work = pmax(work, c),
            }
        }
        work
    }
    /// 「押す」が待てば出るか（`rotation_script.skip_reason` が None）。状態を変えない
    pub fn press_waitable(&mut self, s: usize) -> bool {
        // 前の手の発動中は判定しない（rotation_script.skip_reason）
        if self.busy_until > self.time + 1e-9 { return true; }
        // ボタンが派生スキルに変わっている（押せば派生スキルが出る）
        if self.skill_derived_ready(s) { return true; }
        if !self.skill_costs(s).iter().all(|&(r, amount)| self.resources[r].current >= amount) { return false; }
        if !self.skill_usable_by_waiting(s) { return false; }
        self.displayed_remaining(s) != INF
    }
    pub fn displayed_charge_remaining(&mut self, skill: usize) -> f64 {
        let i = self.recast_state(skill, self.time);
        self.recasts[i].charge_remaining.map_or(0.0, |c| pmax(0.0, c))
    }
    pub fn recast_start(&mut self, skill: usize) {
        let i = self.recast_state(skill, self.time);
        let recast = self.skills[skill].d.recast;
        let charge_time = self.charge_time_of(skill);
        let s = &mut self.recasts[i];
        s.charges -= 1;
        s.recast_remaining = recast;
        if s.charge_remaining.is_none() { s.charge_remaining = Some(charge_time); }
    }
    pub fn recast_hold(&mut self, skill: usize, until: Option<f64>) {
        let i = self.recast_state(skill, self.time);
        self.recasts[i].held_until = until;
    }
    pub fn recast_held(&mut self, skill: usize) -> bool {
        let i = self.recast_state(skill, self.time);
        self.recasts[i].held_until.is_some()
    }
    pub fn grant_charge(&mut self, skill: usize) {
        let i = self.recast_state(skill, self.time);
        let maximum = self.max_charges(skill);
        let s = &mut self.recasts[i];
        if s.charges < maximum { s.charges += 1; }
        if s.charges >= maximum { s.charge_remaining = None; }
        s.recast_remaining = 0.0;
    }
    pub fn recast_reduce(&mut self, skill: usize, seconds: f64) {
        let cls = self.skills[skill].cls;
        let Some(&i) = self.recast_index.get(&cls) else { return };
        self.recast_advance(self.time);
        if self.recasts[i].held_until.is_some() { return; }
        self.recasts[i].recast_remaining -= seconds;
        self.recover_charges(i, seconds);
    }
    pub fn recast_reset(&mut self, skill: usize) {
        let cls = self.skills[skill].cls;
        let charges = self.max_charges(skill);
        let fresh = RecastState { cls, charges, skill, rate: 1.0, ..Default::default() };
        match self.recast_index.get(&cls) {
            Some(&i) => self.recasts[i] = fresh,
            None => {
                self.recasts.push(fresh);
                self.recast_index.insert(cls, self.recasts.len() - 1);
            }
        }
    }

    // ---- バフ（BuffManager）
    pub fn add_buff(&mut self, entry: ModEntry, duration: f64) -> usize {
        let m = self.add_mod(entry);
        self.add_buff_mod(m, duration)
    }
    pub fn add_buff_mod(&mut self, m: usize, duration: f64) -> usize {
        self.recast_advance(self.time);
        self.active_pool.push(Active { modifier: m, expire_time: self.time + duration });
        let a = self.active_pool.len() - 1;
        self.actives.push(a);
        if self.mods[m].affects_recast_speed { self.modifier_version += 1; }
        let mut e = Event::new(self.active_pool[a].expire_time, EvType::BuffExpire);
        e.active = a as u32;
        self.schedule(e);
        a
    }
    /// `BuffManager.refresh`: 同じ型（`type(a) is type(b)`）の有効なバフを外して付け直す
    pub fn refresh_buff(&mut self, entry: ModEntry, duration: f64) -> usize {
        let m = self.add_mod(entry);
        let cls = self.mods[m].cls;
        let same: Vec<usize> = self.actives.iter().copied()
            .filter(|&a| self.mods[self.active_pool[a].modifier].cls == cls).collect();
        for a in same { self.remove_buff(a); }
        self.add_buff_mod(m, duration)
    }
    pub fn remove_buff(&mut self, active: usize) {
        // ActiveModifier は dataclass なので「同じ Modifier・同じ失効時刻」なら同じものとして扱われる
        let target = self.active_pool[active];
        let Some(pos) = self.actives.iter().position(|&a| {
            let x = self.active_pool[a];
            x.modifier == target.modifier && x.expire_time == target.expire_time
        }) else { return };
        self.recast_advance(self.time);
        self.actives.remove(pos);
        if self.mods[target.modifier].affects_recast_speed { self.modifier_version += 1; }
    }
    /// `battle_helpers.add_stacks`。`matches` で選んだ有効なバフのスタックを足して、1つのバフに付け直す
    pub fn add_stacks(&mut self, base: u32, matches: impl Fn(&ModEntry) -> bool, make: impl Fn(f64) -> ModEntry,
                      count: f64, cap: f64, duration: f64) -> f64 {
        let current: Vec<usize> = self.actives.iter().copied().filter(|&a| {
            let m = &self.mods[self.active_pool[a].modifier];
            self.is_a(m.cls, base) && matches(m)
        }).collect();
        if count <= 0.0 {
            return current.iter().map(|&a| self.mods[self.active_pool[a].modifier].stacks).sum();
        }
        let mut stacks = 0.0;
        for &a in &current { stacks += self.mods[self.active_pool[a].modifier].stacks; }
        let stacks = pmin(cap, stacks + count);
        for a in current { self.remove_buff(a); }
        self.add_buff(make(stacks), duration);
        stacks
    }

    // ---- 実行中のもの
    pub fn start_activity(&mut self, skill: usize, kind: ActivityKind, end_time: Option<f64>) -> usize {
        self.activities.push(Activity { skill, kind, start_time: self.time, end_time, cancelled_in_cast: false, tick_timing: None });
        let a = self.activities.len() - 1;
        self.activity = Some(a);
        a
    }
    pub fn finish_activity(&mut self, a: usize) {
        if self.activity == Some(a) { self.activity = None; }
    }
    pub fn cancel_activity(&mut self) {
        let Some(a) = self.activity else { return };
        self.activity = None;
        self.activities[a].cancelled_in_cast = self.activities[a].kind == ActivityKind::Cast;
        self.busy_until = pmin(self.busy_until, self.time);
        let skill = self.activities[a].skill;
        self.skill_on_cancel(skill);
    }

    // ---- ダメージ（DamageCalculator）
    fn defense_multiplier(&self, stat: &FinalStat, critical: bool) -> f64 {
        let job = &self.ch.job;
        let base = if job.physical { job.defense_physical } else { job.defense_magic };
        let mut ignore = stat.defense_ignore;
        if critical { ignore += stat.defense_ignore_crit; }
        let ignore = pmin(pmax(ignore, 0.0), 1.0);
        let defense = pmax(0.0, base - stat.defense_down) * (1.0 - ignore);
        1.0 - defense / (defense + 6500.0)
    }
    fn season_defense_multiplier(&self, stat: &FinalStat) -> f64 {
        let job = &self.ch.job;
        let Some(season_defense) = job.season_defense else { return 1.0 };
        if let Some(t) = &self.target { if !t.def.season_defense { return 1.0; } }
        let defense = pmax(0.0, season_defense - stat.season_defense_ignore);
        1.0 - defense / (defense + job.season_defense_den)
    }
    fn season_strength_multiplier(&self, stat: &FinalStat) -> f64 {
        let Some(t) = &self.target else { return 1.0 };
        let multiplier = 1.0 + if t.def.past_season { 1.0 } else { 0.0 };
        let Some(target_strength) = t.def.season_strength else { return multiplier };
        let difference = stat.season_strength - target_strength;
        let factor = if difference >= 0.0 {
            1.0 + difference * (1.0 / 3000.0)
        } else {
            let deficit = -difference;
            if deficit <= 75.0 { 1.0 - 0.003 * deficit }
            else if deficit <= 150.0 { 1.0 - 0.004 * deficit }
            else { 0.1 }
        };
        multiplier * pmin(1.2, pmax(0.1, factor))
    }
    fn element_atk(stat: &FinalStat, element: Elem) -> f64 {
        match element { Elem::Fire => stat.atk_fire_element, Elem::Ice => stat.atk_ice_element, _ => 0.0 }
    }
    fn element_bonus(stat: &FinalStat, element: Elem) -> f64 {
        match element {
            Elem::Fire => stat.fire_element_bonus, Elem::Ice => stat.ice_element_bonus,
            Elem::Thunder => stat.thunder_element_bonus, Elem::Light => stat.light_element_bonus,
            Elem::Wind => stat.wind_element_bonus, Elem::Other => 0.0,
        }
    }
    fn attack_and_refinement(&self, stat: &FinalStat) -> (f64, f64) {
        if self.ch.job.physical { (stat.atk, stat.atk_refinement) } else { (stat.atk_magic, stat.matk_refinement) }
    }
    fn amp(&self, stat: &FinalStat) -> f64 { if self.ch.job.physical { stat.physical_amp } else { stat.magic_amp } }

    fn luck_damage(&self, ctx: &mut Ctx, is_crit: bool) -> f64 {
        if ctx.luck_stat.is_none() {
            let mut neutral = Ctx::new(0, ctx.attack);
            neutral.view = ctx.view;
            self.build_stat(&mut neutral);
            ctx.luck_stat = Some(neutral.fs);
        }
        let stat = ctx.luck_stat.as_ref().unwrap();
        let element = self.ch.job.element;
        let (base_atk, refinement) = self.attack_and_refinement(stat);
        let mut damage = (base_atk + refinement + stat.atk_all_element + Self::element_atk(stat, element))
            * (stat.dmg_luck + ctx.fs.skill_dmg_luck);
        damage *= 1.0 + stat.luck + stat.dmg_bonus + stat.lucky_dmg_bonus;
        damage *= 1.0 + 0.35 * stat.versatility;
        damage *= 1.0 + stat.all_element_bonus + Self::element_bonus(stat, element);
        damage *= 1.0 + self.amp(stat) + stat.lucky_amp;
        if is_crit { damage *= 1.0 + stat.dmg_crit; }
        damage *= 1.0 + stat.dmg_genmou;
        damage *= 1.0 + stat.final_dmg_bonus;
        damage *= 1.0 + stat.equipment_final_dmg_bonus;
        damage *= stat.damage_multiplier;
        damage
    }

    fn season_strength_damage(&self, ctx: &Ctx, attack: &Attack, critical: bool) -> f64 {
        let stat = &ctx.fs;
        let mut damage = stat.season_strength * attack.ratio + attack.fixed;
        if critical { damage *= 1.0 + stat.dmg_crit; }
        damage *= 1.0 + stat.final_dmg_bonus;
        damage *= stat.damage_multiplier;
        damage *= self.season_strength_multiplier(stat);
        damage * self.skills[ctx.skill].damage_weight
    }

    /// luck_critical: None ならヒットの会心と同じ
    fn calc_damage(&self, ctx: &mut Ctx, attack: &Attack, critical: bool, lucky: bool, luck_critical: Option<bool>) -> f64 {
        ctx.luck_part = 0.0;
        let skill = &self.skills[ctx.skill];
        let element = skill.d.element.unwrap_or(self.ch.job.element);
        let weight = skill.damage_weight;
        let scaling = skill.d.scaling;
        let stat = &ctx.fs;
        let mut ratio = attack.ratio;
        let mut damage = match scaling {
            Scaling::Defense => stat.defense * self.defense_multiplier(stat, critical),
            Scaling::Hp => stat.hp,
            Scaling::SeasonStrength => return self.season_strength_damage(ctx, attack, critical),
            Scaling::Atk => {
                let (base_atk, refinement) = self.attack_and_refinement(stat);
                let d = base_atk * self.defense_multiplier(stat, critical) + refinement + stat.atk_all_element
                    + Self::element_atk(stat, element);
                ratio += stat.extra_atk_ratio;
                d
            }
        };
        damage = damage * ratio + attack.fixed;
        damage *= 1.0 + stat.dmg_bonus + stat.skill_dmg_bonus;
        damage *= 1.0 + stat.all_element_bonus + Self::element_bonus(stat, element) + stat.skill_element_bonus;
        damage *= 1.0 + 0.35 * stat.versatility;
        damage *= 1.0 + self.amp(stat);
        if critical { damage *= 1.0 + stat.dmg_crit; }
        damage *= 1.0 + stat.dmg_genmou;
        damage *= 1.0 + stat.final_dmg_bonus;
        damage *= 1.0 + stat.equipment_final_dmg_bonus;
        damage *= stat.damage_multiplier;
        damage *= self.season_strength_multiplier(stat);
        damage *= self.season_defense_multiplier(stat);
        if lucky {
            let luck = self.luck_damage(ctx, luck_critical.unwrap_or(critical));
            damage += luck;
            ctx.luck_part = luck * weight;
        }
        damage * weight
    }

    /// 会心×幸運の組を確率で重み付けした期待ダメージ（`DamageCalculator.expected_damage`。乱数を引かない）
    pub fn expected_value(&self, ctx: &mut Ctx, attack: &Attack) -> f64 {
        let (always_crit, can_crit) = (self.skills[ctx.skill].d.always_crit, self.skills[ctx.skill].d.can_crit);
        let stat = ctx.fs;
        let (crit, luck_crit) = if always_crit { (1.0, 1.0) } else if !can_crit { (0.0, 0.0) } else {
            (pmin(pmax(stat.crit, 0.0), 1.0), pmin(pmax(stat.crit + stat.lucky_crit, 0.0), 1.0))
        };
        let luck = if stat.lucky_disabled { 0.0 } else { pmin(pmax(stat.luck, 0.0), 1.0) };
        let both = pmin(crit, luck_crit);
        let patterns: [(bool, bool, Option<bool>, f64); 6] = [
            (false, false, None, (1.0 - crit) * (1.0 - luck)),
            (true, false, None, crit * (1.0 - luck)),
            (false, true, Some(false), (1.0 - pmax(crit, luck_crit)) * luck),
            (true, true, Some(true), both * luck),
            (true, true, Some(false), (crit - both) * luck),
            (false, true, Some(true), (luck_crit - both) * luck),
        ];
        let mut damage = 0.0;
        let mut luck_part = 0.0;
        let mut first = true;
        for (c, l, lc, p) in patterns {
            if p == 0.0 { continue; }
            let x = self.calc_damage(ctx, attack, c, l, lc) * p;
            // Python の sum は整数の0から足す（0 + x は x と同じ）
            damage = if first { 0.0 + x } else { damage + x };
            luck_part += ctx.luck_part * p;
            first = false;
        }
        ctx.luck_part = luck_part;
        damage
    }

    fn calculate(&mut self, ctx: &mut Ctx, attack: &Attack) -> AttackResult {
        if let Some(flat) = self.skills[ctx.skill].flat_damage {
            return AttackResult { damage: flat, critical: false, lucky: false, luck_damage: 0.0, target_damages: None, target_indices: None };
        }
        let name = self.skills[ctx.skill].d.name;
        let (crit_stream, luck_stream) = match self.crit_streams[name as usize] {
            Some(pair) => pair,
            None => {
                let text = self.ch.names.names[name as usize].clone();
                let pair = (self.stream(&format!("crit/{text}")), self.stream(&format!("luck/{text}")));
                self.crit_streams[name as usize] = Some(pair);
                pair
            }
        };
        let (always_crit, can_crit) = (self.skills[ctx.skill].d.always_crit, self.skills[ctx.skill].d.can_crit);
        let stat = ctx.fs;
        let critical = if always_crit { true } else if !can_crit { false } else {
            self.streams[crit_stream].random() < stat.crit
        };
        let lucky = !stat.lucky_disabled && self.streams[luck_stream].random() < stat.luck;

        let damage = self.expected_value(ctx, attack);
        AttackResult { damage, critical, lucky, luck_damage: ctx.luck_part, target_damages: None, target_indices: None }
    }

    pub fn target_tag(&self, skill: usize) -> Tag {
        let s = &self.skills[skill];
        for &(name, tag) in &self.ch.job.target_tags {
            if name == s.d.name { return tag; }
        }
        s.d.tag
    }

    /// 1体ぶんのダメージ `damage` を、当たる敵へ割り振って全員ぶんの合計に直す（`AttackResolver._distribute`。
    /// `target.multi()` のときだけ呼ぶ）。`luck` は `damage` のうち減衰しない幸運の一撃の部分。返すのは敵ごとのダメージとその敵の番号。影の評価も同じ割り振りを使う
    fn distribute(&self, ctx: &Ctx, attack: &Attack, damage: &mut f64, luck: f64) -> (Vec<f64>, Vec<usize>, f64) {
        let skill = ctx.skill;
        let t = self.target.as_ref().unwrap();
        let tag = self.target_tag(skill);
        if self.skills[skill].flat_damage.is_some() && tag != Tag::Full {
            return (vec![*damage], t.alive_indices().into_iter().take(1).collect(), luck);
        }
        let mut d = t.spread(*damage - luck, &self.skills[skill], Some(attack), tag);
        if luck != 0.0 { for x in d.iter_mut() { *x += luck; } }
        let mut ix = t.struck_indices(&self.skills[skill], Some(attack));
        ix.truncate(d.len());
        let mut lucks = vec![luck; d.len()];
        // 敵ごとに違う補正（gather_modifiers の順。上書きしているものだけ）
        let region = 1.0 + ctx.fs.dmg_bonus + ctx.fs.skill_dmg_bonus;
        if !ix.is_empty() && region > 0.0 && self.skills[skill].flat_damage.is_none() {
            let list = self.hook_list(&self.ch.adjust, Some(skill), H_ADJUST);
            let mut bonuses = vec![0.0; ix.len()];
            for m in list { self.mod_adjust_target_bonuses(m, ctx, &mut bonuses, &ix); }
            for ((x, l), &bonus) in d.iter_mut().zip(lucks.iter_mut()).zip(&bonuses) {
                if bonus != 0.0 { *x *= (region + bonus) / region; *l *= (region + bonus) / region; }
            }
        }
        let mut total = 0.0;
        for (i, x) in d.iter().enumerate() { total = if i == 0 { 0.0 + x } else { total + x }; }
        *damage = total;
        let luck_total = lucks.iter().fold(0.0, |sum, x| sum + x);
        (d, ix, luck_total)
    }

    pub fn resolve_attack(&mut self, skill: usize, attack: Attack) {
        // 影のキャラクターの期待ダメージ（本来の解決より前の状態で。ステータスとダメージの式だけで状態を書き換えない）
        // 複数の敵がいれば、実際のヒットと同じ割り振りで当たった敵ぜんぶの合計にする
        let multi = self.target.as_ref().map_or(false, |t| t.multi());
        let shadow_values = if let Some(acc) = &self.shadow_acc {
            let flat = self.skills[skill].flat_damage;
            let mut values = Vec::with_capacity(self.ch.shadows.len());
            for k in 0..self.ch.shadows.len() {
                let mut sctx = Ctx::new(skill, Some(attack));
                sctx.view = k;
                let mut value = match flat {
                    Some(f) => f * acc.ratios[k],
                    None => {
                        self.build_stat(&mut sctx);
                        self.expected_value(&mut sctx, &attack)
                    }
                };
                if multi { self.distribute(&sctx, &attack, &mut value, sctx.luck_part); }
                values.push(value);
            }
            Some(values)
        } else { None };
        let mut ctx = Ctx::new(skill, Some(attack));
        self.build_stat(&mut ctx);
        let mut combat = self.calculate(&mut ctx, &attack);

        let mut damages: Option<Vec<f64>> = None;
        let mut indices: Option<Vec<usize>> = None;
        let mut luck_total = combat.luck_damage;   // 当たった敵ぜんぶの幸運の一撃の分
        if self.target.is_some() {
            if multi {
                let (d, ix, luck) = self.distribute(&ctx, &attack, &mut combat.damage, combat.luck_damage);
                luck_total = luck;
                damages = Some(d);
                indices = Some(ix);
                combat.target_damages = damages.clone();
                combat.target_indices = indices.clone();
            } else {
                damages = Some(vec![combat.damage]);
            }
        }

        // 記録
        if self.first_hit_time.is_none() { self.first_hit_time = Some(self.time); }
        self.total_damage += combat.damage;
        self.attack_count += 1;
        if let Some((order, stats)) = &mut self.skill_stats {
            let name = self.skills[skill].d.name;
            let entry = stats.entry(name).or_insert_with(|| { order.push(name); (0.0, 0, 0, 0.0) });
            entry.0 += combat.damage;
            entry.1 += 1;
            entry.2 += (combat.lucky && combat.luck_damage > 0.0) as u64;
            entry.3 += luck_total;
        }
        if let (Some(acc), Some(values)) = (&mut self.shadow_acc, shadow_values) {
            acc.base_total += combat.damage;
            let flat = self.skills[skill].flat_damage.is_some();
            for (k, value) in values.into_iter().enumerate() {
                acc.totals[k] += value;
                if !flat && combat.damage > 0.0 { acc.ratios[k] = value / combat.damage; }
            }
        }
        if let Some(trace) = &mut self.trace {
            let name = &self.ch.names.names[self.skills[skill].d.name as usize];
            trace.push(format!("{} {} {} {} {}", crate::rng::to_hex(self.time), name,
                               crate::rng::to_hex(combat.damage), combat.critical as u8, combat.lucky as u8));
        }

        let mut kills = 0;
        if let Some(t) = &mut self.target {
            if multi {
                kills = t.hit(damages.as_ref().unwrap(), indices.as_ref().unwrap());
            } else {
                t.take(combat.damage);
            }
        }

        let list = self.hook_list(&self.ch.hit, Some(skill), H_HIT);
        for m in list { self.dispatch_on_hit(m, &ctx, &combat); }

        for _ in 0..kills {
            let list = self.hook_list(&self.ch.kill, Some(skill), H_KILL);
            for m in list { self.mod_on_kill(m, &ctx); }
        }
    }

    fn dispatch_on_hit(&mut self, m: usize, ctx: &Ctx, combat: &AttackResult) {
        if m > usize::MAX / 2 { self.skill_on_hit(usize::MAX - m, ctx, combat); } else { self.mod_on_hit(m, ctx, combat); }
    }

    // ---- 予約と発動（events/event.py）
    pub fn schedule_attacks(&mut self, skill: usize, attacks: &[Attack], timing: &SkillTiming, offset: f64,
                            start: Option<f64>, activity: Option<usize>) {
        for attack in attacks {
            let time = match attack.at {
                Some(at) => start.unwrap_or(self.time) + at * timing.activation_time,
                None => self.time + offset + timing.hit_delay + attack.delay,
            };
            let mut e = Event::new(time, EvType::Attack);
            e.skill = skill;
            self.attack_pool.push(*attack);
            e.payload = (self.attack_pool.len() - 1) as u32;
            e.activity = activity.map_or(NONE32, |a| a as u32);
            self.schedule(e);
        }
    }

    fn dispatch_use(&mut self, skill: usize) {
        self.skill_on_use(skill);
        let list = self.hook_list(&self.ch.cast, Some(skill), H_CAST);
        for m in list {
            if m > usize::MAX / 2 { self.skill_on_cast(usize::MAX - m, skill); } else { self.mod_on_cast(m, skill); }
        }
    }

    fn start_activation(&mut self, skill: usize, timing: &SkillTiming) {
        let kind = if self.skills[skill].d.chant { ActivityKind::Chant } else { ActivityKind::Cast };
        let end_time = self.time + self.skill_activation_length(skill, timing);
        let act = self.start_activity(skill, kind, Some(end_time));
        self.skill_on_activate(skill);
        if self.skills[skill].uses_hit_fractions() {
            let attacks = self.skill_attacks_for(skill);
            self.schedule_attacks(skill, attacks.get(), timing, 0.0, Some(self.time), Some(act));
        }
        if timing.activation_time <= EPS {
            self.finish_activation(skill, act, timing);
            return;
        }
        let mut e = Event::new(end_time, EvType::ActFinish);
        e.skill = skill;
        e.activity = act as u32;
        self.schedule(e);
    }

    fn finish_activation(&mut self, skill: usize, act: usize, timing: &SkillTiming) {
        self.skill_on_finish(skill);
        if !self.skills[skill].uses_hit_fractions() {
            let attacks = self.skill_attacks_for(skill);
            self.schedule_attacks(skill, attacks.get(), timing, 0.0, None, None);
        }
        if !self.skills[skill].d.channel {
            self.finish_activity(act);
            return;
        }
        let first_delay = timing.channel_first_delay;
        let end_time = timing.channel_duration.map(|d| self.time + d + first_delay);
        self.activities[act].kind = ActivityKind::Channel;
        self.activities[act].end_time = end_time;
        if timing.channel_interval <= EPS {
            self.finish_activity(act);
            return;
        }
        let mut e = Event::new(self.time + timing.channel_interval + first_delay, EvType::ChannelTick);
        e.skill = skill;
        e.activity = act as u32;
        e.index = 0;
        self.schedule(e);
    }

    fn count_accepted(&mut self, skill: usize, accepted: u32) {
        if let Some(acc) = Accepted::unpack(accepted) {
            if acc.counted && skill < self.uses.len() { self.uses[skill] += 1.0; }
            if let (Some(p), Some(probed)) = (acc.probe, self.probed.as_mut()) { probed[p] = true; }
        }
    }

    /// ボタンが派生スキルに変わっているときの使用（`SkillUseEvent._press_derived`）
    fn press_derived(&mut self, skill: usize, accepted: u32) {
        if self.busy_until > self.time + EPS {
            let cancelable = match self.activity {
                Some(a) => self.activities[a].kind == ActivityKind::Cast
                    && self.skill_cancelable_by(self.activities[a].skill, a, skill),
                None => false,
            };
            if !cancelable { return; }
        }
        let again = self.skill_press_derived(skill);
        self.count_accepted(skill, accepted);
        // None: 押し直さない（スパイラルブロウ → クリムゾンブロウ）
        let Some(again) = again else { return };
        self.busy_until = again;
        let mut ev = Event::new(again, EvType::SkillUse);
        ev.skill = skill;
        self.schedule(ev);
    }

    fn skill_use(&mut self, e: &Event) {
        let skill = e.skill;
        let timing = self.for_skill(skill);
        if e.free {
            self.dispatch_use(skill);
            self.skill_on_finish(skill);
            let attacks = self.skill_attacks_for(skill);
            self.schedule_attacks(skill, attacks.get(), &timing, timing.activation_time, None, None);
            return;
        }
        if self.skill_derived_ready(skill) {
            self.press_derived(skill, e.accepted);
            return;
        }
        // _resolve_activity
        let interrupts;
        match self.activity {
            None => {
                if self.busy_until > self.time + EPS { return; }
                interrupts = false;
            }
            Some(a) => {
                let act = self.activities[a];
                if act.kind == ActivityKind::Cast {
                    // 同じスキルでも、発動中のスキルが許せば中止して出す（ブレイズスイングの次の段）
                    if self.skill_cancelable_by(act.skill, a, skill) {
                        interrupts = true;
                    } else {
                        return;
                    }
                } else if self.skills[act.skill].cls == self.skills[skill].cls {
                    if self.skills[skill].d.self_use_block { return; }
                    self.cancel_activity();
                    return;
                } else if self.channel_blocks(skill) {
                    return;
                } else {
                    interrupts = true;
                }
            }
        }
        if !self.recast_ready(skill) { return; }
        if !self.skill_can_use(skill) { return; }
        let costs = self.skill_costs(skill);
        if !costs.iter().all(|&(r, amount)| self.resources[r].current >= amount) { return; }
        if interrupts { self.cancel_activity(); }
        self.count_accepted(skill, e.accepted);
        for (r, amount) in costs { self.spend_resource(r, amount); }
        self.recast_start(skill);
        self.busy_until = self.time + timing.busy_time();
        self.dispatch_use(skill);
        self.last_pressed = Some(skill);
        if timing.use_delay <= EPS {
            self.start_activation(skill, &timing);
            return;
        }
        let mut ev = Event::new(self.time + timing.use_delay, EvType::ActStart);
        ev.skill = skill;
        self.schedule(ev);
    }

    fn channel_tick(&mut self, e: &Event) {
        let act = e.activity().unwrap();
        if self.activity != Some(act) { return; }
        let skill = e.skill;
        if let Some(end) = self.activities[act].end_time {
            if self.time > end + EPS {
                self.finish_activity(act);
                self.skill_on_channel_end(skill);
                return;
            }
        }
        let timing = self.for_skill(skill);
        self.activities[act].tick_timing = Some((self.time, timing));
        self.skill_on_channel_tick(skill, e.index);
        self.activities[act].tick_timing = None;
        let d = self.skills[skill].d.clone();
        self.schedule_attacks(skill, &d.channel_attacks, &timing, 0.0, None, None);
        if timing.channel_interval <= EPS {
            self.finish_activity(act);
            self.skill_on_channel_end(skill);
            return;
        }
        let next_time = self.time + timing.channel_interval;
        if let Some(end) = self.activities[act].end_time {
            if next_time > end + EPS {
                self.finish_activity(act);
                self.skill_on_channel_end(skill);
                return;
            }
        }
        let mut ev = Event::new(next_time, EvType::ChannelTick);
        ev.skill = skill;
        ev.activity = act as u32;
        ev.index = e.index + 1;
        self.schedule(ev);
    }

    /// 発動の継続のこのティックで組んだ時間（同じ時刻のものだけ）
    pub fn current_tick_timing(&self, act: usize) -> Option<SkillTiming> {
        match self.activities[act].tick_timing {
            Some((t, timing)) if t == self.time => Some(timing),
            _ => None,
        }
    }

    // ---- ローテーション
    pub fn test(&mut self, cond: &Cond) -> bool {
        match cond {
            Cond::Ready(s) => self.skill_derived_ready(*s) || (self.recast_ready(*s) && self.skill_can_use(*s)),
            Cond::Waitable(s) => self.press_waitable(*s),
            Cond::ReadyOrHopeless(s) => self.skill_derived_ready(*s)
                || (self.recast_ready(*s) && self.skill_can_use(*s)) || !self.press_waitable(*s),
            Cond::Active(s) => match self.skill_buff_class(*s) { Some(b) => self.count_active(b) > 0.0, None => false },
            Cond::ImagineExpired(s) => {
                let expired = !self.imagine_effect_active(*s);
                self.recast_ready(*s) && expired
            }
            Cond::Channeling(name) => match self.activity {
                Some(a) => self.skills[self.activities[a].skill].d.name == *name,
                None => false,
            },
            Cond::TargetPct(op, v) => {
                let ratio = match &self.target { None => 1.0, Some(t) => t.hp() / t.def.max_hp };
                compare(*op, ratio, *v)
            }
            Cond::Psychoscope(op, v) => { let r = self.psychoscope_remaining(); compare(*op, r, *v) }
            Cond::Effect(bases) => bases.iter().map(|&b| self.count_active(b)).sum::<f64>() > 0.0,
            Cond::EffectRemaining(bases, op, v) => compare(*op, self.remaining_of(bases), *v),
            Cond::EffectStacks(bases, op, v) => {
                let mut total = 0.0;
                for &a in &self.actives {
                    let m = &self.mods[self.active_pool[a].modifier];
                    if bases.iter().any(|&b| self.is_a(m.cls, b)) { total += m.stacks; }
                }
                compare(*op, total, *v)
            }
            Cond::Resource(r, op, v) => compare(*op, self.resources[*r].current, *v),
            Cond::ResourcePct(r, op, v) => {
                let x = self.resources[*r];
                let ratio = if x.maximum != 0.0 { x.current / x.maximum } else { 0.0 };
                compare(*op, ratio, *v)
            }
            Cond::Remaining(s, op, v) => { let r = self.displayed_remaining(*s); compare(*op, r, *v) }
            Cond::Charges(s, op, v) => { let c = self.charges(*s) as f64; compare(*op, c, *v) }
            Cond::ChargeRemaining(s, op, v) => { let r = self.displayed_charge_remaining(*s); compare(*op, r, *v) }
            Cond::Buff(s, op, v) => {
                let r = match self.skill_buff_class(*s) { Some(b) => self.remaining_of(&[b]), None => 0.0 };
                compare(*op, r, *v)
            }
            Cond::Uses(s, op, v) => compare(*op, self.uses[*s], *v),
            Cond::Not(c) => !self.test(c),
            Cond::And(cs) => { for c in cs { if !self.test(c) { return false; } } true }
            Cond::Or(cs) => { for c in cs { if self.test(c) { return true; } } false }
            Cond::Const(b) => *b,
            Cond::Boiling => self.st.boiling,
            Cond::FinalStrikeReady => self.final_strike_ready(),
            Cond::WaitRemaining(s, seconds) => self.displayed_remaining(*s) <= *seconds,
            Cond::FormlessRankS => self.formless_rank() >= 6.0,
            Cond::CrimsonBlowReady => self.crimson_blow_ready(),
            Cond::Regen(c) => { self.regenerate_stamina(); self.test(c) }
            Cond::Affordable(s) => self.skill_costs(*s).iter().all(|&(r, amount)| self.resources[r].current >= amount),
            Cond::CancelReady(s, gap) => {
                match self.activity {
                    Some(a) if self.activities[a].kind == ActivityKind::Cast => {
                        let act = self.activities[a];
                        if self.skills[act.skill].d.stype != SkillType::Basic { return false; }
                        if self.time - act.start_time < gap - 1e-9 { return false; }
                        self.skill_cancelable_by(act.skill, a, *s)
                    }
                    other => self.busy_until <= self.time + 1e-9 || other.is_some(),
                }
            }
        }
    }

    fn schedule_action(&mut self, action: &Action, now: f64) -> f64 {
        match action {
            Action::SkillUse { skill, counted, probe, .. } => {
                let mut e = Event::new(now, EvType::SkillUse);
                e.skill = *skill;
                e.accepted = Accepted { counted: *counted, probe: *probe }.pack();
                self.schedule(e);
                now
            }
            Action::WaitUntil { .. } | Action::Guard { .. } => now,
            Action::When { cond, action } => {
                if !self.test(cond) { return now; }
                self.schedule_action(action, now)
            }
            Action::Call(kind) => { self.rotation_call(*kind); now }
            Action::AutoAssist(skills) => { self.auto_assist_toggle(skills); now }
        }
    }

    /// `event.channel_blocks`: 実行中の継続を `skill` では中止できない（アクススパイラル）
    fn channel_blocks(&mut self, skill: usize) -> bool {
        let Some(a) = self.activity else { return false };
        let act = self.activities[a];
        act.kind == ActivityKind::Channel
            && matches!(self.skills[act.skill].beh, SBeh::AxeSpiral)
            && self.skills[act.skill].cls != self.skills[skill].cls
            && !self.skill_cancelable_by(act.skill, a, skill)
    }

    /// `Action.blocked_by_channel`
    fn blocked_by_channel(&mut self, action: &Action) -> bool {
        match action {
            Action::SkillUse { skill, interrupt, .. } => !*interrupt && self.channel_blocks(*skill),
            Action::When { cond, action } => self.blocked_by_channel(action) && self.test(cond),
            _ => false,
        }
    }

    /// 戦闘を打ち切る時刻（`Simulator.deadline`）。最初のヒットから数えるのにまだヒットが無ければ None
    fn deadline(&self) -> Option<f64> {
        if !self.ch.clock_from_first_hit { return Some(self.ch.duration); }
        self.first_hit_time.map(|first| first + self.ch.duration)
    }

    /// `Simulator.battle_continues`（書き出したビルドには必ず戦闘時間がある）
    fn battle_continues(&self) -> bool {
        self.deadline().is_some() || self.time <= self.ch.duration
    }

    /// `Rotation.schedule_step`: `index` 番目の手へ進む（周回は打ち切る時刻まで繰り返す。手が尽きていれば何もしない）
    fn schedule_rotation_step(&mut self, index: usize, time: f64) {
        let (opening, cycle) = (self.ch.rotation.len(), self.ch.rotation_cycle.len());
        let mut time = time;
        if index >= opening {
            if cycle == 0 { return; }
            let done = index - opening;
            if done / cycle >= CYCLE_REPEATS && !self.battle_continues() { return; }
            if done % cycle == 0 {
                self.empty_laps = if self.lap_started == Some(time) { self.empty_laps + 1 } else { 0 };
                if self.empty_laps >= EMPTY_LAP_LIMIT { time += EMPTY_LAP_POLL; }
                self.lap_started = Some(time);
            }
        }
        let mut ev = Event::new(time, EvType::RotationStep);
        ev.index = index;
        self.schedule(ev);
    }

    fn rotation_step(&mut self, e: &Event) {
        let ch = self.ch;
        let mut index = e.index;
        loop {
            let Action::Guard { cond, count, waits_for_idle } = ch.rotation_action(index) else { break };
            if *waits_for_idle && self.busy_until > self.time + EPS {
                let mut ev = Event::new(self.busy_until, EvType::RotationStep);
                ev.index = index;
                self.schedule(ev);
                return;
            }
            if self.test(cond) {
                index += 1;
                continue;
            }
            self.schedule_rotation_step(index + 1 + count, self.time);
            return;
        }
        let action = ch.rotation_action(index);
        if let Action::WaitUntil { cond, timeout, poll } = action {
            let since = match e.since { Some(s) if index == e.index => s, _ => self.time };
            let waited = self.time - since;
            let ready = match timeout { Some(t) if waited >= *t => true, _ => self.test(cond) };
            if !ready {
                let mut ev = Event::new(self.time + poll, EvType::RotationStep);
                ev.index = index;
                ev.since = Some(since);
                self.schedule(ev);
                return;
            }
        }
        if action.waits_for_idle() && self.busy_until > self.time + EPS {
            let mut ev = Event::new(self.busy_until, EvType::RotationStep);
            ev.index = index;
            self.schedule(ev);
            return;
        }
        if self.blocked_by_channel(action) {
            // 中止できない継続（アクススパイラルの回転中のイマジンなど）が終わるまで待つ
            let mut ev = Event::new(self.time + CHANNEL_POLL, EvType::RotationStep);
            ev.index = index;
            self.schedule(ev);
            return;
        }
        let next_time = self.schedule_action(action, self.time);
        self.schedule_rotation_step(index + 1, next_time);
    }

    fn buff_expire(&mut self, e: &Event) { self.remove_buff(e.active as usize); }

    fn periodic(&mut self, e: &Event) {
        let (kind, interval) = self.periodic_pool[e.payload as usize].clone();
        if !self.run_periodic(&kind) { return; }
        if self.events.is_empty() { return; }
        let mut ev = Event::new(e.time + interval, EvType::Periodic);
        ev.payload = e.payload;
        self.schedule(ev);
    }

    fn execute(&mut self, e: &Event) {
        match e.etype {
            EvType::Attack => {
                if let Some(a) = e.activity() { if self.activities[a].cancelled_in_cast { return; } }
                let attack = self.attack_pool[e.payload as usize];
                if !self.skill_hit_is_live(e.skill, &attack) { return; }
                self.resolve_attack(e.skill, attack);
            }
            EvType::SkillUse => self.skill_use(e),
            EvType::ActStart => {
                let timing = self.for_skill(e.skill);
                self.start_activation(e.skill, &timing);
            }
            EvType::ActFinish => {
                let act = e.activity().unwrap();
                if self.activity != Some(act) { return; }
                let timing = self.for_skill(e.skill);
                self.finish_activation(e.skill, act, &timing);
            }
            EvType::ChannelTick => self.channel_tick(e),
            EvType::BuffExpire => self.buff_expire(e),
            EvType::Periodic => self.periodic(e),
            EvType::RotationStep => self.rotation_step(e),
            EvType::AutoAssist => self.auto_assist_event(e),
        }
    }

    pub fn start(&mut self) {
        // on_battle_start（gather_modifiers(character, NO_SKILL, state) の順）
        let list = self.hook_list(&self.ch.bstart, None, H_BSTART);
        for m in list { self.mod_on_battle_start(m); }
        // 戦闘の条件の開始状態（Python では Simulator を作った後・ローテーションの前に setup が呼ぶ）
        if self.ch.start_formless_rank > 0.0 { self.set_start_rank(self.ch.start_formless_rank); }
        // ローテーション
        self.schedule_rotation_step(0, self.time);
    }

    pub fn run(&mut self) {
        while let Some(top) = self.events.peek() {
            if top.time > self.deadline().unwrap_or(INF) { break; }
            let e = self.events.pop().unwrap();
            if e.etype != EvType::BuffExpire && e.etype != EvType::Periodic { self.real_events -= 1; }
            self.time += e.time - self.time;
            if let (Some(t), Some(first)) = (&mut self.target, self.first_hit_time) { t.decline(self.time - first); }
            self.execute(&e);
        }
    }
}
