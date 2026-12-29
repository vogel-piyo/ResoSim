//! コンテンツ（`game_data/`）の振る舞い。Modifier は `Beh`、スキルは `SBeh` で表し、
//! フックはここの `match` から各ファイルの関数へ渡す。
//!
//! 数は書き出した属性（props）から読む（グレード・凸・ランクは数値だけのサブクラスなので、同じ振る舞いで数だけが違う）。
//! Python のコードに直接書いてある数はここにも直接書く。

pub mod allies;
pub mod crimson;
pub mod formless;
pub mod imagine;
pub mod load;
pub mod misc;
pub mod patterns;

use crate::fields::FinalStat;
pub use crate::data::PropsExt;
use crate::sim::*;
use crate::data::FxMap;
use std::rc::Rc;

pub use imagine::{BuffCounts, ImagineData, ImagineState, StatTarget};

/// Modifier の振る舞い
#[derive(Clone, Debug)]
pub enum Beh {
    /// 装備しているスキル（Modifier としてのフックはスキルの振る舞いへ）
    Skill(usize),
    /// 戦闘中に呼ばれるフックを持たない（定数の効果はひな形に足してある）
    Inert,
    // ---- 味方の行動（周期で動く味方のバフ）とそのバフ
    Ally(Rc<allies::AllyKind>),
    AllyMainBuff { amount: f64 },
    AllyMasteryBuff { amount: f64 },
    // ---- ジョブの常在効果
    CrimsonGaugeConversion,
    TwinStrikerPassive,
    SpecialHitStack { target: Option<usize> },
    // ---- アビリティ
    BurningCharge { chance: f64 },
    FlameArmorBreak { v: f64 },
    MultiFlameSlash { per: f64, max: f64 },
    FlameBreakingSlash { v: f64 },
    RagingFlameEdge2 { per: f64 },
    SoulFlame { thresholds: Vec<f64>, up: f64 },
    FlameSecretArt { hits: f64, ext: f64, max_ext: f64, fraction: f64, base: f64, max_red: f64 },
    RagingFlameEdge1Stack { crit: f64 },
    RagingFlameEdge1 { loss: f64, duration: f64, cap: f64 },
    EndingFlameBuff { v: f64 },
    EndingFlame { duration: f64 },
    FlameContract { up: f64, cost: f64 },
    FallingFlameDanceFirst { uses: f64 },
    CrimsonImpactCombo { per: f64 },
    FlameAreaHaste { per: f64 },
    FlameFocus { threshold: f64, per: f64 },
    CrossRushBuff { up: f64 },
    CrossRush { duration: f64, bonus: i32 },
    BurnAttack { v: f64 },
    CrimsonResolve { v: f64 },
    InfernoMastery { souls: f64, up: f64 },
    FlameChain { per: f64, cap: f64 },
    EruptionFlameDance { base: f64 },
    FallenFlameFate { max: f64, per: f64 },
    FlameCrit { threshold: f64, up: f64 },
    FlameFlash { threshold: f64 },
    FallingFlameDanceSecond { v: f64, area: f64 },
    FlameAcceleration { v: f64 },
    FlameDanceUltimate { base: f64, divisor: f64, stacks: f64 },
    StarfireStack { atk: f64 },
    Starfire { duration: f64, cap: f64 },
    FlameAreaSpiritFire { fe: f64, dmg: f64 },
    SpiritFireHarvest { fe: f64 },
    // ---- スキルのバフ
    IgnitionBuff { crit: f64, crit_raw: f64, rush_hits: f64, extended: f64 },
    IgnitionLead,
    GearBuff { recast_speed: f64, fast_raw: f64, fast: f64 },
    VortexBuff,
    Lifesteal { rate: f64 },
    FlameAreaZone,
    // ---- イマジン
    ImagineBuff { imagine: usize, strength: f64, party_share: bool, counts: BuffCounts },
    GoblinBuff { imagine: usize, strength: f64 },
    LoloraBase { imagine: usize, strength: f64 },
    // ---- モジュール
    DamageTypeBoost { physical: bool, v: f64 },
    SpecialDamageBoost { v: f64 },
    EliteStrike { v: f64 },
    KiwamiDamageAmp { amount: f64, chance: f64, duration: f64, cap: f64 },
    DamageAmpStack { amount: f64, target: Option<usize> },
    KiwamiHpWave { amount: f64, duration: f64 },
    HpWaveStack { amount: f64, target: u8 },
    // ---- 因子
    SixthSenseX1 { crit_damage: f64 },
    SixthSenseX4 { stage_bonus: f64, final_dmg: f64 },
    SixthSenseX6 { up: f64 },
    SixthSenseX7 { per: f64, max: f64 },
    SixthSenseX8 { spins: f64, reduction: f64 },
    SingularityX1 { v: f64 },
    SingularityX2 { axe_hit_share: f64 },
    SingularityX3 { crit_damage: f64 },
    SingularityX4 { v: f64 },
    // ---- 心相晶
    LinkBonds,
    RefinementFlourish { rate: f64 },
    DreamArrowRainCore { icd: f64, max: f64, reset: f64, special: f64 },
    LingeringBuff,
    GaleBuff,
    SpecialistBuff { count: f64 },
    // ---- 映痕
    ImprintSkill { prefix: Option<Rc<str>>, value: f64 },
    // ---- 心相晶（ほかの投影）
    BattleWillCore,
    IllusionCollapseCore,
    ImagineManifestCore,
    Inspiration,
    MeritMarksCore,
    StackingBurstCore,
    ElementSymphonyCore,
    Weaken { v: f64 },
    ErosionBuff,
    BurstBuff { marks: f64 },
    // ---- 装備のセット効果・武器改造・味方
    GenmuTwoPiece { max: f64, below: f64 },
    SkillFinal { names: Vec<u32>, field: usize, amount: f64 },
    FinalRateBonus { field: usize, amount: f64 },
    AmpBonus { physical: bool, amount: f64, cond: AmpCond },
    LuckyAmpBonus { physical: bool, amount: f64 },
    VerdantOracle { rate: f64 },
    UnityPower { up: f64 },
    // ---- 双炎型（`formless.rs`）
    FormlessRank,
    FormlessRankBuff { rank: f64 },
    FlameAxePact,
    FlameWheelReturn,
    SpiritFireReturn,
    CrimsonBlowDerive,
    BlazeBuff,
    EruptionBreakLuck,
    EruptionLuck,
    FormlessStrengthSoul,
    FormlessLuckySoul { per_rank: f64 },
    FlameAssault,
    DoubleInferno,
    FlareBurstInferno,
    Inferno,
    JakumetsuHellfire,
    SupremeBattlefield,
    BurnAcceleration,
    LuckyBlade,
    FormlessEndingFlame,
    FormlessEndingBuff,
    HellfireMeteor { per_stage: Vec<f64> },
    EruptionFlame,
    FormlessCombo,
    FormlessComboStack,
    EruptionCombo,
    EruptionLucky,
    FormlessStarfire,
    FormlessStarfireStack,
    SixthSenseX3,
    FormlessKyoshokuTwoPiece,
    FormlessKyoshokuFourPiece,
    FormlessGenmuTwoPiece,
    FormlessGenmuTwoStack,
    FormlessGenmuFourPiece,
    FormlessGenmuFourBuff,
    S4FormlessTwoPiece,
    S4FormlessTwoBuff,
    S4FormlessFourPiece,
}

/// 武器改造の増強の条件
#[derive(Clone, Debug)]
pub enum AmpCond { Always, SkillType(SkillType), Channel, BuffActive(u32) }

/// スキルの振る舞い
#[derive(Clone, Debug)]
pub enum SBeh {
    Plain,
    BlazingSwing,
    BlazeAxe,
    VortexImpact,
    BurningRush,
    LavaImpact,
    BurningCross,
    Ignition,
    CrimsonImpact,
    FinalStrike { crits: f64 },
    Eruption,
    FlameSpin { genmou: f64 },
    FlameArea,
    TwinRush,
    WrathAxe { stage: usize, follow: bool },
    AxeSpiral,
    BurningGear,
    Imagine(Rc<ImagineData>),
    ImagineProc { source: u32 },
    DreamArrow,
    WillShock,
    TenfoldRoar,
    IllusionImpact,
    MoonCurse { source: u32 },
    // ---- 双炎型
    SpiralBlow,
    CrimsonBlow,
    EnergyReflux,
    OniBi,
    FlareBurst { damage_up: f64 },
    HellfireMeteorStrike { genmou: f64 },
}

/// 周期の効果（`schedule_periodic` に渡す関数）
#[derive(Clone, Debug)]
pub enum Periodic {
    BoilingDrain,
    IgnitionApply { skill: usize },
    ImagineApply { skill: usize },
    PainResolve,
    DenvelDrain { skill: usize, token: u64, attached_at: f64 },
    ImaginePulse { skill: usize },
    StreamBurst { skill: usize, token: u64, until: f64 },
    BanditBurn { skill: usize },
    AllyEvery { m: usize, act: u8, slot: usize },
    AllyLater { m: usize, act: u8 },
    PartyShareLater { skill: usize, strength: f64, until: f64 },
    OniBiTick,
    S4FormlessFourApply,
}

/// 1回の戦闘の中の状態（Python では `BattleState` の動的属性）
#[derive(Default)]
pub struct St {
    pub boiling: bool,
    /// 直前のイグニッションを熱き戦意の間に使ったか
    pub ignition_in_boiling: bool,
    pub free_burning_cross: bool,
    pub burning_charge: f64,
    pub secret_art: f64,
    pub rage1: f64,
    pub frame_energy_souls: f64,
    pub lava_uses: f64,
    pub flame_chain: f64,
    pub flame_chain_applied: FxMap<u32, f64>,
    pub fallen_fate: FxMap<u32, f64>,
    pub souls_at_cast: FxMap<u32, f64>,
    pub flame_flash: f64,
    pub flash_ready: bool,
    pub flash_crits: f64,
    pub bloodline: f64,
    pub rush_locked_until: Option<f64>,
    pub combo_index: Option<i32>,
    /// 今のブレイズスイングの段の最初のヒットの時刻（`_ComboState.first_hit_time`。None は無限大）
    pub swing_first_hit: Option<f64>,
    pub current_flame_area: Option<usize>,
    pub flame_spin_until: f64,
    /// 存在しているフレイムスピンの発動の時刻（Python の `_flame_spins`）
    pub flame_spins: Vec<f64>,
    pub wrath_pending: Option<usize>,
    pub wrath_next: Option<usize>,
    pub wrath_deadline: Option<f64>,
    pub wrath_stage_from: Option<usize>,
    pub stamina_regen_from: f64,
    /// アクススパイラルの使用から終わりまでスタミナは回復しない
    pub stamina_regen_blocked: bool,
    /// アクススパイラルの後隙（この時刻まで通常攻撃を押せない）
    pub axe_recovery_until: Option<f64>,
    pub rain: Option<RainState>,
    pub imagine: FxMap<usize, ImagineState>,
    pub scout_hits: FxMap<usize, Vec<f64>>,
    /// 味方の行動の回数（`allies.every` の count）
    pub ally_counts: Vec<u32>,
    /// 用途の決まった乱数の流れの番号（`Sim::random_slot`）
    pub stream_slots: [Option<usize>; 8],
    pub token_counter: u64,
    pub sixth_x8: f64,
    pub lockouts: FxMap<u32, f64>,
    /// `battle_helpers.progress` の累計（期待値の1本道の出来事。名前 → 累計）
    pub progress: FxMap<String, f64>,
    pub will_stacks: f64,
    pub will_cd: Option<f64>,
    pub roar_cd: Option<f64>,
    pub illusion_cd: Option<f64>,
    pub chain_chance: Option<f64>,
    /// 弱体化の消える時刻
    pub weaken: f64,
    /// 連鎖のスタック（数, 消える時刻）
    pub chain_stacks: (f64, f64),
    pub marks: f64,
    pub burst: patterns::BurstState,
    pub symphony: Option<patterns::SymphonyState>,
    /// HPが常に変化する状況での極・HP変動の行き先（`power_cores._HpWaveState`）
    pub hp_wave_target: Option<u8>,
    pub hp_wave_until: f64,
    pub hp_wave_measuring: bool,
    pub formless: formless::FormlessSt,
}

#[derive(Clone, Copy)]
pub struct RainState { pub count: f64, pub ready_time: f64, pub last_summon: Option<f64> }


/// キャラクターごとに1度だけ決めておくもの（クラスの番号・装備しているスキル・取っているアビリティなど）
#[derive(Default)]
pub struct CharContent {
    /// スキル → イマジンの状態の持ち主（同じ名前の最初のスキル）
    pub imagine_state_key: Vec<usize>,
    pub r_hp: usize,
    pub r_frame_energy: usize,
    pub r_frame_soul: usize,
    pub r_crimson_gauge: usize,
    pub r_stamina: usize,
    pub n: KnownNames,
    pub c: KnownClasses,
    /// 戦闘中に作るスキルのひな形（クラスの番号 → `Skill`）
    pub templates: FxMap<u32, Skill>,
    pub has_crimson_resolve: bool,
    pub has_inferno_mastery: bool,
    pub has_impact_combo: bool,
    pub node_lucky: bool,
    pub node_mastery: bool,
    pub node_raid: bool,
    pub node_volley: bool,
    pub node_lingering: bool,
    pub node_gale: bool,
    pub node_specialist: bool,
    pub node_chasing: bool,
    pub node_sharp: bool,
    pub raid_special: f64,
    pub volley_icd: f64,
    pub volley_mult: f64,
    pub lingering: (f64, f64),
    pub gale: (f64, f64),
    pub specialist: (f64, f64, f64),
    pub chasing_extra: f64,
    pub dream_arrow_ratio: f64,
    pub bloodline_gain: f64,
    /// 最後の一撃の（会心1回あたり・上限・上限の有無・倍率）
    pub final_strike: (f64, f64, f64, f64),
    pub dream_arrow_first: f64,
    pub dream_arrow_interval: f64,
    pub axe_spiral_stamina_rate: f64,
    pub stamina_regen: f64,
    /// `eruption_stage_bonus` を持つ因子（第六感X4）の番号
    pub eruption_bonus_factors: Vec<usize>,
    /// 心相晶の固有効果（`psychoscope_ready_time` を持つもの）
    pub psychoscope: Option<usize>,
    pub ignition_frame_energy_up: f64,
    pub vortex_recast_speed: f64,
    pub ts: misc::TsConsts,
    pub special: misc::SpecialConsts,
    pub hp_always_changing: bool,
    pub sc: crimson::SkillConsts,
    pub pat: patterns::Pat,
    pub pat_raised_extra: f64,
    pub goblin_buffs: FxMap<u32, GoblinBuffInfo>,
    /// レイド装備（S4）の4部位: 熱き戦意の間のイグニッションを延ばし、終わりにリキャストを縮める秒数（0なら無し）
    pub s4_four_piece: f64,
    pub starfire_atk: f64,
    pub ending_flame_v: f64,
    pub cross_rush_up: f64,
    pub rage1_crit: f64,
    /// 双炎型の数（双炎型でなければ `enabled` が偽）
    pub fx: formless::FormlessConsts,
}

/// ゴブリンキングが付けるバフの効果（`_GoblinBuff.EFFECTS` と、上書きした効果）
#[derive(Clone, Debug, Default)]
pub struct GoblinBuffInfo { pub effects: Vec<(StatTarget, Vec<f64>)>, pub special: u8, pub special_values: Vec<f64> }

/// よく使う名前の番号
#[derive(Default, Clone, Copy)]
pub struct KnownNames {
    pub burning_rush: u32,
    pub burning_cross: u32,
    pub lava_impact: u32,
    pub crimson_impact: u32,
    pub blaze_axe: u32,
    pub ignition: u32,
    pub vortex_impact: u32,
    pub eruption: u32,
    pub flame_spin: u32,
    pub blazing_swing: u32,
    pub wrath_axe: u32,
    pub axe_spiral: u32,
}

/// よく使うクラスの番号（無ければ u32::MAX）
#[derive(Clone, Copy)]
pub struct KnownClasses {
    pub ignition_buff: u32,
    pub ignition_lead: u32,
    pub gear_buff: u32,
    pub vortex_buff: u32,
    pub lifesteal: u32,
    pub flame_area_zone: u32,
    pub cross_rush_buff: u32,
    pub starfire_stack: u32,
    pub rage1_stack: u32,
    pub ending_flame_buff: u32,
    pub damage_amp_stack: u32,
    pub hp_wave_stack: u32,
    pub special_hit_stack: u32,
    pub lingering_buff: u32,
    pub gale_buff: u32,
    pub specialist_buff: u32,
    pub flame_spin: u32,
    pub flame_area: u32,
    pub crimson_impact: u32,
    pub final_strike: u32,
    pub eruption: u32,
    pub dream_arrow: u32,
    pub wrath_follow: [u32; 3],
    pub will_shock: u32,
    pub tenfold_roar: u32,
    pub illusion_impact: u32,
    pub erosion_buff: u32,
    pub burst_buff: u32,
    pub imagine_proc: u32,
}

impl Default for KnownClasses {
    fn default() -> Self {
        KnownClasses {
            ignition_buff: u32::MAX, ignition_lead: u32::MAX, gear_buff: u32::MAX, vortex_buff: u32::MAX,
            lifesteal: u32::MAX, flame_area_zone: u32::MAX, cross_rush_buff: u32::MAX, starfire_stack: u32::MAX,
            rage1_stack: u32::MAX, ending_flame_buff: u32::MAX, damage_amp_stack: u32::MAX, hp_wave_stack: u32::MAX,
            special_hit_stack: u32::MAX, lingering_buff: u32::MAX, gale_buff: u32::MAX, specialist_buff: u32::MAX,
            flame_spin: u32::MAX, flame_area: u32::MAX, crimson_impact: u32::MAX, final_strike: u32::MAX,
            eruption: u32::MAX, dream_arrow: u32::MAX, wrath_follow: [u32::MAX; 3],
            will_shock: u32::MAX, tenfold_roar: u32::MAX, illusion_impact: u32::MAX, erosion_buff: u32::MAX,
            burst_buff: u32::MAX, imagine_proc: u32::MAX,
        }
    }
}

/// バフを作る（affects_recast_speed はクラスの属性）
impl<'a> Sim<'a> {
    pub fn buff(&self, beh: Beh, cls: u32, hooks: u32) -> ModEntry {
        let affects = self.ch.classes.info.get(&cls).map_or(true, |i| i.affects_recast_speed);
        ModEntry { beh, cls, hooks, affects_recast_speed: affects, stacks: 1.0 }
    }
    pub fn buff_stacks(&self, beh: Beh, cls: u32, hooks: u32, stacks: f64) -> ModEntry {
        let mut e = self.buff(beh, cls, hooks);
        e.stacks = stacks;
        e
    }
    /// ひな形からスキルを作って `skills` に置く
    pub fn spawn(&mut self, cls: u32) -> usize {
        let skill = self.ch.content.templates.get(&cls).cloned()
            .unwrap_or_else(|| panic!("ひな形の無いクラス: {}", self.ch.classes.names[cls as usize]));
        self.add_skill(skill)
    }
    pub fn cc(&self) -> &CharContent { &self.ch.content }

    // ---------------------------------------------------------------- Modifier のフック
    pub fn mod_raw(&self, m: usize, ctx: &mut Ctx) {
        match &self.mods[m].beh {
            Beh::Skill(s) => self.skill_raw(*s, ctx),
            _ => self.raw_hook(m, ctx),
        }
    }
    pub fn mod_final(&self, m: usize, ctx: &mut Ctx) {
        match &self.mods[m].beh {
            Beh::Skill(s) => self.skill_final(*s, ctx),
            _ => self.final_hook(m, ctx),
        }
    }
    pub fn mod_settled(&self, m: usize, ctx: &mut Ctx) {
        match &self.mods[m].beh {
            Beh::Skill(s) => self.skill_settled(*s, ctx),
            _ => self.settled_hook(m, ctx),
        }
    }
    pub fn mod_active_raw(&self, m: usize, ctx: &mut Ctx) { self.active_raw_hook(m, ctx) }
    pub fn mod_active_final(&self, m: usize, ctx: &mut Ctx) { self.active_final_hook(m, ctx) }
    pub fn mod_on_hit(&mut self, m: usize, ctx: &Ctx, result: &AttackResult) {
        match self.mods[m].beh.clone() {
            Beh::Skill(s) => self.skill_on_hit(s, ctx, result),
            _ => self.hit_hook(m, ctx, result),
        }
    }
    pub fn mod_on_cast(&mut self, m: usize, skill: usize) {
        match self.mods[m].beh.clone() {
            Beh::Skill(s) => self.skill_on_cast(s, skill),
            _ => self.cast_hook(m, skill),
        }
    }
    pub fn mod_on_gain(&mut self, m: usize, res: usize, gained: f64) { self.gain_hook(m, res, gained) }
    pub fn mod_on_spend(&mut self, m: usize, res: usize, spent: f64) { self.spend_hook(m, res, spent) }
    pub fn mod_on_battle_start(&mut self, m: usize) {
        match self.mods[m].beh { Beh::Skill(s) => self.imagine_battle_start(s), Beh::Ally(_) => self.ally_battle_start(m), _ => self.battle_start_hook(m) }
    }
    pub fn mod_on_kill(&mut self, m: usize, ctx: &Ctx) { self.kill_hook(m, ctx) }
    pub fn mod_adjust_target_bonuses(&self, m: usize, ctx: &Ctx, bonuses: &mut [f64], indices: &[usize]) {
        if m > usize::MAX / 2 { self.flare_burst_adjust(usize::MAX - m, bonuses, indices); return; }
        match self.mods[m].beh {
            Beh::TwinStrikerPassive => self.ts_adjust(ctx, bonuses, indices),
            Beh::KiwamiDamageAmp { .. } => self.damage_amp_adjust(bonuses, indices),
            Beh::ImagineBuff { .. } => self.main_target_adjust(ctx, bonuses, indices),
            _ => {}
        }
    }

    // ---------------------------------------------------------------- ローテーション・周期
    pub fn rotation_call(&mut self, kind: CallKind) {
        match kind {
            CallKind::Crimson => { self.use_crimson_impact(); }
            CallKind::WrathAxe => self.press_wrath_axe_follow_up(),
            CallKind::FinalStrike => { self.use_final_strike(); }
            CallKind::CrimsonBlow => { self.use_crimson_blow(); }
            CallKind::AxeTap => self.axe_tap(),
        }
    }
    pub fn run_periodic(&mut self, kind: &Periodic) -> bool {
        match kind {
            Periodic::BoilingDrain => self.boiling_drain(),
            Periodic::IgnitionApply { skill } => { self.ignition_apply(*skill); false }
            Periodic::ImagineApply { skill } => { self.receive_active(*skill, 1.0); false }
            Periodic::PainResolve => self.pain_resolve_tick(),
            Periodic::DenvelDrain { skill, token, attached_at } => self.denvel_drain(*skill, *token, *attached_at),
            Periodic::ImaginePulse { skill } => self.imagine_pulse(*skill),
            Periodic::StreamBurst { skill, token, until } => self.stream_burst(*skill, *token, *until),
            Periodic::BanditBurn { skill } => self.bandit_burn_tick(*skill),
            Periodic::AllyEvery { m, act, slot } => self.ally_every_tick(*m, *act, *slot),
            Periodic::AllyLater { m, act } => self.ally_later_tick(*m, *act),
            Periodic::PartyShareLater { skill, strength, until } => self.party_share_later(*skill, *strength, *until),
            Periodic::OniBiTick => self.oni_bi_tick(),
            Periodic::S4FormlessFourApply => self.s4_formless_four_apply(),
        }
    }

    pub fn psychoscope_remaining(&self) -> f64 {
        let Some(m) = self.cc().psychoscope else { return 0.0 };
        match &self.mods[m].beh {
            Beh::DreamArrowRainCore { .. } => match &self.st.rain {
                Some(r) => pmax(r.ready_time - self.time, 0.0),
                None => 0.0,
            },
            Beh::IllusionCollapseCore => match self.st.illusion_cd {
                Some(r) => pmax(r - self.time, 0.0),
                None => 0.0,
            },
            _ => 0.0,
        }
    }

    /// `type(skill).Buff`（スキル自身のバフの型）
    pub fn skill_buff_class(&self, s: usize) -> Option<u32> {
        let c = &self.cc().c;
        match &self.skills[s].beh {
            SBeh::Ignition => Some(c.ignition_buff),
            SBeh::BurningGear => Some(c.gear_buff),
            SBeh::VortexImpact => Some(c.vortex_buff),
            SBeh::Imagine(d) => Some(d.buff_cls),
            _ => None,
        }
    }

    pub fn final_stat_of(&self, skill: usize) -> FinalStat { self.final_stat(skill) }
}
