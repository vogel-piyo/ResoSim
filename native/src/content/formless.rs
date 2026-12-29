//! 双炎型（Twin Striker Formless）: 双炎ランクとイラプション（`job_passives/twin_striker_formless.py`）、
//! スキル（`skills/twin_striker_formless.py`）、鬼火・狂炎・フレアバースト・流星火（`skills/twin_striker_formless_effects.py`）、
//! アビリティ（`abilities/twin_striker_formless.py`）、装備のセット効果（`equipment/equipment_series.py` の双炎型の分）、
//! 第六感X3、ローテーションのオートアシスト（`scenarios/formless_auto_assist.py`）。

use super::*;
use crate::content::Beh as B;

/// 双炎ランクの最大（S）
pub const RANK_S: f64 = 6.0;
const RANK_DURATION: f64 = 10.0;
const RANK_RECAST_SPEED_PER_RANK: f64 = 0.02;
const ERUPTION_BASE_RATIO: f64 = 0.30;
// `skills/twin_striker_formless_effects.py` の定数
const ONI_BI_RATIO: f64 = 0.35;
const ONI_BI_MAX_STACKS: f64 = 10.0;
const ONI_BI_DURATION: f64 = 10.0;
const ONI_BI_INTERVAL: f64 = 2.0;
const KYOUEN_DURATION: f64 = 10.0;
const KYOUEN_TRIGGER_STACKS: f64 = 12.0;
const FLARE_BURST_COOLDOWN: f64 = 1.5;
const FLARE_BURST_FRAME_ENERGY: f64 = 10.0;
// オートアシスト（`scenarios/formless_auto_assist.py`）
const AUTO_POLL: f64 = 0.05;
const AUTO_JITTER: f64 = 0.05;
const K_CRIMSON: usize = 0;
const K_SPECIAL: usize = 2;
const K_SPIRAL: usize = 5;
const K_WRATH: usize = 7;
const K_BASIC: usize = 9;
/// 優先順位（`AUTO_SKILLS` の番号。`PRIORITY_BELOW_S` / `PRIORITY_S`）
const AUTO_BELOW_S: [usize; 8] = [0, 1, 2, 3, 4, 5, 6, 9];
const AUTO_S: [usize; 10] = [6, 7, 3, 4, 8, 0, 1, 2, 5, 9];
const AUTO_CHECK: usize = 0;
const AUTO_PRESS: usize = 1;
const AUTO_SETTLE: usize = 2;

/// オートアシストが選んだ手（`_choice`）。中の番号は中止できるかを確かめるスキル
#[derive(Clone, Copy)]
enum AutoPick { Crimson(usize), WrathStage(usize), Skill(usize) }

impl AutoPick {
    fn check(&self) -> usize { match *self { AutoPick::Crimson(s) | AutoPick::WrathStage(s) | AutoPick::Skill(s) => s } }
}

/// よく使う名前の番号
#[derive(Clone, Copy, Debug, Default)]
pub struct FormlessNames {
    pub twin_rush: u32,
    pub wrath_axe: u32,
    pub axe_spiral: u32,
    pub spiral_blow: u32,
    pub crimson_blow: u32,
    pub crimson_blow_2: u32,
    pub burning_gear: u32,
    pub blazing_swing: u32,
    pub energy_reflux: u32,
}

/// キャラクターごとに1度だけ決めておく双炎型の数
#[derive(Clone, Debug, Default)]
pub struct FormlessConsts {
    pub enabled: bool,
    /// `FormlessRank`（`grant_rank_s` を持つ常在効果）の Modifier の番号
    pub rank_mod: Option<usize>,
    /// イラプションの発動元（`eruption_sources`）
    pub eruption_sources: Vec<u32>,
    pub eruption_can_be_lucky: bool,
    pub oni_bi_can_be_lucky: bool,
    pub flare_per_oni_bi: f64,
    pub meteor_can_be_lucky: bool,
    pub meteor_genmou: f64,
    pub wrath_chance_mult: f64,
    pub axe_hit_share: f64,
    /// `on_formless_rank_gain` を持つもの（アビリティ、装備のセット効果の順）
    pub rank_gain_hooks: Vec<usize>,
    pub gear_finish_hooks: Vec<usize>,
    pub oni_applied_hooks: Vec<usize>,
    pub luck_bonus_hooks: Vec<usize>,
    /// 名前 → `base_skill_name` / `rank_skill_name`
    pub base_name: Vec<u32>,
    pub rank_name: Vec<u32>,
    pub n: FormlessNames,
    // クラス
    pub rank_buff: u32,
    pub blaze: u32,
    pub combo_stack: u32,
    pub starfire_stack: u32,
    pub ending_buff: u32,
    pub genmu2_stack: u32,
    pub genmu4_buff: u32,
    pub s4_two_buff: u32,
    // ひな形
    pub crimson_blow: u32,
    pub crimson_blow_2: u32,
    pub oni_bi: u32,
    pub flare_burst: u32,
    pub meteor: u32,
}

/// 1回の戦闘の中の双炎型の状態
pub struct FormlessSt {
    pub rank_last: Option<u32>,
    pub primed: bool,
    pub had_rank: bool,
    pub ever_gained: bool,
    pub rank_gains: f64,
    pub blow_armed: bool,
    /// 派生が消える時刻（2段目を押せる間に派生したら、その窓の終わり。`arm_crimson_blow`）
    pub blow_armed_until: f64,
    pub blow_deadline: f64,
    pub pact_armed: bool,
    pub pact_applied: FxMap<u32, f64>,
    pub combo_hits: f64,
    pub oni_stacks: f64,
    pub oni_expire: f64,
    pub oni_ticking: bool,
    pub kyouen_stacks: f64,
    pub kyouen_expire: f64,
    pub kyouen_cooldown: f64,
    pub gear_extended: f64,
    pub s4_pending: f64,
    pub s4_waiting: bool,
    /// オートアシストの有効なスキル（None ならオフ）と、判定のイベントが積まれているか
    pub auto: Option<AutoAssistSkills>,
    pub auto_running: bool,
}

impl Default for FormlessSt {
    fn default() -> Self {
        FormlessSt {
            rank_last: None, primed: false, had_rank: false, ever_gained: false, rank_gains: 0.0,
            blow_armed: false, blow_armed_until: f64::INFINITY, blow_deadline: f64::NEG_INFINITY, pact_armed: false, pact_applied: FxMap::default(),
            combo_hits: 0.0, oni_stacks: 0.0, oni_expire: f64::NEG_INFINITY, oni_ticking: false,
            kyouen_stacks: 0.0, kyouen_expire: f64::NEG_INFINITY, kyouen_cooldown: f64::NEG_INFINITY,
            gear_extended: 0.0, s4_pending: 0.0, s4_waiting: false, auto: None, auto_running: false,
        }
    }
}

impl<'a> Sim<'a> {
    fn fx(&self) -> &FormlessConsts { &self.ch.content.fx }

    pub fn base_of(&self, name: u32) -> u32 { self.fx().base_name.get(name as usize).copied().unwrap_or(name) }
    fn rank_name_of(&self, name: u32) -> u32 { self.fx().rank_name.get(name as usize).copied().unwrap_or(name) }
    fn in_rank_recast(&self, name: u32) -> bool {
        let b = self.base_of(name);
        let n = self.fx().n;
        b == n.twin_rush || b == n.wrath_axe || b == n.axe_spiral
    }
    fn gear_active(&self) -> bool { self.count_active(self.cc().c.gear_buff) > 0.0 }
    fn eruption_name(&self) -> u32 { self.cc().n.eruption }

    /// 今の双炎ランク（0〜6）
    pub fn formless_rank(&self) -> f64 {
        if !self.ch.content.fx.enabled { return 0.0; }
        let cls = self.fx().rank_buff;
        for &a in &self.actives {
            let m = &self.mods[self.active_pool[a].modifier];
            if self.is_a(m.cls, cls) {
                if let B::FormlessRankBuff { rank } = m.beh { return rank; }
            }
        }
        0.0
    }

    // ---------------------------------------------------------------- modify_raw
    pub fn fx_raw(&self, m: usize, ctx: &mut Ctx) {
        match &self.mods[m].beh {
            B::FormlessRank => ctx.ws.atk_up_per_mastery += 0.2,
            B::FormlessStrengthSoul => ctx.ws.strength_up += 0.025 * self.formless_rank(),
            B::FormlessKyoshokuFourPiece => ctx.ws.atk_fire_element_up += 0.10 * self.formless_rank(),
            _ => {}
        }
    }

    // ---------------------------------------------------------------- modify_final
    pub fn fx_final(&self, m: usize, ctx: &mut Ctx) {
        let name = self.skills[ctx.skill].d.name;
        let stype = self.skills[ctx.skill].d.stype;
        let eruption = name == self.eruption_name();
        match &self.mods[m].beh {
            B::FormlessRank => {
                if self.in_rank_recast(name) { ctx.fs.recast_speed += 3.2 * ctx.fs.mastery; }
                if eruption && !self.fx().eruption_can_be_lucky { ctx.fs.lucky_disabled = true; }
            }
            B::FlameAxePact => {
                if stype != SkillType::Mastery { return; }
                if self.st.formless.pact_applied.get(&name).copied().unwrap_or(0.0) == 0.0 { return; }
                ctx.fs.final_dmg_bonus += 0.20;
                ctx.fs.crit *= 0.5;
            }
            B::EruptionBreakLuck => {
                ctx.fs.dmg_luck += 0.05;
                ctx.fs.dmg_luck_per_luck += 0.8;
            }
            B::EruptionLuck => if eruption { ctx.fs.crit *= 0.5 },
            B::JakumetsuHellfire => if stype == SkillType::Mastery && self.gear_active() { ctx.fs.skill_dmg_bonus += 0.30 },
            B::SupremeBattlefield => ctx.fs.fire_element_bonus += 0.26 * ctx.fs.mastery,
            B::LuckyBlade => if stype == SkillType::Mastery || eruption { ctx.fs.defense_ignore += 0.35 },
            B::EruptionFlame => if eruption { ctx.fs.fire_element_bonus += 0.05 },
            B::EruptionCombo => if eruption { ctx.fs.skill_dmg_bonus += 0.02 * self.formless_rank() },
            B::EruptionLucky => if eruption { ctx.fs.luck += 0.08 },
            B::FormlessLuckySoul { per_rank } => ctx.fs.lucky_dmg_bonus += per_rank * self.formless_rank(),
            B::FormlessKyoshokuTwoPiece => {
                if !self.st.formless.ever_gained { return; }
                let s = &ctx.ws;
                let strength = s.strength * (1.0 + s.strength_up + s.main_stat_up);
                let bonus = py_floordiv(strength, 32.0) * (1.0 + s.atk_fire_element_up);
                ctx.fs.atk_fire_element += bonus;
            }
            _ => {}
        }
    }

    pub fn fx_active_raw(&self, m: usize, ctx: &mut Ctx) {
        let e = &self.mods[m];
        match &e.beh {
            B::FormlessStarfireStack => ctx.ws.atk_fire_element += 22.0 * e.stacks,
            B::S4FormlessTwoBuff => ctx.ws.atk_up += 0.12,
            _ => {}
        }
    }

    pub fn fx_active_final(&self, m: usize, ctx: &mut Ctx) {
        let e = &self.mods[m];
        let name = self.skills[ctx.skill].d.name;
        match &e.beh {
            B::FormlessRankBuff { rank } => {
                if self.in_rank_recast(name) { ctx.fs.recast_speed += RANK_RECAST_SPEED_PER_RANK * rank; }
            }
            B::BlazeBuff => ctx.fs.fire_element_bonus += 0.10,
            B::FormlessEndingBuff => ctx.fs.fire_element_bonus += 0.25,
            B::FormlessComboStack => {
                ctx.fs.dmg_luck += 0.27 * e.stacks;
                ctx.fs.lucky_crit += -0.20 * e.stacks;
            }
            B::FormlessGenmuTwoStack => {
                if name == self.fx().n.wrath_axe || self.name_starts_with(name, "wrath_axe_") {
                    ctx.fs.skill_dmg_bonus += 0.07 * e.stacks;
                }
            }
            B::FormlessGenmuFourBuff => if name == self.eruption_name() { ctx.fs.skill_dmg_bonus += 0.13 },
            _ => {}
        }
    }

    // ---------------------------------------------------------------- on_hit
    pub fn fx_hit(&mut self, m: usize, ctx: &Ctx, result: &AttackResult) {
        let name = self.skills[ctx.skill].d.name;
        let stype = self.skills[ctx.skill].d.stype;
        let n = self.fx().n;
        match self.mods[m].beh.clone() {
            B::FormlessRank => self.formless_eruption(ctx),
            B::FlameAssault => {
                let base = self.base_of(name);
                if base != n.wrath_axe && base != n.axe_spiral { return; }
                if !self.gear_active() { return; }
                let count = self.lucky_events(ctx, result, |_| "_formless_flame_assault_lucky".to_string());
                if count == 0 { return; }
                if let Some(s) = self.ch.equipped_skill(n.twin_rush) { self.recast_reduce(s, 1.0 * count as f64); }
            }
            B::DoubleInferno => {
                if name != n.axe_spiral { return; }
                self.apply_oni_bi(3);
                if self.formless_rank() >= RANK_S { self.add_kyouen(1.0); }
            }
            B::Inferno => {
                if stype != SkillType::Mastery { return; }
                if self.count_active(self.fx().blaze) != 0.0 { self.apply_oni_bi(1); }
            }
            B::FormlessCombo => {
                if stype != SkillType::Mastery { return; }
                self.st.formless.combo_hits += 1.0;
                if self.st.formless.combo_hits < 5.0 { return; }
                self.st.formless.combo_hits = 0.0;
                let cls = self.fx().combo_stack;
                self.add_stacks(cls, |_| true,
                                |k| ModEntry { beh: B::FormlessComboStack, cls, hooks: H_AFINAL, affects_recast_speed: false, stacks: k },
                                1.0, 3.0, 8.0);
            }
            B::FormlessStarfire => {
                if stype != SkillType::Mastery { return; }
                let cls = self.fx().starfire_stack;
                self.add_stacks(cls, |_| true,
                                |k| ModEntry { beh: B::FormlessStarfireStack, cls, hooks: H_ARAW, affects_recast_speed: false, stacks: k },
                                1.0, 10.0, 10.0);
            }
            B::SixthSenseX3 => {
                // ツインラッシュの1ヒットにつき1つ（S4双炎型の測定で X3 の流星火68回＝ツインラッシュ68ヒット）
                if name != n.twin_rush { return; }
                self.summon_meteor();
            }
            B::FormlessGenmuTwoPiece => {
                if name != n.axe_spiral { return; }
                let cls = self.fx().genmu2_stack;
                self.add_stacks(cls, |_| true,
                                |k| ModEntry { beh: B::FormlessGenmuTwoStack, cls, hooks: H_AFINAL, affects_recast_speed: false, stacks: k },
                                1.0, 3.0, 10.0);
            }
            B::FormlessGenmuFourPiece => {
                if name != n.axe_spiral { return; }
                let cls = self.fx().genmu4_buff;
                let e = self.buff(B::FormlessGenmuFourBuff, cls, H_AFINAL);
                self.refresh_buff(e, 15.0);
            }
            _ => {}
        }
    }

    /// `FormlessRank.on_hit`: 発動元のヒットからイラプション
    fn formless_eruption(&mut self, ctx: &Ctx) {
        let name = self.skills[ctx.skill].d.name;
        let base = self.base_of(name);
        if !self.fx().eruption_sources.contains(&base) { return; }
        let Some(attack) = ctx.attack else { return };
        let scale = ERUPTION_BASE_RATIO + ctx.fs.mastery;
        let mut ratio = attack.ratio * scale;
        if ratio <= 0.0 { return; }
        let mut fixed = attack.fixed;
        let n = self.fx().n;
        if base == n.axe_spiral {
            let share = self.fx().axe_hit_share;
            ratio *= share;
            fixed *= share;
        }
        let mut chances = self.eruption_chances();
        if !self.fx().luck_bonus_hooks.is_empty() {
            // `eruption_luck_bonus`（イラプション［幸運］）: 段ごとに幸運の一撃の確率×(0.2, 0.1, 0.05)
            let luck = pmin(pmax(self.final_stat(0).luck, 0.0), 1.0);
            let mut bonuses = [0.0f64; 3];
            for _ in 0..self.fx().luck_bonus_hooks.len() {
                for (i, rate) in [0.2, 0.1, 0.05].iter().enumerate() { bonuses[i] += luck * rate; }
            }
            for i in 0..3 { chances[i] = chances[i] + bonuses[i]; }
        }
        if base == n.wrath_axe {
            let multiplier = self.fx().wrath_chance_mult;
            if multiplier != 1.0 { for c in chances.iter_mut() { *c = *c * multiplier; } }
        }
        self.trigger_eruptions_with(ctx, ratio, fixed, chances, 6, "formless_eruption");
    }

    // ---------------------------------------------------------------- on_cast
    pub fn fx_cast(&mut self, m: usize, skill: usize) {
        let name = self.skills[skill].d.name;
        let stype = self.skills[skill].d.stype;
        let n = self.fx().n;
        match self.mods[m].beh.clone() {
            B::FormlessRank => {
                if stype != SkillType::Special && stype != SkillType::Mastery { return; }
                let rank_name = self.rank_name_of(name);
                if self.formless_rank() == 0.0 {
                    let st = &mut self.st.formless;
                    if st.had_rank { st.had_rank = false; st.primed = false; }
                    if !st.primed {
                        st.primed = true;
                        st.rank_last = Some(rank_name);
                        return;
                    }
                }
                if self.st.formless.rank_last == Some(rank_name) { return; }
                self.st.formless.rank_last = Some(rank_name);
                self.st.formless.had_rank = true;
                self.formless_rank_gain(None);
            }
            B::FlameAxePact => {
                if name == n.twin_rush { self.st.formless.pact_armed = true; return; }
                if stype != SkillType::Mastery || self.skills[skill].d.attacks.is_empty() { return; }
                if self.base_of(name) != name { return; }
                let armed = self.st.formless.pact_armed;
                self.st.formless.pact_applied.insert(name, if armed { 1.0 } else { 0.0 });
                self.st.formless.pact_armed = false;
            }
            B::SpiritFireReturn => {
                if name != n.twin_rush { return; }
                let r = self.cc().r_frame_energy;
                let energy = self.resources[r];
                let lost = energy.maximum - energy.current;
                if lost <= 0.0 { return; }
                let rate = if self.formless_rank() >= RANK_S { 0.30 } else { 0.05 };
                self.gain_frame_energy(lost * rate, skill);
            }
            B::CrimsonBlowDerive => {
                if name == n.crimson_blow || name == n.crimson_blow_2 {
                    let cls = self.fx().blaze;
                    let e = self.buff(B::BlazeBuff, cls, H_AFINAL);
                    self.refresh_buff(e, 8.0);
                }
            }
            B::BurnAcceleration => if name == n.burning_gear { self.st.formless.gear_extended = 0.0 },
            B::FormlessEndingFlame => {
                if stype != SkillType::Ultimate { return; }
                let cls = self.fx().ending_buff;
                let e = self.buff(B::FormlessEndingBuff, cls, H_AFINAL);
                self.refresh_buff(e, 15.0);
            }
            B::HellfireMeteor { per_stage } => {
                if self.base_of(name) != n.wrath_axe { return; }
                if self.formless_rank() < RANK_S { return; }
                let stage = match self.skills[skill].beh { SBeh::WrathAxe { stage, .. } => stage, _ => 0 };
                let count = per_stage.get(stage).copied().unwrap_or(0.0) as usize;
                for _ in 0..count { self.summon_meteor(); }
            }
            B::S4FormlessTwoPiece => {
                if stype != SkillType::Ultimate { return; }
                if self.fx().rank_mod.is_some() { self.grant_rank_s(); }
                let cls = self.fx().s4_two_buff;
                let e = self.buff(B::S4FormlessTwoBuff, cls, H_ARAW);
                self.refresh_buff(e, 15.0);
            }
            B::S4FormlessFourPiece => {
                if name == n.burning_gear && !self.st.formless.s4_waiting { self.st.formless.s4_pending = 0.0; }
            }
            _ => {}
        }
    }

    // ---------------------------------------------------------------- 双炎ランク
    fn formless_rank_gain(&mut self, rank: Option<f64>) {
        let rank = rank.unwrap_or_else(|| pmin(self.formless_rank() + 1.0, RANK_S));
        let cls = self.fx().rank_buff;
        let e = self.buff(B::FormlessRankBuff { rank }, cls, H_AFINAL);
        self.refresh_buff(e, RANK_DURATION);
        self.st.formless.ever_gained = true;
        let hooks = self.fx().rank_gain_hooks.clone();
        for h in hooks { self.fx_rank_gain(h, rank); }
    }

    /// `FormlessRank.grant_rank_s`（獲得1回と数える）
    pub fn grant_rank_s(&mut self) {
        self.st.formless.primed = true;
        self.st.formless.had_rank = true;
        self.formless_rank_gain(Some(RANK_S));
    }

    /// `set_start_rank`: 双炎ランクを持った状態で戦闘を始める（獲得ではないので「獲得した際」の効果は呼ばない）
    pub fn set_start_rank(&mut self, rank: f64) {
        if rank <= 0.0 || self.fx().rank_mod.is_none() { return; }
        let rank = pmin(rank, RANK_S);
        self.st.formless.primed = true;
        self.st.formless.had_rank = true;
        let cls = self.fx().rank_buff;
        let e = self.buff(B::FormlessRankBuff { rank }, cls, H_AFINAL);
        self.refresh_buff(e, RANK_DURATION);
        self.st.formless.ever_gained = true;
    }

    fn first_gear_buff(&self) -> Option<usize> {
        let cls = self.cc().c.gear_buff;
        self.actives.iter().copied().find(|&a| self.is_a(self.mods[self.active_pool[a].modifier].cls, cls))
    }

    fn fx_rank_gain(&mut self, m: usize, _rank: f64) {
        let n = self.fx().n;
        match self.mods[m].beh.clone() {
            B::FlameWheelReturn => {
                let mut longest: Option<usize> = None;
                let mut longest_remaining = 0.0;
                for name in [n.twin_rush, n.wrath_axe, n.axe_spiral] {
                    let Some(skill) = self.ch.equipped_skill(name) else { continue };
                    if self.recast_held(skill) { continue; }
                    let remaining = self.displayed_remaining(skill);
                    if remaining > longest_remaining { longest = Some(skill); longest_remaining = remaining; }
                }
                if let Some(s) = longest { self.recast_reduce(s, 1.5); }
            }
            B::CrimsonBlowDerive => {
                self.st.formless.rank_gains += 1.0;
                if self.st.formless.rank_gains >= 6.0 {
                    self.st.formless.rank_gains = 0.0;
                    self.arm_crimson_blow();
                }
            }
            B::BurnAcceleration => {
                let now = self.time;
                if let Some(a) = self.first_gear_buff() {
                    if self.st.formless.gear_extended < 5.0 + 1e-9 {
                        self.st.formless.gear_extended += 0.5;
                        let x = self.active_pool[a];
                        self.refresh_existing(x.modifier, x.expire_time - now + 0.5);
                    }
                }
                if let Some(s) = self.ch.equipped_skill(n.burning_gear) { self.recast_reduce(s, 0.5); }
            }
            B::S4FormlessFourPiece => {
                let Some(a) = self.first_gear_buff() else { return };
                let st = &mut self.st.formless;
                st.s4_pending = pmin(10.0, st.s4_pending + 1.5);
                if st.s4_waiting { return; }
                st.s4_waiting = true;
                let expire = self.active_pool[a].expire_time;
                let delay = pmax(expire - self.time, 0.0) + 1e-6;
                self.schedule_periodic(0.1, Periodic::S4FormlessFourApply, Some(delay));
            }
            _ => {}
        }
    }

    pub fn s4_formless_four_apply(&mut self) -> bool {
        if self.first_gear_buff().is_some() { return true; }
        let n = self.fx().n;
        if let Some(gear) = self.ch.equipped_skill(n.burning_gear) {
            if self.st.formless.s4_pending > 0.0 { let p = self.st.formless.s4_pending; self.recast_reduce(gear, p); }
        }
        self.st.formless.s4_pending = 0.0;
        self.st.formless.s4_waiting = false;
        false
    }

    /// バーニングギアの発動の終わり（`on_burning_gear_finish`）
    pub fn fx_gear_finish(&mut self) {
        let hooks = self.fx().gear_finish_hooks.clone();
        for h in hooks {
            if let B::CrimsonBlowDerive = self.mods[h].beh { self.arm_crimson_blow(); }
        }
    }

    // ---------------------------------------------------------------- 鬼火・狂炎・フレアバースト・流星火
    fn oni_bi(&mut self, stacks: f64) {
        let cls = self.fx().oni_bi;
        let s = self.spawn(cls);
        let mut d = (*self.skills[s].d).clone();
        d.attacks = vec![Attack { ratio: ONI_BI_RATIO * stacks, fixed: 0.0, delay: 0.0, at: None, max_targets: None, tag: 0 }];
        d.can_be_lucky = self.fx().oni_bi_can_be_lucky;
        self.skills[s].d = Rc::new(d);
        self.trigger_skill(s, 0.0);
    }

    pub fn apply_oni_bi(&mut self, stacks: usize) {
        if self.time >= self.st.formless.oni_expire { self.st.formless.oni_stacks = 0.0; }
        self.st.formless.oni_stacks = pmin(ONI_BI_MAX_STACKS, self.st.formless.oni_stacks + stacks as f64);
        if self.st.formless.oni_stacks >= ONI_BI_MAX_STACKS { self.oni_bi(1.0); }
        self.st.formless.oni_expire = self.time + ONI_BI_DURATION;
        if !self.st.formless.oni_ticking {
            self.st.formless.oni_ticking = true;
            self.oni_bi_tick();
        }
        let hooks = self.fx().oni_applied_hooks.clone();
        for h in hooks {
            if let B::FlareBurstInferno = self.mods[h].beh {
                if self.roll_chance(0.30, "formless_flare_burst_inferno") != 0 { self.add_kyouen(1.0); }
            }
        }
    }

    fn schedule_oni_bi_tick(&mut self) {
        let interval = ONI_BI_INTERVAL / (1.0 + self.final_stat(0).fast);
        self.schedule_periodic(interval, Periodic::OniBiTick, None);
    }

    pub fn oni_bi_tick(&mut self) -> bool {
        let st = &self.st.formless;
        if self.time >= st.oni_expire - 1e-9 || st.oni_stacks <= 0.0 {
            self.st.formless.oni_ticking = false;
            self.st.formless.oni_stacks = 0.0;
            return false;
        }
        let stacks = st.oni_stacks;
        self.oni_bi(stacks);
        self.schedule_oni_bi_tick();
        false
    }

    pub fn add_kyouen(&mut self, stacks: f64) {
        let now = self.time;
        let st = &mut self.st.formless;
        if now >= st.kyouen_expire { st.kyouen_stacks = 0.0; }
        st.kyouen_stacks += stacks;
        st.kyouen_expire = now + KYOUEN_DURATION;
        if st.kyouen_stacks >= KYOUEN_TRIGGER_STACKS && now >= st.kyouen_cooldown - 1e-9 {
            st.kyouen_stacks -= KYOUEN_TRIGGER_STACKS;
            st.kyouen_cooldown = now + FLARE_BURST_COOLDOWN;
            self.trigger_flare_burst();
        }
    }

    fn trigger_flare_burst(&mut self) {
        let per = self.fx().flare_per_oni_bi;
        let st = &self.st.formless;
        let oni = if self.time < st.oni_expire { st.oni_stacks } else { 0.0 };
        let cls = self.fx().flare_burst;
        let s = self.spawn(cls);
        self.skills[s].beh = SBeh::FlareBurst { damage_up: per * oni };
        self.trigger_skill(s, 0.0);
    }

    pub fn summon_meteor(&mut self) {
        let cls = self.fx().meteor;
        let s = self.spawn(cls);
        let mut d = (*self.skills[s].d).clone();
        d.can_be_lucky = self.fx().meteor_can_be_lucky;
        self.skills[s].d = Rc::new(d);
        self.skills[s].beh = SBeh::HellfireMeteorStrike { genmou: self.fx().meteor_genmou };
        self.trigger_skill(s, 0.0);
    }

    // ---------------------------------------------------------------- スキル
    /// `FlareBurst.adjust_target_bonuses`: 鬼火が付いているのは主対象だけなので、ほかの敵からは上乗せを引く
    pub fn flare_burst_adjust(&self, s: usize, bonuses: &mut [f64], indices: &[usize]) {
        let SBeh::FlareBurst { damage_up } = self.skills[s].beh else { return };
        let Some(target) = &self.target else { return };
        let lead = target.alive_indices()[0];
        for (position, &index) in indices.iter().enumerate() {
            if index != lead { bonuses[position] -= damage_up; }
        }
    }

    pub fn fx_skill_final(&self, s: usize, ctx: &mut Ctx) {
        if ctx.skill != s { return; }
        match self.skills[s].beh {
            SBeh::FlareBurst { damage_up } => ctx.fs.skill_dmg_bonus += damage_up,
            SBeh::HellfireMeteorStrike { genmou } => ctx.fs.dmg_genmou += genmou,
            _ => {}
        }
    }

    pub fn fx_skill_on_finish(&mut self, s: usize) {
        match self.skills[s].beh {
            SBeh::SpiralBlow => { let fe = self.skills[s].k.frame_energy; self.gain_frame_energy(fe, s); }
            SBeh::CrimsonBlow => {
                if self.skills[s].k.follow_up_window != 0.0 {
                    self.st.formless.blow_deadline = self.time + self.skills[s].k.follow_up_window;
                }
                let fe = self.skills[s].k.frame_energy;
                self.gain_frame_energy(fe, s);
            }
            SBeh::EnergyReflux => {
                self.regenerate_stamina();
                let r = self.cc().r_stamina;
                let amount = self.resources[r].maximum * self.skills[s].props.fd("STAMINA_RATE", 0.5);
                self.gain_resource(r, amount);
            }
            SBeh::FlareBurst { .. } => { self.gain_frame_energy(FLARE_BURST_FRAME_ENERGY, s); }
            _ => {}
        }
    }

    pub fn crimson_blow_follow_up_ready(&self) -> bool { self.time <= self.st.formless.blow_deadline }

    /// `crimson_blow_ready`: 派生している（2段目を押せる間に派生したものは、その窓が過ぎると消える）
    pub fn crimson_blow_ready(&self) -> bool {
        self.st.formless.blow_armed && self.time <= self.st.formless.blow_armed_until
    }

    /// `arm_crimson_blow`
    pub fn arm_crimson_blow(&mut self) {
        self.st.formless.blow_armed = true;
        self.st.formless.blow_armed_until =
            if self.time <= self.st.formless.blow_deadline { self.st.formless.blow_deadline } else { f64::INFINITY };
    }

    /// `use_crimson_blow`: 2段目を押せる間は2段目、派生していれば1段目
    pub fn use_crimson_blow(&mut self) -> bool {
        let cls = if self.crimson_blow_follow_up_ready() {
            self.st.formless.blow_deadline = f64::NEG_INFINITY;
            self.st.formless.blow_armed = false;
            self.fx().crimson_blow_2
        } else if self.crimson_blow_ready() {
            self.st.formless.blow_armed = false;
            self.fx().crimson_blow
        } else {
            return false;
        };
        let skill = self.spawn(cls);
        if self.activity.is_some() { self.cancel_activity(); }
        let timing = self.for_skill(skill);
        self.busy_until = pmax(self.busy_until, self.time + timing.activation_time);
        self.last_pressed = Some(skill);
        self.trigger_skill(skill, 0.0);
        true
    }

    /// `axe_tap`: アクススパイラルを押し、1ヒット目より前につなぎ（`TAP_CANCELLERS`）で中止する
    pub fn axe_tap(&mut self) {
        let n = self.fx().n;
        let Some(spiral) = self.ch.equipped_skill(n.axe_spiral) else { return };
        self.regenerate_stamina();
        if !self.fill_usable(spiral) { return; }
        for name in [n.spiral_blow, n.twin_rush] {
            let Some(s) = self.ch.equipped_skill(name) else { continue };
            if self.skill_derived_ready(s) || self.fill_usable(s) {
                self.fill_use(spiral);
                self.fill_use(s);
                return;
            }
        }
    }

    // ---------------------------------------------------------------- 今出せるか・押す（`axe_tap`・オートアシスト）
    fn fill_usable(&mut self, s: usize) -> bool {
        self.recast_ready(s) && self.skill_can_use(s)
            && self.skill_costs(s).iter().all(|&(r, amount)| self.resources[r].current >= amount)
    }

    fn fill_use(&mut self, s: usize) {
        let mut e = Event::new(self.time, EvType::SkillUse);
        e.skill = s;
        self.schedule(e);
    }

    // ---------------------------------------------------------------- オートアシスト（`scenarios/formless_auto_assist.py`）
    /// `AutoAssistToggle.schedule`
    pub fn auto_assist_toggle(&mut self, skills: &Option<AutoAssistSkills>) {
        match skills {
            None => self.st.formless.auto = None,
            Some(list) => {
                self.st.formless.auto = Some(*list);
                if !self.st.formless.auto_running {
                    self.st.formless.auto_running = true;
                    self.schedule(Event::new(self.time, EvType::AutoAssist));
                }
            }
        }
    }

    /// `_choice`
    fn auto_choice(&mut self, key: usize, skill: Option<usize>) -> Option<AutoPick> {
        if key == K_CRIMSON {
            let special = skill?;
            if self.crimson_blow_follow_up_ready() || self.crimson_blow_ready() { return Some(AutoPick::Crimson(special)); }
            return None;
        }
        if key == K_WRATH {
            let stage = self.st.wrath_next.is_some() && self.time <= self.st.wrath_deadline.unwrap_or(f64::NEG_INFINITY) + EPS;
            if let (true, Some(wrath)) = (stage, skill) { return Some(AutoPick::WrathStage(wrath)); }
        }
        if key == K_SPECIAL && self.crimson_blow_ready() { return None; }
        let s = skill?;
        if self.fill_usable(s) { Some(AutoPick::Skill(s)) } else { None }
    }

    /// `_axe_spiral_waits`: リキャストは明けているのにスタミナが足りない（この間は通常攻撃を押さない）
    fn auto_axe_spiral_waits(&mut self, skills: &AutoAssistSkills) -> bool {
        match skills[K_SPIRAL] {
            Some(s) => self.recast_ready(s) && !self.skill_can_use(s),
            None => false,
        }
    }

    /// `_candidate`
    fn auto_candidate(&mut self, skills: &AutoAssistSkills, stopping: Option<usize>) -> Option<AutoPick> {
        let rank_s = self.formless_rank() >= RANK_S;
        let order: &[usize] = if rank_s { &AUTO_S } else { &AUTO_BELOW_S };
        let order = match stopping { Some(K_BASIC) => &order[..order.iter().position(|&k| k == K_BASIC).unwrap()], _ => order };
        for &key in order {
            let Some(s) = skills[key] else {
                // 有効でも装備していないものは飛ばす（クリムゾンブロウは有効なら必ずスパイラルブロウがある）
                continue;
            };
            if key == K_SPIRAL && stopping != Some(K_SPIRAL) && self.auto_axe_spiral_waits(skills) { return None; }
            if let Some(pick) = self.auto_choice(key, Some(s)) {
                if stopping == Some(K_SPIRAL) {
                    let a = self.activity.unwrap();
                    if !self.skill_cancelable_by(self.activities[a].skill, a, pick.check()) { continue; }
                }
                return Some(pick);
            }
        }
        None
    }

    /// `_interruptible`
    fn auto_interruptible(&self) -> Option<usize> {
        let a = self.activity?;
        let act = self.activities[a];
        if self.skills[act.skill].d.name == self.fx().n.axe_spiral { return Some(K_SPIRAL); }
        if act.kind == ActivityKind::Cast && self.skills[act.skill].d.stype == SkillType::Basic { return Some(K_BASIC); }
        None
    }

    /// `_decide`
    fn auto_decide(&mut self, skills: &AutoAssistSkills) -> Option<AutoPick> {
        self.regenerate_stamina();
        let activity = self.activity;
        if let Some(stop) = self.auto_interruptible() {
            let pick = self.auto_candidate(skills, Some(stop))?;
            let a = activity.unwrap();
            let act = self.activities[a];
            if act.kind == ActivityKind::Cast && !self.skill_cancelable_by(act.skill, a, pick.check()) { return None; }
            return Some(pick);
        }
        if self.busy_until > self.time + EPS || activity.is_some() { return None; }
        self.auto_candidate(skills, None)
    }

    /// `_next_check`（`_next_opportunity` ＋ `_jitter`）
    fn auto_next_check(&mut self) -> f64 {
        let time = self.auto_next_opportunity();
        let jitter = if self.accumulate { AUTO_JITTER / 2.0 } else { self.random("auto_assist") * AUTO_JITTER };
        time + jitter
    }

    /// `_next_opportunity`
    fn auto_next_opportunity(&self) -> f64 {
        let now = self.time;
        if self.busy_until > now + EPS {
            if self.auto_interruptible().is_some() { return pmin(now + AUTO_POLL, self.busy_until); }
            return self.busy_until;
        }
        if let Some(t) = self.st.axe_recovery_until { if t > now + EPS { return pmin(now + AUTO_POLL, t); } }
        now + AUTO_POLL
    }

    fn auto_schedule(&mut self, time: f64, stage: usize) {
        let mut e = Event::new(time, EvType::AutoAssist);
        e.index = stage;
        self.schedule(e);
    }

    /// `AutoAssistEvent.execute`
    pub fn auto_assist_event(&mut self, e: &Event) {
        let Some(skills) = self.st.formless.auto else {
            self.st.formless.auto_running = false;
            return;
        };
        let now = self.time;
        if e.index == AUTO_SETTLE {
            let t = self.auto_next_check();
            self.auto_schedule(t, AUTO_CHECK);
            return;
        }
        match self.auto_decide(&skills) {
            None => { let t = self.auto_next_check(); self.auto_schedule(t, AUTO_CHECK); }
            Some(_) if e.index == AUTO_CHECK => self.auto_schedule(now, AUTO_PRESS),
            Some(pick) => {
                match pick {
                    AutoPick::Crimson(_) => { self.use_crimson_blow(); }
                    AutoPick::WrathStage(_) => self.press_wrath_axe_follow_up(),
                    AutoPick::Skill(s) => self.fill_use(s),
                }
                self.auto_schedule(now, AUTO_SETTLE);
            }
        }
    }
}
