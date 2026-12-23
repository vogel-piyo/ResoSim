//! バトルイマジン（`game_data/imagines/`）。表で書ける効果（`PASSIVE`・`ACTIVE`・`HITS`）は共通の処理で、
//! それ以外はイマジンごとの振る舞い（`ImagineKind`）で書く。

use super::*;
use crate::fields::WorkingStat;

/// `add_stat` の行き先
#[derive(Clone, Copy, Debug)]
pub enum StatTarget {
    MainStats,
    JobMainStat,
    AdaptiveAtkUp,
    Raw(usize),
    Final(usize),
    FinalIf(usize, SkillType),
}

/// 追加の攻撃（`ImagineProc`）の指定
#[derive(Clone, Debug)]
pub struct ProcSpec {
    pub suffix: &'static str,
    pub ratio: f64,
    pub fixed: f64,
    pub count: usize,
    pub interval: f64,
    pub element: Option<Elem>,
    pub luck_effect: bool,
    pub scaling: Scaling,
    pub always_crit: bool,
    pub can_crit: bool,
    pub weight: f64,
    pub hit_delay: f64,
    pub tag: Tag,
    pub max_targets: Option<usize>,
}

impl ProcSpec {
    pub fn new(suffix: &'static str, ratio: f64) -> Self {
        ProcSpec { suffix, ratio, fixed: 0.0, count: 1, interval: 0.0, element: Some(Elem::Other), luck_effect: false,
                   scaling: Scaling::Atk, always_crit: false, can_crit: true, weight: 1.0, hit_delay: 0.0,
                   tag: Tag::Single, max_targets: None }
    }
    pub fn fixed(mut self, v: f64) -> Self { self.fixed = v; self }
    pub fn area(mut self) -> Self { self.tag = Tag::Area; self }
    pub fn one_target(mut self) -> Self { self.max_targets = Some(1); self }
    pub fn luck(mut self) -> Self { self.luck_effect = true; self }
    pub fn element(mut self, e: Elem) -> Self { self.element = Some(e); self }
}

#[derive(Clone, Debug)]
pub enum ImagineKind {
    Generic,
    MukuScout { stacks: f64, hits_per_stack: f64, window: f64, stack_duration: f64, atk_per_stack: f64 },
    Denvel { dmg: f64, per_hp: f64, cap: f64, hp_step: f64, interval: f64, rate: f64 },
    Igoleus { threshold: f64, conversion: f64, cap: f64, stack: f64, max: f64, duration: f64 },
    GensaiNappo { forms: Vec<(Attack, f64)>, gale_dmg: f64, gale_duration: f64, beat: f64, passive: f64 },
    Predator { atk: f64, max: f64, duration: f64, per_mastery: f64, cap: f64 },
    FrenziedOverlord { per: f64, max: f64, lock: f64 },
    BloodBowl { extra: f64, burst: f64, every: f64 },
    Olvera { chance: f64, duration: f64, burst: f64, icd: f64 },
    Lolora { dmg: f64, per: f64, hits: f64, max: f64, max_ext: f64, ext: f64, drain: f64, last_hit: f64, n_hits: f64, base_cls: u32 },
    Boyce { atk: f64, per: f64, attack_speed: f64, chant_speed: f64, max: f64, max_ext: f64, ext: f64 },
    DefenseStrike { ratio: f64, needs_active: bool },
    RagingGold { lightning: f64 },
    ForeignBanditChief { burn: f64, duration: f64, interval: f64, icd: f64 },
    StormGoblinKing { luck_effect: f64, meteor: f64, icd: f64, g5: f64 },
    ThunderOgre { lightning: f64, interval: f64, reduction: f64 },
    KingGilmy { chance: f64, reduction: f64, icd: f64, extra: f64 },
    GoblinKing { forest: f64, storm: f64, king_share: f64, goblins: Vec<(f64, f64, u32, f64)> },
    GoblinWarlord { reduction: f64 },
    FlameHorn { luck: f64, luck_damage: f64, explosion: f64, uses: f64, cooldown: f64, active_cooldown: f64 },
    KillerCrabSpider { explosion: f64, stack: f64, max: f64, duration: f64, icd: f64 },
    DeepGreenFang { reduction: f64 },
    VoidOgre { erosion: f64, fixed: f64, stacks: f64, ticks: f64, erosion_name: u32 },
    GoblinGuard { defense_down: f64 },
    LuckProc { ratio: f64, icd: f64, suffix: &'static str, element: Option<Elem> },
    MukuWarrior { strike: f64, icd: f64 },
    DarkMistSwordsman { max: f64, per: f64 },
    EvilHealer { extra: f64, interval: f64 },
    CabbageCruel { explosion: f64, icd: f64 },
    KokuraiVanguard { reduction: f64, max: f64, penalty: f64 },
    ScalingRemnant { raw: usize, rate_field: usize, bonus: usize, per_10k: f64, cap: f64, per_step: f64, step: f64, threshold: f64, class_dmg: f64, recast: f64 },
    MoonAndHaze { curse: f64, icd: f64, curse_cls: u32, luck_crit: f64, drop: f64, per_drop: f64, max_drops: f64 },
    StreamShadow { ratio: f64, interval: f64, burst_cls: u32 },
    Tonatiuh { echo: f64, crit_damage: f64, max: f64, duration: f64, echo_cls: u32 },
    ValleyVanguard { pulse: f64, interval: f64 },
    ValleyHunter { charge: f64 },
    DarkRiverFin { reduction: f64 },
}

#[derive(Clone, Debug)]
pub struct ImagineData {
    pub buff_cls: u32,
    pub buff_hooks: u32,
    pub duration: f64,
    pub party_lockout: f64,
    pub refine: i64,
    pub raw_live: bool,
    pub passive_raw: Vec<(StatTarget, f64)>,
    pub passive_final: Vec<(StatTarget, f64)>,
    pub active_raw: Vec<(StatTarget, f64)>,
    pub active_final: Vec<(StatTarget, f64)>,
    pub effect_never: bool,
    pub kind: ImagineKind,
}

/// イマジンのバフの状態（スタックするバフ）
#[derive(Clone, Copy, Debug, Default)]
pub struct BuffCounts { pub hits: f64, pub stacks: f64, pub extensions: f64, pub own_hits: f64, pub atk_until: f64 }

pub fn parse_target(target: &str) -> Option<StatTarget> {
    use crate::fields::FinalStat;
    Some(match target {
        "@main_stats" => StatTarget::MainStats,
        "@job_main_stat" => StatTarget::JobMainStat,
        "@adaptive_atk_up" => StatTarget::AdaptiveAtkUp,
        t if t.contains('@') => {
            let (field, stype) = t.split_once('@').unwrap();
            StatTarget::FinalIf(FinalStat::field_index(field)?, SkillType::parse(Some(stype)))
        }
        t => match WorkingStat::field_index(t) {
            Some(i) => StatTarget::Raw(i),
            None => StatTarget::Final(FinalStat::field_index(t)?),
        },
    })
}

pub fn is_raw_target(t: &StatTarget) -> bool {
    matches!(t, StatTarget::MainStats | StatTarget::JobMainStat | StatTarget::AdaptiveAtkUp | StatTarget::Raw(_))
}

// 追加の攻撃の名前の接尾（`proc(simulator, suffix, ...)`）
const COOLDOWN_SLOTS: usize = 16;
pub const CD_STACK: usize = 0;
pub const CD_PASSIVE: usize = 1;
pub const CD_BURST: usize = 2;
pub const CD_DEFENSE: usize = 3;
pub const CD_LIGHTNING: usize = 4;
pub const CD_LUCK: usize = 5;
pub const CD_G5: usize = 6;
pub const CD_ICD: usize = 7;
pub const CD_REDUCTION: usize = 8;
pub const CD_EXPLOSION: usize = 9;
pub const CD_ULT: usize = 10;
pub const CD_STRIKE: usize = 11;
pub const CD_EXTRA: usize = 12;
pub const CD_CURSE: usize = 13;

/// イマジンごとの戦闘中の状態
#[derive(Clone, Debug)]
pub struct ImagineState {
    pub cooldowns: [Option<f64>; COOLDOWN_SLOTS],
    pub count: f64,
    pub until: f64,
    pub flag: bool,
    pub last_skill: Option<usize>,
    pub form: usize,
    pub token: u64,
    pub ticking: bool,
    pub consumed: f64,
}

impl Default for ImagineState {
    fn default() -> Self {
        ImagineState { cooldowns: [None; COOLDOWN_SLOTS], count: 0.0, until: f64::NEG_INFINITY, flag: false,
                       last_skill: None, form: 0, token: 0, ticking: false, consumed: 0.0 }
    }
}

impl<'a> Sim<'a> {
    pub fn add_stat(&self, ctx: &mut Ctx, target: StatTarget, amount: f64) {
        if amount == 0.0 { return; }
        match target {
            StatTarget::MainStats => {
                ctx.ws.strength_up += amount;
                ctx.ws.intellect_up += amount;
                ctx.ws.agility_up += amount;
            }
            StatTarget::JobMainStat => match self.ch.job.main_stat {
                Some(MainStat::Strength) => ctx.ws.strength_up += amount,
                Some(MainStat::Agility) => ctx.ws.agility_up += amount,
                Some(MainStat::Intellect) => ctx.ws.intellect_up += amount,
                None => {}
            },
            StatTarget::AdaptiveAtkUp => self.add_adaptive_atk_up(ctx, amount),
            StatTarget::Raw(i) => *ctx.ws.field_mut(i) += amount,
            StatTarget::Final(i) => *ctx.fs.field_mut(i) += amount,
            StatTarget::FinalIf(i, stype) => if self.skills[ctx.skill].d.stype == stype { *ctx.fs.field_mut(i) += amount },
        }
    }

    fn idata(&self, s: usize) -> &ImagineData {
        match &self.skills[s].beh { SBeh::Imagine(d) => d, _ => panic!("イマジンではない") }
    }
    /// イマジンの状態の持ち主（Python は名前で持つ: 味方が使う同じイマジンと共有する）
    #[inline]
    fn ikey_of(&self, s: usize) -> usize { self.cc().imagine_state_key.get(s).copied().unwrap_or(s) }
    fn ist(&mut self, s: usize) -> &mut ImagineState { let k = self.ikey_of(s); self.st.imagine.entry(k).or_default() }
    fn ist_ref(&self, s: usize) -> Option<&ImagineState> { self.st.imagine.get(&self.ikey_of(s)) }
    /// `Imagine.ready(battle_state, suffix, seconds)`
    fn iready(&mut self, s: usize, slot: usize, seconds: f64) -> bool {
        let now = self.time;
        let st = self.ist(s);
        super::patterns::cooldown_trigger(&mut st.cooldowns[slot], now, seconds)
    }
    fn icooldown_ready(&self, s: usize, slot: usize) -> bool {
        match self.ist_ref(s).and_then(|st| st.cooldowns[slot]) { Some(r) => self.time + 1e-9 >= r, None => true }
    }
    fn is_own_proc(&self, skill: usize, imagine: usize) -> bool {
        matches!(self.skills[skill].beh, SBeh::ImagineProc { source } | SBeh::MoonCurse { source } if source == self.skills[imagine].d.name)
    }
    pub fn is_pressed_class_skill(&self, skill: usize, include_basic: bool) -> bool {
        let d = &self.skills[skill].d;
        if !d.can_be_lucky { return false; }
        if !include_basic && d.stype == SkillType::Basic { return false; }
        matches!(d.stype, SkillType::Basic | SkillType::Special | SkillType::Mastery | SkillType::Ultimate)
    }
    fn is_class_skill(&self, skill: usize) -> bool {
        matches!(self.skills[skill].d.stype, SkillType::Basic | SkillType::Special | SkillType::Mastery | SkillType::Ultimate)
    }
    fn equipped_imagines(&self) -> Vec<usize> {
        self.ch.equipped.iter().copied().filter(|&s| matches!(self.skills[s].beh, SBeh::Imagine(_))).collect()
    }
    fn reduce_recast(&mut self, skill: usize, seconds: f64) { self.recast_reduce(skill, seconds); }

    /// `Imagine.proc`: 追加の攻撃を作って撃つ
    pub fn imagine_proc(&mut self, s: usize, spec: ProcSpec) -> usize {
        let base = self.skills[s].d.name;
        let full = format!("{}_{}", self.ch.names.names[base as usize], spec.suffix);
        self.spawn_proc(&full, base, spec)
    }

    pub fn spawn_proc(&mut self, name: &str, source: u32, spec: ProcSpec) -> usize {
        let p = self.spawn(self.cc().c.imagine_proc);
        let name_id = self.ch.names.get(name).unwrap_or_else(|| panic!("名前を用意していない: {name}"));
        let mut d = (*self.skills[p].d).clone();
        d.name = name_id;
        d.attacks = (0..spec.count).map(|i| Attack {
            ratio: spec.ratio, fixed: spec.fixed, delay: spec.interval * i as f64, at: None, max_targets: None, tag: i as u32,
        }).collect();
        d.element = spec.element;
        d.luck_effect = spec.luck_effect;
        d.scaling = spec.scaling;
        d.always_crit = spec.always_crit;
        d.can_crit = spec.can_crit;
        d.hit_delay = spec.hit_delay;
        d.tag = spec.tag;
        d.max_targets = spec.max_targets;
        self.skills[p].d = Rc::new(d);
        self.skills[p].damage_weight = spec.weight;
        self.skills[p].beh = SBeh::ImagineProc { source };
        self.trigger_skill(p, 0.0);
        p
    }

    // ---------------------------------------------------------------- Modifier としてのフック
    pub fn imagine_raw(&self, s: usize, d: &ImagineData, ctx: &mut Ctx) {
        match &d.kind {
            ImagineKind::MukuScout { atk_per_stack, .. } => {
                let mut stacks = match self.ist_ref(s) { Some(st) if self.time < st.until => st.count, _ => 0.0 };
                if stacks != 0.0 && self.imagine_effect_active(s) { stacks *= 2.0; }
                if stacks != 0.0 { self.add_adaptive_atk_up(ctx, atk_per_stack * stacks); }
            }
            ImagineKind::FlameHorn { luck, luck_damage, uses, .. } => {
                for &(t, v) in &d.passive_raw { self.add_stat(ctx, t, v); }
                let (_, next) = self.flame_horn_absolute(s, *uses);
                if next.is_none() {
                    ctx.ws.luck_raw += luck;
                    ctx.ws.dmg_luck += luck_damage;
                }
            }
            ImagineKind::ScalingRemnant { raw, bonus, per_10k, cap, .. } => {
                for &(t, v) in &d.passive_raw { self.add_stat(ctx, t, v); }
                let value = *ctx.ws.field_mut(*raw);
                let b = pmin(*cap, per_10k * py_floordiv(value, 10000.0));
                *ctx.ws.field_mut(*bonus) += b;
            }
            _ => {
                if d.raw_live { for &(t, v) in &d.passive_raw { self.add_stat(ctx, t, v); } }
            }
        }
    }

    /// `modify_settled`（率が決まった後）
    pub fn imagine_settled(&self, s: usize, d: &ImagineData, ctx: &mut Ctx) {
        match &d.kind {
            ImagineKind::Predator { atk, max, per_mastery, cap, .. } => {
                let until = self.ist_ref(s).map_or(0.0, |st| if st.flag { st.until } else { 0.0 });
                if self.time >= until { return; }
                let stat = &ctx.fs;
                let stacks = pmin(*max, (stat.fast / 0.10 + 1e-9).floor());
                let mut per_stack = *atk;
                if self.imagine_effect_active(s) {
                    per_stack += pmin((stat.mastery / 0.05 + 1e-9).floor() * per_mastery, *cap);
                }
                let amount = stacks * per_stack;
                if self.ch.job.physical { ctx.fs.atk += ctx.ws.atk * amount; } else { ctx.fs.atk_magic += ctx.ws.atk_magic * amount; }
            }
            _ => {}
        }
    }

    pub fn imagine_final(&self, s: usize, d: &ImagineData, ctx: &mut Ctx) {
        for &(t, v) in &d.passive_final { self.add_stat(ctx, t, v); }
        // passive_final
        match &d.kind {
            ImagineKind::Igoleus { stack, .. } => {
                if let Some(st) = self.ist_ref(s) { if self.time < st.until { ctx.fs.dmg_crit += st.count * stack; } }
            }
            ImagineKind::FrenziedOverlord { per, max, .. } => {
                let amount = if self.imagine_effect_active(s) { max * per * 2.0 } else { self.overlord_count(s) * per };
                ctx.fs.all_element_bonus += amount;
            }
            ImagineKind::KillerCrabSpider { stack, max, .. } => {
                if !self.skills[ctx.skill].d.luck_effect { return; }
                let count = if self.imagine_effect_active(s) { *max } else {
                    match self.ist_ref(s) { Some(st) if self.time < st.until => st.count, _ => 0.0 }
                };
                ctx.fs.all_element_bonus += count * stack;
            }
            ImagineKind::DarkMistSwordsman { per, .. } => {
                if ctx.skill == s { ctx.fs.dmg_bonus += per * self.ist_ref(s).map_or(0.0, |st| st.consumed); }
            }
            ImagineKind::KokuraiVanguard { penalty, .. } => {
                if ctx.skill != s { ctx.fs.damage_multiplier *= 1.0 - penalty; }
            }
            ImagineKind::Tonatiuh { crit_damage, .. } => {
                if self.skills[ctx.skill].d.stype == SkillType::Basic {
                    ctx.fs.dmg_crit += crit_damage * self.tonatiuh_count(s);
                }
            }
            _ => {}
        }
    }

    pub fn apply_active(&self, s: usize, ctx: &mut Ctx, strength: f64, raw: bool, counts: BuffCounts) {
        let SBeh::Imagine(d) = &self.skills[s].beh else { return };
        let table = if raw { &d.active_raw } else { &d.active_final };
        for &(t, v) in table { self.add_stat(ctx, t, v * strength); }
        if raw {
            if let ImagineKind::Boyce { atk, per, attack_speed, chant_speed, max, .. } = &d.kind {
                // 延長されるのは速度のボーナスだけ（攻撃力アップは元の期限で切れる）
                if counts.extensions == 0.0 || self.time < counts.atk_until {
                    self.add_adaptive_atk_up(ctx, (atk + counts.stacks * per) * strength);
                }
                if counts.stacks >= *max {
                    ctx.ws.attack_speed_bonus += attack_speed * strength;
                    ctx.ws.chant_speed_bonus += chant_speed * strength;
                }
            }
            return;
        }
        match &d.kind {
            ImagineKind::Denvel { dmg, per_hp, cap, hp_step, .. } => {
                let bonus = dmg + per_hp * (ctx.fs.hp / hp_step).floor();
                ctx.fs.dmg_bonus += pmin(bonus, *cap) * strength;
            }
            ImagineKind::Igoleus { threshold, conversion, cap, .. } => {
                ctx.crit_excess.push((*threshold, conversion * strength, cap * strength));
            }
            ImagineKind::GensaiNappo { gale_dmg, .. } => ctx.fs.dmg_bonus += gale_dmg * strength,
            ImagineKind::BloodBowl { extra, .. } => {
                if self.is_class_skill(ctx.skill) || self.skills[ctx.skill].d.luck_effect {
                    ctx.fs.extra_atk_ratio += extra * strength;
                }
            }
            ImagineKind::Lolora { per, .. } => {
                if self.skills[ctx.skill].d.name == self.skills[s].d.name { return; }
                ctx.fs.dmg_bonus += counts.stacks * per * strength;
            }
            ImagineKind::StormGoblinKing { luck_effect, .. } => {
                if self.skills[ctx.skill].d.luck_effect { ctx.fs.dmg_bonus += luck_effect * strength; }
            }
            ImagineKind::MoonAndHaze { luck_crit, drop, per_drop, max_drops, .. } => {
                if self.skills[ctx.skill].d.luck_effect {
                    let drops = pmin(*max_drops, (counts.hits / per_drop).floor());
                    ctx.fs.crit += (luck_crit - drops * drop) * strength;
                }
            }
            ImagineKind::GoblinGuard { defense_down } => {
                if self.ch.job.physical { ctx.fs.defense_down += defense_down * strength; }
            }
            ImagineKind::ScalingRemnant { rate_field, per_step, step, threshold, class_dmg, recast, .. } => {
                let rate = *ctx.fs.field_mut(*rate_field);
                let steps = py_floordiv(rate, *step).trunc();
                let atk = if self.ch.job.physical { ctx.fs.atk } else { ctx.fs.atk_magic };
                ctx.fs.atk_all_element += atk * per_step * steps * strength;
                if rate >= *threshold && self.is_class_skill(ctx.skill) {
                    if *class_dmg != 0.0 {
                        let amount = class_dmg * strength;
                        ctx.fs.dmg_bonus += amount;
                        ctx.fs.main_target_dmg_bonus += amount;
                    }
                    if *recast != 0.0 { ctx.fs.recast_speed += recast * strength; }
                }
            }
            _ => {}
        }
    }

    /// ゴブリンキングが付けるバフ（`_GoblinBuff`）
    pub fn goblin_buff(&self, imagine: usize, strength: f64, cls: u32, ctx: &mut Ctx, raw: bool) {
        let gb = &self.cc().goblin_buffs;
        let Some(info) = gb.get(&cls) else { return };
        let refine = self.idata(imagine).refine as usize;
        for (t, values) in &info.effects {
            if is_raw_target(t) == raw { self.add_stat(ctx, *t, values[refine.min(values.len() - 1)] * strength); }
        }
        if !raw {
            match info.special {
                1 => if self.skills[ctx.skill].d.luck_effect { ctx.fs.dmg_bonus += info.special_values[refine] * strength },
                2 => if self.ch.job.physical {
                    // 同じ効果は1つのみ有効: ゴブリン衛士（自分・味方）の分を超えるところだけ足す
                    let mut other = 0.0;
                    for &a in &self.actives {
                        if let Beh::ImagineBuff { imagine, strength, .. } = self.mods[self.active_pool[a].modifier].beh {
                            if let ImagineKind::GoblinGuard { defense_down } = self.idata(imagine).kind {
                                other = pmax(other, defense_down * strength);
                            }
                        }
                    }
                    ctx.fs.defense_down += pmax(0.0, info.special_values[refine] - other) * strength;
                },
                _ => {}
            }
        }
    }

    pub fn lolora_base_final(&self, imagine: usize, strength: f64, ctx: &mut Ctx) {
        if self.skills[ctx.skill].d.name != self.skills[imagine].d.name {
            if let ImagineKind::Lolora { dmg, .. } = self.idata(imagine).kind { ctx.fs.dmg_bonus += dmg * strength; }
        }
    }

    pub fn imagine_effect_active(&self, s: usize) -> bool {
        let SBeh::Imagine(d) = &self.skills[s].beh else { return false };
        if d.effect_never { return false; }
        self.imagine_active_buff(s).is_some()
    }

    /// `Imagine.active_buff`（自分のバフ。味方から受けた分は数えない）
    pub fn imagine_active_buff(&self, s: usize) -> Option<usize> {
        let SBeh::Imagine(d) = &self.skills[s].beh else { return None };
        self.actives.iter().copied().find(|&a| {
            let m = &self.mods[self.active_pool[a].modifier];
            self.is_a(m.cls, d.buff_cls) && !matches!(m.beh, Beh::ImagineBuff { party_share: true, .. })
        })
    }

    fn flame_horn_absolute(&self, s: usize, uses: f64) -> (f64, Option<f64>) {
        match self.ist_ref(s) {
            None => (uses, None),
            Some(st) => {
                let next = if st.flag { Some(st.until) } else { None };
                match next {
                    Some(n) if self.time >= n => (uses, None),
                    _ => (if st.ticking { st.count } else { uses }, next),
                }
            }
        }
    }

    fn overlord_count(&self, s: usize) -> f64 {
        match self.ist_ref(s) {
            None => 0.0,
            Some(st) => if st.flag && self.time >= st.until { 0.0 } else { st.count },
        }
    }

    fn tonatiuh_count(&self, s: usize) -> f64 {
        match self.ist_ref(s) { None => 0.0, Some(st) => if self.time > st.until { 0.0 } else { st.count } }
    }

    // ---------------------------------------------------------------- 使用
    pub fn imagine_on_use(&mut self, s: usize, d: &ImagineData) {
        match &d.kind {
            ImagineKind::MukuScout { stacks, stack_duration, .. } => {
                let now = self.time;
                let st = self.ist(s);
                st.count = *stacks;
                st.until = now + stack_duration;
                let k = self.ikey_of(s);
                self.st.scout_hits.entry(k).or_default().clear();
                self.imagine_default_use(s, d);
            }
            ImagineKind::Denvel { interval, .. } => {
                self.imagine_default_use(s, d);
                self.st.token_counter += 1;
                let token = self.st.token_counter;
                self.ist(s).token = token;
                let attached_at = self.time + self.ch.job.imagine_buff_delay;
                self.schedule_periodic(*interval, Periodic::DenvelDrain { skill: s, token, attached_at }, None);
            }
            ImagineKind::StreamShadow { interval, .. } => {
                self.imagine_default_use(s, d);
                self.st.token_counter += 1;
                let token = self.st.token_counter;
                let st = self.ist(s);
                st.token = token;
                st.count = 0.0;
                let start = self.ch.job.imagine_buff_delay;
                let until = self.time + start + d.duration;
                self.schedule_periodic(*interval, Periodic::StreamBurst { skill: s, token, until }, Some(start + interval));
            }
            ImagineKind::GensaiNappo { forms, beat, .. } => {
                let previous = self.ist(s).last_skill;
                let kind = previous.map(|p| self.skills[p].d.stype);
                let form = match kind { Some(SkillType::Mastery) => 1, Some(SkillType::Ultimate) => 2, Some(SkillType::Imagine) => 3, _ => 0 };
                self.ist(s).form = form;
                let reduction = forms[form].1;
                if reduction != 0.0 {
                    let recast = self.skills[s].d.recast;
                    self.reduce_recast(s, recast * reduction);
                }
                if form == 2 {
                    let e = self.buff(Beh::ImagineBuff { imagine: s, strength: 1.0, party_share: false, counts: BuffCounts::default() }, d.buff_cls, d.buff_hooks);
                    let duration = match &d.kind { ImagineKind::GensaiNappo { gale_duration, .. } => *gale_duration, _ => 0.0 };
                    self.refresh_buff(e, duration);
                } else if form == 3 {
                    let p = previous.unwrap();
                    let other = if self.skills[p].d.charge_time != 0.0 { self.skills[p].d.charge_time } else { self.skills[p].d.recast };
                    self.reduce_recast(p, other * beat);
                }
            }
            ImagineKind::Lolora { last_hit, .. } => {
                let e = self.buff(Beh::ImagineBuff { imagine: s, strength: 1.0, party_share: false, counts: BuffCounts::default() }, d.buff_cls, d.buff_hooks);
                self.refresh_buff(e, d.duration + last_hit);
            }
            ImagineKind::GoblinKing { forest, storm, king_share, goblins } => {
                // (ゴブリン, 重み)。期待値の1本道では抽選せず、全部を確率の重みで呼ぶ（`GoblinKing._summons`）
                let summons: Vec<(usize, f64)> = if self.accumulate {
                    vec![(0, 0.5), (1, 0.5), (2, *forest), (3, *storm * (1.0 - *king_share)), (4, *storm * *king_share)]
                } else {
                    let stream = self.stream(&self.ikey(s, "summon"));
                    let mut summons = vec![(if self.random_at(stream) < 0.5 { 0usize } else { 1 }, 1.0)];
                    if self.random_at(stream) < *forest { summons.push((2, 1.0)); }
                    if self.random_at(stream) < *storm {
                        let king = self.random_at(stream) < *king_share;
                        summons.push((if king { 4 } else { 3 }, 1.0));
                    }
                    summons
                };
                const NAMES: [&str; 5] = ["guard", "archer", "forest_warrior", "storm_warrior", "storm_king"];
                for (g, weight) in summons {
                    if weight <= 0.0 { continue; }
                    let (ratio, fixed, cls, duration) = goblins[g];
                    let mut spec = ProcSpec::new(NAMES[g], ratio).fixed(fixed);
                    spec.weight = weight;
                    if g != 0 { spec = spec.area(); }
                    self.imagine_proc(s, spec);
                    let e = self.buff(Beh::GoblinBuff { imagine: s, strength: weight }, cls, H_ARAW | H_AFINAL);
                    self.refresh_buff(e, duration);
                }
            }
            ImagineKind::DarkMistSwordsman { .. } => {
                let st = self.ist(s);
                st.consumed = st.count;
                st.count = 0.0;
            }
            ImagineKind::ValleyHunter { .. } => self.ist(s).count = 0.0,
            _ => self.imagine_default_use(s, d),
        }
    }

    /// 「ランダムに1〜3回」（`purple.random_count`）。期待値の1本道では平均の2回
    fn random_count(&mut self, s: usize, suffix: &str) -> usize {
        if self.accumulate { return 2; }
        let stream = self.stream(&self.ikey(s, suffix));
        self.streams[stream].randint(1, 3) as usize
    }

    fn ikey(&self, s: usize, suffix: &str) -> String {
        format!("_imagine_{}_{}", self.ch.names.names[self.skills[s].d.name as usize], suffix)
    }

    fn imagine_default_use(&mut self, s: usize, d: &ImagineData) {
        if d.duration == 0.0 { return; }
        let delay = self.ch.job.imagine_buff_delay;
        if delay == 0.0 {
            self.receive_active(s, 1.0);
            return;
        }
        self.schedule_periodic(delay, Periodic::ImagineApply { skill: s }, Some(delay));
    }

    pub fn receive_active(&mut self, s: usize, strength: f64) -> bool {
        let SBeh::Imagine(d) = self.skills[s].beh.clone() else { return false };
        if d.party_lockout != 0.0 {
            let name = self.skills[s].d.name;
            let until = self.st.lockouts.get(&name).copied().unwrap_or(f64::NEG_INFINITY);
            if self.time < until - 1e-9 { return false; }
            self.st.lockouts.insert(name, self.time + d.party_lockout);
        }
        let e = self.buff(Beh::ImagineBuff { imagine: s, strength, party_share: false, counts: BuffCounts::default() }, d.buff_cls, d.buff_hooks);
        self.refresh_buff(e, d.duration);
        true
    }

    pub fn denvel_drain(&mut self, s: usize, token: u64, attached_at: f64) -> bool {
        if self.ist(s).token != token { return false; }
        if !self.imagine_effect_active(s) { return self.time < attached_at + 1e-9; }
        let ImagineKind::Denvel { rate, .. } = self.idata(s).kind else { return false };
        let r = self.cc().r_hp;
        let hp = self.resources[r];
        let amount = pmin(hp.maximum * rate, pmax(0.0, hp.current - 1.0));
        if amount > 0.0 { self.spend_resource(r, amount); }
        true
    }

    pub fn imagine_on_finish(&mut self, s: usize) {
        if let ImagineKind::VoidOgre { erosion, fixed, stacks, ticks, .. } = self.idata(s).kind {
            let mut spec = ProcSpec::new("erosion", erosion * stacks).fixed(fixed * stacks);
            spec.count = ticks as usize;
            spec.interval = 1.0;
            spec.hit_delay = 1.0;
            self.imagine_proc(s, spec);
        }
    }

    pub fn imagine_attacks_for(&mut self, s: usize) -> Option<Vec<Attack>> {
        let kind = self.idata(s).kind.clone();
        match kind {
            ImagineKind::GensaiNappo { forms, .. } => {
                let form = self.ist_ref(s).map_or(0, |st| st.form);
                Some(vec![forms[form].0])
            }
            ImagineKind::CabbageCruel { .. } => {
                let n = self.random_count(s, "lightning");
                Some(self.repeat_attacks(s, n))
            }
            ImagineKind::KokuraiVanguard { .. } => {
                let st = self.ist(s);
                let count = 1 + st.count.trunc() as usize;
                st.count = 0.0;
                Some(self.repeat_attacks(s, count))
            }
            _ => None,
        }
    }

    fn repeat_attacks(&self, s: usize, n: usize) -> Vec<Attack> {
        let base = &self.skills[s].d.attacks;
        let mut out = Vec::new();
        for _ in 0..n { out.extend(base.iter().copied()); }
        out
    }

    pub fn imagine_can_use(&mut self, s: usize) -> bool {
        match self.idata(s).kind {
            ImagineKind::ValleyHunter { .. } => self.ist_ref(s).map_or(0.0, |st| st.count) >= 1.0 - 1e-9,
            _ => true,
        }
    }

    pub fn imagine_battle_start(&mut self, s: usize) {
        match self.idata(s).kind {
            ImagineKind::ThunderOgre { interval, .. } | ImagineKind::ValleyVanguard { interval, .. } => {
                self.schedule_periodic(interval, Periodic::ImaginePulse { skill: s }, None);
            }
            _ => {}
        }
    }

    pub fn imagine_pulse(&mut self, s: usize) -> bool {
        if self.events.is_empty() { return false; }
        match self.idata(s).kind {
            ImagineKind::ThunderOgre { lightning, reduction, .. } => {
                self.imagine_proc(s, ProcSpec::new("lightning", lightning).element(Elem::Thunder).one_target());
                self.reduce_recast(s, reduction);
            }
            ImagineKind::ValleyVanguard { pulse, .. } => { self.imagine_proc(s, ProcSpec::new("pulse", pulse).area()); }
            _ => return false,
        }
        true
    }

    /// 渓流の異影のダミーが2秒ごとに出すダメージ
    pub fn stream_burst(&mut self, s: usize, token: u64, until: f64) -> bool {
        if self.ist(s).token != token || self.time > until + 1e-9 { return false; }
        let ImagineKind::StreamShadow { ratio, burst_cls, .. } = self.idata(s).kind else { return false };
        let taken = std::mem::replace(&mut self.ist(s).count, 0.0);
        if taken > 0.0 {
            let e = self.spawn(burst_cls);
            self.skills[e].flat_damage = Some(taken * ratio);
            self.set_single_attack(e, 0.0, 0.0);
            self.trigger_skill(e, 0.0);
        }
        true
    }

    /// 主対象にだけ乗る汎用ダメージ（蝕花の残影）を、ほかの敵のダメージから引く
    pub fn main_target_adjust(&self, ctx: &Ctx, damages: &mut [f64], indices: &[usize]) {
        let extra = ctx.fs.main_target_dmg_bonus;
        let region = 1.0 + ctx.fs.dmg_bonus + ctx.fs.skill_dmg_bonus;
        if extra == 0.0 || region <= 0.0 { return; }
        let Some(target) = &self.target else { return };
        let lead = target.alive_indices()[0];
        for (position, &index) in indices.iter().enumerate() {
            if index != lead { damages[position] *= (region - extra) / region; }
        }
    }

    pub fn bandit_burn_tick(&mut self, s: usize) -> bool {
        let until = self.ist(s).until;
        if self.time > until + 1e-9 || self.events.is_empty() {
            self.ist(s).ticking = false;
            return false;
        }
        if let ImagineKind::ForeignBanditChief { burn, .. } = self.idata(s).kind {
            let mut spec = ProcSpec::new("burn", burn).luck().element(Elem::Fire);
            spec.luck_effect = true;
            self.imagine_proc(s, spec);
        }
        true
    }

    // ---------------------------------------------------------------- 命中
    pub fn imagine_on_hit(&mut self, s: usize, d: &ImagineData, ctx: &Ctx, result: &AttackResult) {
        let skill = ctx.skill;
        let now = self.time;
        match d.kind.clone() {
            ImagineKind::MukuScout { stacks, hits_per_stack, window, stack_duration, .. } => {
                // 幸運の一撃もゲームの表示では別の1回（期待値の1本道では確率を積んで数える）
                let lucky = self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky"));
                let st = self.ist(s);
                if now >= st.until { st.count = 0.0; }
                let k = self.ikey_of(s);
                let hits = self.st.scout_hits.entry(k).or_default();
                hits.push(now);
                for _ in 0..lucky { hits.push(now); }
                while !hits.is_empty() && hits[0] < now - window - 1e-9 { hits.remove(0); }
                if hits.len() as f64 >= hits_per_stack {
                    hits.clear();
                    let st = self.ist(s);
                    st.count = pmin(st.count + 1.0, stacks);
                    st.until = now + stack_duration;
                }
            }
            ImagineKind::Igoleus { max, duration, .. } => {
                if self.critical_events(ctx, result, |sim: &Self| sim.ikey(s, "crit")) == 0 { return; }
                let chance = ctx.fs.crit;
                let key = self.ikey(s, "stack");
                if self.roll_chance(chance, &key) == 0 { return; }
                if !self.iready(s, CD_STACK, 0.1) { return; }
                let st = self.ist(s);
                st.count = pmin(max, (if now < st.until { st.count } else { 0.0 }) + 1.0);
                st.until = now + duration;
            }
            ImagineKind::Predator { duration, .. } => {
                if self.skills[skill].d.stype == SkillType::Mastery {
                    let st = self.ist(s);
                    st.flag = true;
                    st.until = now + duration;
                }
            }
            ImagineKind::BloodBowl { burst, every, .. } => {
                if self.is_own_proc(skill, s) { return; }
                if self.ist(s).flag {
                    self.ist(s).flag = false;
                    self.imagine_proc(s, ProcSpec::new("burst", burst).area());
                }
                if self.is_class_skill(skill) {
                    let st = self.ist(s);
                    st.count += 1.0;
                    if st.count >= every { st.count = 0.0; st.flag = true; }
                }
            }
            ImagineKind::Olvera { chance, duration, burst, icd } => {
                if skill == s {
                    let key = self.ikey(s, "roll");
                    let hit = self.roll_chance(chance, &key) != 0;
                    if hit { self.ist(s).until = now + duration; }
                    return;
                }
                if self.is_own_proc(skill, s) || now >= self.ist(s).until { return; }
                if self.iready(s, CD_BURST, icd) { self.imagine_proc(s, ProcSpec::new("burst", burst).fixed(10.0)); }
            }
            ImagineKind::Lolora { hits, max, max_ext, ext, drain, n_hits, base_cls, .. } => {
                let active = self.imagine_active_buff(s);
                let duration = d.duration;
                if skill == s {
                    match active {
                        None => {
                            let e = self.buff(Beh::LoloraBase { imagine: s, strength: 1.0 }, base_cls, H_ARAW | H_AFINAL);
                            self.refresh_buff(e, duration);
                        }
                        Some(a) => {
                            let m = self.active_pool[a].modifier;
                            let mut own = 0.0;
                            if let Beh::ImagineBuff { counts, .. } = &mut self.mods[m].beh { counts.own_hits += 1.0; own = counts.own_hits; }
                            if own == n_hits {
                                let e = self.buff(Beh::LoloraBase { imagine: s, strength: 1.0 }, base_cls, H_ARAW | H_AFINAL);
                                self.refresh_buff(e, duration);
                            }
                        }
                    }
                }
                let Some(a) = active else { return };
                let m = self.active_pool[a].modifier;
                if result.damage > 0.0 {
                    let r = self.cc().r_hp;
                    self.gain_resource(r, result.damage * drain);
                }
                let mut counts = match self.mods[m].beh { Beh::ImagineBuff { counts, .. } => counts, _ => return };
                counts.hits += 1.0;
                let extend;
                if counts.hits % hits != 0.0 {
                    extend = false;
                } else if counts.stacks < max {
                    counts.stacks += 1.0;
                    extend = false;
                } else if counts.extensions < max_ext {
                    counts.extensions += 1.0;
                    extend = true;
                } else { extend = false; }
                if let Beh::ImagineBuff { counts: c, .. } = &mut self.mods[m].beh { *c = counts; }
                if extend {
                    let remaining = self.active_pool[a].expire_time - self.time;
                    self.refresh_existing(m, remaining + ext);
                }
            }
            ImagineKind::DefenseStrike { ratio, needs_active } => {
                if self.is_own_proc(skill, s) { return; }
                if needs_active && !self.imagine_effect_active(s) { return; }
                if self.iready(s, CD_DEFENSE, 1.0) {
                    let mut spec = ProcSpec::new("defense_strike", ratio);
                    spec.scaling = Scaling::Defense;
                    self.imagine_proc(s, spec);
                }
            }
            ImagineKind::RagingGold { lightning } => self.raging_gold_hit(s, skill, lightning),
            ImagineKind::ForeignBanditChief { duration, interval, icd, .. } => {
                if self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky")) == 0 { return; }
                if !self.iready(s, CD_LUCK, icd) { return; }
                let st = self.ist(s);
                st.until = now + duration;
                if st.ticking { return; }
                st.ticking = true;
                self.schedule_periodic(interval, Periodic::BanditBurn { skill: s }, None);
            }
            ImagineKind::StormGoblinKing { meteor, icd, g5, .. } => {
                if self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky")) == 0 { return; }
                if self.iready(s, CD_LUCK, icd) {
                    let mut spec = ProcSpec::new("meteor", meteor);
                    spec.luck_effect = true;
                    self.imagine_proc(s, spec);
                    if d.refine == 5 && self.iready(s, CD_G5, 1.0) { self.reduce_recast(s, g5); }
                }
            }
            ImagineKind::KingGilmy { chance, reduction, icd, .. } => {
                if self.is_own_proc(skill, s) { return; }
                if self.ist(s).flag || !self.icooldown_ready(s, CD_ICD) { return; }
                let key = self.ikey(s, "roll");
                let hit = self.roll_chance(chance, &key) != 0;
                if hit {
                    self.iready(s, CD_ICD, icd);
                    self.reduce_recast(s, reduction);
                    self.ist(s).flag = true;
                }
            }
            ImagineKind::GoblinWarlord { reduction } => {
                if self.skills[skill].d.stype != SkillType::Mastery || !self.imagine_effect_active(s) { return; }
                if self.iready(s, CD_REDUCTION, 1.0) { self.reduce_recast(s, reduction); }
            }
            ImagineKind::FlameHorn { explosion, uses, .. } => {
                if !self.imagine_effect_active(s) { return; }
                if self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky")) == 0 { return; }
                if self.iready(s, CD_EXPLOSION, 0.1) {
                    let mut spec = ProcSpec::new("explosion", explosion).fixed(5.0);
                    spec.luck_effect = true;
                    self.imagine_proc(s, spec);
                    let st = self.ist(s);
                    st.flag = false;
                    st.ticking = true;
                    st.count = uses;
                }
            }
            ImagineKind::KillerCrabSpider { explosion, max, duration, icd, .. } => {
                if self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky")) == 0 { return; }
                if self.iready(s, CD_LUCK, icd) {
                    let mut spec = ProcSpec::new("explosion", explosion);
                    spec.luck_effect = true;
                    self.imagine_proc(s, spec);
                    let st = self.ist(s);
                    st.count = pmin(max, (if now < st.until { st.count } else { 0.0 }) + 1.0);
                    st.until = now + duration;
                }
            }
            ImagineKind::VoidOgre { erosion_name, .. } => {
                if self.skills[skill].d.name == erosion_name {
                    let r = self.cc().r_hp;
                    self.gain_resource(r, result.damage);
                }
            }
            ImagineKind::LuckProc { ratio, icd, suffix, element } => {
                if self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky")) == 0 { return; }
                if self.iready(s, CD_LUCK, icd) {
                    let mut spec = ProcSpec::new(suffix, ratio);
                    spec.luck_effect = true;
                    spec.element = element;
                    self.imagine_proc(s, spec);
                }
            }
            ImagineKind::MukuWarrior { strike, icd } => {
                let st = self.skills[skill].d.stype;
                if !matches!(st, SkillType::Basic | SkillType::Special | SkillType::Mastery | SkillType::Ultimate | SkillType::Imagine) { return; }
                if self.critical_events(ctx, result, |sim: &Self| sim.ikey(s, "crit")) == 0 { return; }
                if self.iready(s, CD_STRIKE, icd) {
                    let mut spec = ProcSpec::new("strike", strike);
                    spec.always_crit = true;
                    self.imagine_proc(s, spec);
                }
            }
            ImagineKind::EvilHealer { extra, interval } => {
                if self.is_own_proc(skill, s) { return; }
                if self.iready(s, CD_EXTRA, interval) {
                    let mut spec = ProcSpec::new("extra", extra);
                    spec.can_crit = false;
                    self.imagine_proc(s, spec);
                }
            }
            ImagineKind::CabbageCruel { explosion, icd } => {
                if self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky")) == 0 { return; }
                if self.iready(s, CD_LUCK, icd) {
                    let n = self.random_count(s, "explosions");
                    let mut spec = ProcSpec::new("explosion", explosion).element(Elem::Fire);
                    spec.luck_effect = true;
                    spec.count = n;
                    self.imagine_proc(s, spec);
                }
            }
            ImagineKind::StreamShadow { burst_cls, .. } => {
                if self.skills[skill].cls == burst_cls || !self.imagine_effect_active(s) { return; }
                let tag = self.target_tag(skill);
                let sk = &self.skills[skill];
                if (sk.flat_damage.is_some() && tag != Tag::Full) || sk.target_indices.is_some() { return; }
                let reached = result.target_damages.as_ref().map_or(1, |d| d.len());
                for limit in [sk.d.max_targets, ctx.attack.and_then(|a| a.max_targets)] {
                    if let Some(l) = limit { if l <= reached { return; } }
                }
                if reached > 0 { self.ist(s).count += result.primary_damage() * crate::sim::extra_target_rate(tag, reached); }
            }
            ImagineKind::MoonAndHaze { curse, icd, curse_cls, .. } => {
                if self.skills[skill].d.luck_effect {
                    if let Some(a) = self.imagine_active_buff(s) {
                        let m = self.active_pool[a].modifier;
                        if let Beh::ImagineBuff { counts, .. } = &mut self.mods[m].beh { counts.hits += 1.0; }
                    }
                }
                if self.is_own_proc(skill, s) { return; }
                if self.lucky_events(ctx, result, |sim: &Self| sim.ikey(s, "lucky")) != 0 && self.iready(s, CD_CURSE, icd) {
                    let name = format!("{}_curse", self.ch.names.names[self.skills[s].d.name as usize]);
                    let mut spec = ProcSpec::new("curse", curse);
                    spec.luck_effect = true;
                    spec.always_crit = true;
                    let p = self.spawn_proc_with(&name, self.skills[s].d.name, spec, curse_cls);
                    let _ = p;
                }
            }
            ImagineKind::Tonatiuh { echo, echo_cls, .. } => {
                if self.skills[skill].d.stype != SkillType::Basic { return; }
                if self.time > self.ist(s).until { self.ist(s).count = 0.0; }
                self.ist(s).count = 0.0;
                if let Some(a) = self.imagine_active_buff(s) {
                    if result.damage != 0.0 {
                        let m = self.active_pool[a].modifier;
                        let strength = match self.mods[m].beh { Beh::ImagineBuff { strength, .. } => strength, _ => 1.0 };
                        let e = self.spawn(echo_cls);
                        self.skills[e].flat_damage = Some(result.damage * echo * strength);
                        self.set_single_attack(e, 0.0, 0.0);
                        self.trigger_skill(e, 0.0);
                    }
                }
            }
            _ => {}
        }
    }

    fn spawn_proc_with(&mut self, name: &str, source: u32, spec: ProcSpec, cls: u32) -> usize {
        let p = self.spawn_proc(name, source, spec);
        let template = self.ch.content.templates.get(&cls).cloned();
        if let Some(t) = template {
            self.skills[p].cls = t.cls;
            self.skills[p].hooks = t.hooks;
            self.skills[p].beh = SBeh::MoonCurse { source };
        }
        p
    }

    pub fn raging_gold_hit(&mut self, s: usize, skill: usize, lightning: f64) {
        if self.is_own_proc(skill, s) || !self.imagine_effect_active(s) { return; }
        if self.iready(s, CD_LIGHTNING, 0.5) {
            self.imagine_proc(s, ProcSpec::new("lightning", lightning).fixed(5.0).element(Elem::Thunder));
        }
    }

    // ---------------------------------------------------------------- 使用（ほかのスキル）
    pub fn imagine_on_cast(&mut self, s: usize, d: &ImagineData, skill: usize) {
        let now = self.time;
        match d.kind.clone() {
            ImagineKind::GensaiNappo { passive, .. } => {
                if skill == s { return; }
                let pressed = self.is_pressed_class_skill(skill, true);
                if pressed || self.skills[skill].d.stype == SkillType::Imagine {
                    self.ist(s).last_skill = Some(skill);
                    if pressed && self.iready(s, CD_PASSIVE, 1.0) {
                        for i in self.equipped_imagines() { self.reduce_recast(i, passive); }
                    }
                }
            }
            ImagineKind::FrenziedOverlord { max, lock, .. } => {
                if !self.is_pressed_class_skill(skill, false) { return; }
                let name = self.skills[skill].d.name;
                let st = self.ist(s);
                if st.flag && now >= st.until { st.count = 0.0; st.flag = false; }
                if st.flag { st.last_skill = Some(name as usize); return; }
                if st.last_skill == Some(name as usize) {
                    st.count = 0.0;
                } else {
                    st.count += 1.0;
                    if st.count >= max { st.count = max; st.flag = true; st.until = now + lock; }
                }
                st.last_skill = Some(name as usize);
            }
            ImagineKind::Boyce { max, max_ext, ext, .. } => {
                if self.skills[skill].d.stype != SkillType::Special || !self.is_pressed_class_skill(skill, true) { return; }
                let Some(a) = self.imagine_active_buff(s) else { return };
                let m = self.active_pool[a].modifier;
                let mut counts = match self.mods[m].beh { Beh::ImagineBuff { counts, .. } => counts, _ => return };
                let mut extend = false;
                if counts.stacks < max { counts.stacks += 1.0; }
                else if counts.extensions < max_ext {
                    if counts.extensions == 0.0 { counts.atk_until = self.active_pool[a].expire_time; }
                    counts.extensions += 1.0;
                    extend = true;
                }
                if let Beh::ImagineBuff { counts: c, .. } = &mut self.mods[m].beh { *c = counts; }
                if extend {
                    let remaining = self.active_pool[a].expire_time - self.time;
                    self.refresh_existing(m, remaining + ext);
                }
            }
            ImagineKind::KingGilmy { extra, .. } => {
                if skill == s || !(self.is_pressed_class_skill(skill, true) || self.skills[skill].d.stype == SkillType::Imagine) { return; }
                if self.ist(s).flag {
                    self.ist(s).flag = false;
                    self.imagine_proc(s, ProcSpec::new("tide", extra).one_target());
                }
            }
            ImagineKind::FlameHorn { uses, cooldown, active_cooldown, .. } => {
                if self.skills[skill].d.stype != SkillType::Mastery || !self.is_pressed_class_skill(skill, true) { return; }
                let dd = &self.skills[skill].d;
                if dd.attacks.is_empty() && dd.channel_attacks.is_empty() { return; }
                let (current, next) = self.flame_horn_absolute(s, uses);
                if next.is_some() { return; }
                let left = current - 1.0;
                let mut grant = None;
                if left <= 0.0 {
                    let cd = if self.imagine_effect_active(s) { active_cooldown } else { cooldown };
                    grant = Some(now + cd);
                }
                let st = self.ist(s);
                st.ticking = true;
                match grant {
                    Some(g) => { st.flag = true; st.until = g; }
                    None => { st.flag = false; }
                }
                st.count = left;
            }
            ImagineKind::DeepGreenFang { reduction } => {
                if !self.is_pressed_class_skill(skill, true) || !self.imagine_effect_active(s) { return; }
                if !self.iready(s, CD_ULT, 1.0) { return; }
                let ults: Vec<usize> = self.ch.equipped.iter().copied().filter(|&e| self.skills[e].d.stype == SkillType::Ultimate).collect();
                for u in ults { self.reduce_recast(u, reduction); }
            }
            ImagineKind::DarkMistSwordsman { max, .. } => {
                if self.skills[skill].d.stype == SkillType::Mastery && self.is_pressed_class_skill(skill, true) {
                    let st = self.ist(s);
                    st.count = pmin(max, st.count + 1.0);
                }
            }
            ImagineKind::KokuraiVanguard { reduction, max, .. } => {
                if !self.is_pressed_class_skill(skill, false) { return; }
                for i in self.equipped_imagines() { self.reduce_recast(i, reduction); }
                let st = self.ist(s);
                st.count = pmin(max, st.count + 1.0);
            }
            ImagineKind::Tonatiuh { max, duration, .. } => {
                if self.skills[skill].d.stype == SkillType::Mastery && self.is_pressed_class_skill(skill, true) {
                    let st = self.ist(s);
                    if now > st.until { st.count = 0.0; }
                    st.count = pmin(max, st.count + 1.0);
                    st.until = now + duration;
                }
            }
            ImagineKind::ValleyHunter { charge } => {
                if self.is_pressed_class_skill(skill, true) {
                    let st = self.ist(s);
                    st.count = pmin(1.0, st.count + charge);
                }
            }
            ImagineKind::DarkRiverFin { reduction } => {
                if self.is_pressed_class_skill(skill, true) { self.reduce_recast(s, reduction); }
            }
            _ => {}
        }
    }
}
