//! 祈願心相晶の固有効果（夢幻アローレイン以外の7投影）と、料理・薬。
//! ノードの有無（`has_node_modifier`）と数は読み込みのときに `Pat` へ写してある。

use super::*;

/// 心相晶のノードの有無と数（ノードが無ければ数は0）
#[derive(Clone, Debug, Default)]
pub struct Pat {
    pub nodes: std::collections::HashSet<String>,
    // 戦意激動
    pub will_max: f64, pub will_interval: f64, pub pain_interval: f64, pub sixfold_min: f64, pub sixfold_hp: f64,
    pub boiling_def: f64, pub tenfold_min: f64, pub tenfold_interval: f64, pub tenfold_hp: f64, pub tenfold_def: f64,
    pub shock_ratio: f64, pub shock_mastery_per: f64, pub shock_mastery_cap: f64, pub shock_per_stack: f64,
    // 幻滅の崩壊
    pub ic_recast: f64, pub ic_ratio: f64, pub precise: (f64, f64), pub swift: (f64, f64), pub fortunate: (f64, f64),
    pub violent_cap: f64, pub chain: (f64, f64), pub quick: (f64, f64), pub charged: (f64, f64), pub erosion: (f64, f64),
    pub weaken_duration: f64, pub gap: f64, pub ends: f64, pub final_collapse: f64,
    // イマジン顕現
    pub im_element: f64, pub im_non_imagine: f64, pub ordinary: f64, pub chain_link: (f64, f64, f64),
    pub cycle: (f64, f64, f64), pub harmony: f64, pub refine: f64, pub overflow: (f64, f64, f64), pub burst: (f64, f64, f64),
    pub has_consumables: bool,
    // 鼓舞の讃歌
    pub insp_dmg: f64, pub blessing: (f64, f64), pub armor_break: f64, pub amplified: f64, pub climax: (f64, f64, f64),
    // 累功の刻傷
    pub mm_interval: f64, pub mm_lifetime: f64, pub mm_atk: f64, pub mm_threshold: f64, pub crit_chant: f64,
    pub crit_speed: f64, pub crit_attr: f64, pub deploy: f64, pub accumulate: (f64, f64), pub gust: f64,
    pub golden: (f64, f64, f64), pub sequence: (f64, f64), pub reckoning: (f64, f64),
    // 累勢ブラスト
    pub sb_hits: f64, pub sb_max: f64, pub sb_stack_dur: f64, pub sb_burst_dur: f64, pub sb_stack_atk: f64,
    pub sb_burst_atk: f64, pub haste: f64, pub chant: (f64, f64), pub break_up: f64, pub quick_drive: f64,
    pub engage: f64, pub engage_melee: f64, pub surge: f64, pub double: f64, pub deep_store: (f64, f64), pub afterglow: f64,
    pub finale: (f64, f64),
    // ステータスハーモニー
    pub es_per: f64, pub es_duration: f64, pub tempo: f64, pub power: f64, pub sustain: f64, pub reprise: f64,
    pub echo: (f64, f64), pub echo_mean: f64, pub chain_mean: f64, pub strong_beat: f64, pub grand_finale: f64, pub perfect: (f64, f64, f64, f64),
    pub quartet: (f64, f64),
}

impl Pat {
    pub fn has(&self, node: &str) -> bool { self.nodes.contains(node) }
}

#[derive(Clone, Copy, Default, Debug)]
pub struct BurstState { pub hits: f64, pub stacks: f64, pub stacks_until: f64, pub burst_until: Option<f64> }

/// ステータスハーモニーの状態（`until` は辞書の挿入順を保つ）
#[derive(Clone, Default, Debug)]
pub struct SymphonyState {
    pub until: Vec<(u8, f64, f64)>,   // (種類, 終わり, 長さ)
    pub echo_chance: f64,
    pub three_since: Option<f64>,
    pub perfect_until: Option<f64>,
    /// 直前に押した通常攻撃以外のスキル（`base_skill_name`）
    pub last_non_basic: Option<u32>,
    /// 「最も高い1つ」の行き先（`element_symphony._retarget`。0=会心 1=ファスト 2=幸運 3=器用さ 4=万能）
    pub target: Option<u8>,
    pub target_amount: f64,
    pub target_key: (Vec<(u8, f64)>, Option<f64>),
    pub measuring: bool,
}

const K_BASIC: u8 = 0;
const K_ULTIMATE: u8 = 3;
const K_MODULATION: u8 = 4;

impl SymphonyState {
    fn active(&self, now: f64) -> Vec<u8> { self.until.iter().filter(|x| x.1 > now + 1e-9).map(|x| x.0).collect() }
    fn set(&mut self, kind: u8, until: f64, duration: f64) {
        match self.until.iter_mut().find(|x| x.0 == kind) {
            Some(x) => { x.1 = until; x.2 = duration; }
            None => self.until.push((kind, until, duration)),
        }
    }
}

fn kind_of(stype: SkillType) -> Option<u8> {
    match stype {
        SkillType::Basic => Some(0), SkillType::Special => Some(1), SkillType::Mastery => Some(2),
        SkillType::Ultimate => Some(K_ULTIMATE), _ => None,
    }
}

fn is_class_skill(stype: SkillType) -> bool { kind_of(stype).is_some() }

impl<'a> Sim<'a> {
    fn pat(&self) -> &Pat { &self.cc().pat }

    fn add_adaptive_atk(&self, ctx: &mut Ctx, amount: f64) {
        if self.ch.job.physical { ctx.ws.atk += amount; } else { ctx.ws.atk_magic += amount; }
    }

    // ---------------------------------------------------------------- 戦意激動
    pub fn will_gain_stack(&mut self) {
        let max = self.pat().will_max + if self.pat().has("RaisedLimit") { self.cc().pat_raised_extra } else { 0.0 };
        self.st.will_stacks = pmin(max, self.st.will_stacks + 1.0);
    }

    pub fn battle_will_start(&mut self) {
        if !self.pat().has("StandFirm") { return; }
        let interval = self.pat().pain_interval;
        self.schedule_periodic(interval, Periodic::PainResolve, None);
    }

    pub fn pain_resolve_tick(&mut self) -> bool {
        if !self.battle_ongoing() { return false; }
        self.will_gain_stack();
        true
    }

    pub fn battle_will_hit(&mut self, ctx: &Ctx) {
        if matches!(self.skills[ctx.skill].beh, SBeh::WillShock | SBeh::TenfoldRoar) { return; }
        let ch = self.ch; let p = &ch.content.pat;
        let stat = &ctx.fs;
        let now = self.time;
        let stacks = self.st.will_stacks;
        if cooldown_trigger(&mut self.st.will_cd, now, p.will_interval) {
            let mut fixed = 0.0;
            if stacks >= p.sixfold_min {
                if p.has("SixfoldQuake") { fixed += p.sixfold_hp * stat.hp; }
                if p.has("BoilingSpirit") { fixed += p.boiling_def * stat.defense; }
            }
            let s = self.spawn(self.cc().c.will_shock);
            self.set_single_attack(s, p.shock_ratio, fixed);
            self.trigger_skill(s, 0.0);
            self.will_gain_stack();
        }
        if p.has("TenfoldCollapse") && stacks >= p.tenfold_min
            && cooldown_trigger(&mut self.st.roar_cd, now, p.tenfold_interval) {
            let fixed = p.tenfold_hp * stat.hp + p.tenfold_def * stat.defense;
            let s = self.spawn(self.cc().c.tenfold_roar);
            self.set_single_attack(s, 0.0, fixed);
            self.trigger_skill(s, 0.0);
        }
    }

    pub fn set_single_attack(&mut self, s: usize, ratio: f64, fixed: f64) {
        let mut d = (*self.skills[s].d).clone();
        d.attacks = vec![Attack { ratio, fixed, delay: 0.0, at: None, max_targets: None, tag: 0 }];
        self.skills[s].d = Rc::new(d);
    }

    pub fn will_shock_settled(&self, ctx: &mut Ctx) {
        let p = self.pat();
        let stat = &mut ctx.fs;
        stat.damage_multiplier *= (1.0 + pmin(p.shock_mastery_per * stat.mastery, p.shock_mastery_cap))
            * (1.0 + p.shock_per_stack * self.st.will_stacks);
    }

    // ---------------------------------------------------------------- 幻滅の崩壊
    pub fn illusion_hit(&mut self) {
        let ch = self.ch; let p = &ch.content.pat;
        let mut recast = p.ic_recast;
        if p.has("Quick") { recast = p.quick.0; }
        if p.has("Charged") { recast = p.charged.0; }
        if !cooldown_trigger(&mut self.st.illusion_cd, self.time, recast) { return; }
        let violent = p.has("Violent");
        let cls = self.cc().c.illusion_impact;
        let s = self.spawn(cls);
        self.make_impact(s, violent, p.ic_ratio);
        self.trigger_skill(s, 0.0);
        if p.has("Chain") && self.illusion_chain() {
            let s = self.spawn(cls);
            self.make_impact(s, violent, p.ic_ratio);
            self.trigger_skill(s, 0.0);
        }
        if p.has("Erosion") {
            let c = self.cc().c.erosion_buff;
            let e = self.buff(Beh::ErosionBuff, c, H_AFINAL);
            self.refresh_buff(e, p.erosion.0);
        }
        if p.has("Weaken") { self.st.weaken = self.time + p.weaken_duration; }
    }

    fn make_impact(&mut self, s: usize, violent: bool, ratio: f64) {
        let mut d = (*self.skills[s].d).clone();
        d.attacks = vec![Attack { ratio, fixed: 0.0, delay: 0.0, at: None, max_targets: None, tag: 0 }];
        d.always_crit = violent;
        self.skills[s].d = Rc::new(d);
    }

    fn illusion_chain(&mut self) -> bool {
        if self.accumulate {
            let mean = self.pat().chain_mean;
            return self.take_progress("_illusion_collapse_chain", mean, 1.0) != 0;
        }
        let (base, step) = self.pat().chain;
        let chance = self.st.chain_chance.unwrap_or(base);
        if self.random_slot(4, "illusion_collapse_chain") < chance {
            self.st.chain_chance = Some(base);
            return true;
        }
        self.st.chain_chance = Some(pmin(1.0, chance + step));
        false
    }

    pub fn illusion_impact_settled(&self, ctx: &mut Ctx) {
        let p = self.pat();
        let stat = &mut ctx.fs;
        let mut multiplier = 1.0;
        if p.has("Precise") { multiplier *= 1.0 + pmin(p.precise.0 * stat.mastery, p.precise.1); }
        if p.has("Swift") { multiplier *= 1.0 + pmin(p.swift.0 * stat.fast, p.swift.1); }
        if p.has("Fortunate") {
            let extra = pmin(p.fortunate.0 * stat.luck, p.fortunate.1);
            multiplier *= (p.ic_ratio + extra) / p.ic_ratio;
        }
        if p.has("Violent") { stat.dmg_crit += pmin(stat.crit, p.violent_cap); }
        if p.has("Quick") { multiplier *= p.quick.1; }
        if p.has("Charged") { multiplier *= p.charged.1; }
        let ratio = self.target.as_ref().map(|t| t.hp() / t.def.max_hp);
        let range = if p.has("Gap") && ratio.map_or(true, |r| (0.20..=0.80).contains(&r)) {
            p.gap
        } else if p.has("Ends") && ratio.map_or(true, |r| r < 0.20 || r >= 0.80) {
            p.ends
        } else { 1.0 };
        multiplier *= range;
        if p.has("FinalCollapse") { multiplier *= p.final_collapse; }
        stat.damage_multiplier *= multiplier;
    }

    // ---------------------------------------------------------------- イマジン顕現
    fn is_imagine_damage(&self, s: usize) -> bool {
        self.skills[s].d.stype == SkillType::Imagine || matches!(self.skills[s].beh, SBeh::ImagineProc { .. } | SBeh::MoonCurse { .. })
    }

    fn chain_active(&self, now: f64) -> f64 { let (n, until) = self.st.chain_stacks; if until > now + 1e-9 { n } else { 0.0 } }

    pub fn manifest_final(&self, ctx: &mut Ctx) {
        if self.skills[ctx.skill].d.name == NO_NAME { return; }
        let p = self.pat();
        let stat = &mut ctx.fs;
        if !self.is_imagine_damage(ctx.skill) {
            stat.damage_multiplier *= p.im_non_imagine;
            return;
        }
        let now = self.time;
        stat.skill_element_bonus += p.im_element;
        if p.has("Ordinary") { stat.dmg_genmou += p.ordinary; }
        if p.has("ChainLink") { stat.dmg_genmou += p.chain_link.0 * self.chain_active(now); }
        if p.has("Cycle") && now % p.cycle.0 < p.cycle.1 { stat.skill_element_bonus += p.cycle.2; }
        if p.has("Harmony") && p.has_consumables { stat.skill_element_bonus += p.harmony; }
        if p.has("Refine") { stat.refinement_up += p.refine; }
        if p.has("Overflow") {
            let excess = pmax(0.0, stat.season_strength - p.overflow.0);
            stat.skill_element_bonus += p.overflow.2 * py_floordiv(excess, p.overflow.1);
        }
    }

    pub fn manifest_hit(&mut self, ctx: &Ctx) {
        let p = self.pat();
        if !p.has("ChainLink") || !self.is_imagine_damage(ctx.skill) { return; }
        let (_, duration, max) = p.chain_link;
        let now = self.time;
        self.st.chain_stacks = (pmin(max, self.chain_active(now) + 1.0), now + duration);
    }

    pub fn manifest_cast(&mut self, skill: usize) {
        let ch = self.ch; let p = &ch.content.pat;
        if !p.has("Burst") { return; }
        let (max_marks, _, duration) = p.burst;
        let (stype, can_be_lucky) = (self.skills[skill].d.stype, self.skills[skill].d.can_be_lucky);
        let active: Vec<usize> = self.actives.iter().copied()
            .filter(|&a| matches!(self.mods[self.active_pool[a].modifier].beh, Beh::BurstBuff { .. })).collect();
        if is_class_skill(stype) && can_be_lucky {
            // 効果中は印がたまらない
            if active.is_empty() { self.st.marks = pmin(max_marks, self.st.marks + 1.0); }
        } else if stype == SkillType::Imagine {
            // 効果中にもう一度使うと消える
            for a in active { self.remove_buff(a); }
            if self.st.marks != 0.0 {
                let c = self.cc().c.burst_buff;
                let e = self.buff(Beh::BurstBuff { marks: self.st.marks }, c, H_AFINAL);
                self.refresh_buff(e, duration);
                self.st.marks = 0.0;
            }
        }
    }

    pub fn burst_buff_final(&self, ctx: &mut Ctx, marks: f64) {
        if self.is_imagine_damage(ctx.skill) { ctx.fs.dmg_genmou += self.pat().burst.1 * marks; }
    }

    // ---------------------------------------------------------------- 鼓舞の讃歌
    fn hymn_strength(&self) -> f64 {
        let p = self.pat();
        let mut scale = 1.0;
        if p.has("Amplified") { scale *= p.amplified; }
        if p.has("Climax") && self.time % p.climax.0 < p.climax.1 { scale *= p.climax.2; }
        scale
    }

    pub fn inspiration_raw(&self, ctx: &mut Ctx) {
        let p = self.pat();
        if !p.has("Blessing") { return; }
        let scale = self.hymn_strength();
        ctx.ws.main_stat_up += p.blessing.0 * scale;
        self.add_adaptive_atk_up(ctx, p.blessing.1 * scale);
    }

    pub fn inspiration_final(&self, ctx: &mut Ctx) {
        let p = self.pat();
        ctx.fs.dmg_genmou += p.insp_dmg * self.hymn_strength();
        if p.has("ArmorBreak") { ctx.fs.dmg_genmou += p.armor_break; }
    }

    // ---------------------------------------------------------------- 累功の刻傷
    fn mark_stacks(&self, now: f64) -> f64 {
        let p = self.pat();
        if now >= p.mm_lifetime { return 0.0; }
        let interval = if p.has("Accumulate") { p.accumulate.0 } else if p.has("Gust") { p.gust } else { p.mm_interval };
        let initial = if p.has("Deploy") { p.deploy } else { 0.0 };
        initial + py_floordiv(now, interval).trunc()
    }

    /// 戦闘開始（最初のヒット）からの経過秒。最初のヒットの前は0（Python の `merit_marks.elapsed`）
    fn merit_elapsed(&self) -> f64 {
        match self.first_hit_time { None => 0.0, Some(f) => self.time - f }
    }

    pub fn merit_raw(&self, ctx: &mut Ctx) {
        let p = self.pat();
        let stacks = self.mark_stacks(self.merit_elapsed());
        if stacks == 0.0 { return; }
        let per_stack = if p.has("Accumulate") { p.accumulate.1 } else { p.mm_atk };
        let mut scale = 1.0;
        if p.has("GoldenHour") && p.golden.0 <= stacks && stacks <= p.golden.1 { scale *= p.golden.2; }
        if p.has("Sequence") && stacks >= p.sequence.0 { scale *= p.sequence.1; }
        self.add_adaptive_atk(ctx, per_stack * stacks * scale);
        let excess = pmax(0.0, stacks - p.mm_threshold);
        if excess != 0.0 {
            if p.has("CriticalChant") { ctx.ws.chant_speed_bonus += p.crit_chant * excess; }
            if p.has("CriticalSpeed") { ctx.ws.attack_speed_bonus += p.crit_speed * excess; }
            if p.has("CriticalAttribute") { self.add_adaptive_atk_up(ctx, p.crit_attr * excess); }
        }
    }

    pub fn merit_final(&self, ctx: &mut Ctx) {
        let p = self.pat();
        let now = self.merit_elapsed();
        if p.has("Reckoning") && p.reckoning.0 <= now && now < p.mm_lifetime { ctx.fs.dmg_genmou += p.reckoning.1; }
    }

    // ---------------------------------------------------------------- 累勢ブラスト
    fn burst_settled(&self, now: f64) -> BurstState {
        let mut s = self.st.burst;
        let p = self.pat();
        if let Some(until) = s.burst_until {
            if now + 1e-9 >= until {
                s.burst_until = None;
                if p.has("Afterglow") {
                    s.stacks = p.afterglow;
                    s.stacks_until = until + p.sb_stack_dur;
                }
            }
        }
        if s.stacks != 0.0 && now + 1e-9 >= s.stacks_until { s.stacks = 0.0; }
        s
    }

    fn bursting(s: &BurstState, now: f64) -> bool { matches!(s.burst_until, Some(u) if now < u) }

    fn burst_scales(&self) -> (f64, f64) {
        let p = self.pat();
        let (mut stack_scale, mut burst_scale) = (1.0, 1.0);
        if p.has("Surge") { burst_scale *= p.surge; }
        if p.has("Double") { stack_scale *= p.double; burst_scale *= p.double; }
        (stack_scale, burst_scale)
    }

    pub fn stacking_hit(&mut self, ctx: &Ctx) {
        let st = self.skills[ctx.skill].d.stype;
        if st != SkillType::Basic && st != SkillType::Special { return; }
        let now = self.time;
        let mut s = self.burst_settled(now);
        let ch = self.ch; let p = &ch.content.pat;
        if Self::bursting(&s, now) { self.st.burst = s; return; }
        let required = p.sb_hits - if p.has("QuickDrive") { p.quick_drive } else { 0.0 };
        let mut count = 1.0;
        if self.skills[ctx.skill].d.is_melee && p.has("Engage") { count += p.engage_melee; }
        s.hits += self.skills[ctx.skill].damage_weight * count;
        if s.hits < required { self.st.burst = s; return; }
        s.hits -= required;
        s.stacks += 1.0;
        s.stacks_until = now + p.sb_stack_dur;
        let maximum = p.sb_max + if p.has("DeepStore") { p.deep_store.0 } else { 0.0 };
        if s.stacks >= maximum {
            s.stacks = 0.0;
            let duration = p.sb_burst_dur + if p.has("Engage") { p.engage } else { 0.0 };
            s.burst_until = Some(now + duration);
        }
        self.st.burst = s;
    }

    pub fn stacking_raw(&self, ctx: &mut Ctx) {
        let now = self.time;
        let s = self.burst_settled(now);
        let p = self.pat();
        let (stack_scale, burst_scale) = self.burst_scales();
        if s.stacks != 0.0 {
            self.add_adaptive_atk(ctx, p.sb_stack_atk * s.stacks * stack_scale);
            if p.has("Chant") { ctx.ws.attack_speed_bonus += p.chant.0 * s.stacks; }
        }
        if Self::bursting(&s, now) {
            let atk = if p.has("DeepStore") { p.deep_store.1 } else { p.sb_burst_atk };
            self.add_adaptive_atk(ctx, atk * burst_scale);
            if p.has("Haste") { ctx.ws.chant_speed_bonus += p.haste; }
            if p.has("Chant") { ctx.ws.attack_speed_bonus += p.chant.1; }
            if p.has("Break") { self.add_adaptive_atk_up(ctx, p.break_up); }
        }
    }

    pub fn stacking_final(&self, ctx: &mut Ctx) {
        let p = self.pat();
        if !p.has("Finale") { return; }
        let s = self.burst_settled(self.time);
        let mut bonus = p.finale.0 * s.stacks;
        if Self::bursting(&s, self.time) { bonus += p.finale.1; }
        ctx.fs.dmg_genmou += bonus;
    }

    // ---------------------------------------------------------------- ステータスハーモニー
    fn symphony(&mut self) -> &mut SymphonyState {
        let base = self.cc().pat.echo.0;
        self.st.symphony.get_or_insert_with(|| SymphonyState { echo_chance: base, ..Default::default() })
    }

    fn symphony_settle(&mut self) {
        let ch = self.ch; let p = &ch.content.pat;
        let now = self.time;
        self.symphony();
        if p.has("Echo") {
            let n = self.st.symphony.as_ref().unwrap().until.len();
            for i in 0..n {
                let (_, mut until, duration) = self.st.symphony.as_ref().unwrap().until[i];
                while until <= now + 1e-9 && until > 0.0 {
                    if !self.symphony_echo() {
                        // 戻らなかったスタックは消える（次に押すまで抽選しない）
                        self.st.symphony.as_mut().unwrap().until[i].1 = 0.0;
                        break;
                    }
                    until += duration;
                    self.st.symphony.as_mut().unwrap().until[i].1 = until;
                }
            }
        }
        if p.has("Perfect") {
            let (stacks, hold, duration, _) = p.perfect;
            let s = self.st.symphony.as_mut().unwrap();
            if let Some(pu) = s.perfect_until {
                if now + 1e-9 >= pu {
                    s.until.clear();
                    s.perfect_until = None;
                    s.three_since = None;
                }
            }
            let count = s.active(now).len() as f64;
            if s.perfect_until.is_none() {
                if count >= stacks {
                    match s.three_since {
                        None => s.three_since = Some(now),
                        Some(since) => if now - since >= hold - 1e-9 { s.perfect_until = Some(since + hold + duration); },
                    }
                } else {
                    s.three_since = None;
                }
            }
        }
    }

    fn symphony_echo(&mut self) -> bool {
        if self.accumulate {
            let mean = self.pat().echo_mean;
            return self.take_progress("_element_symphony_echo", mean, 1.0) != 0;
        }
        let (base, step) = self.pat().echo;
        let chance = self.st.symphony.as_ref().unwrap().echo_chance;
        if self.random_slot(5, "element_symphony_echo") < chance {
            self.st.symphony.as_mut().unwrap().echo_chance = base;
            return true;
        }
        self.st.symphony.as_mut().unwrap().echo_chance = pmin(1.0, chance + step);
        false
    }

    pub fn symphony_cast(&mut self, skill: usize) {
        self.symphony_settle();
        let d = self.skills[skill].d.clone();
        if !d.can_be_lucky { return; }
        let Some(kind) = kind_of(d.stype) else { return };
        let ch = self.ch; let p = &ch.content.pat;
        let now = self.time;
        let mut duration = p.es_duration;
        if kind == K_BASIC && p.has("Sustain") { duration += p.sustain; }
        if kind == K_ULTIMATE && p.has("Reprise") { duration += p.reprise; }
        let name = self.base_of(d.name);
        let s = self.symphony();
        let before = s.active(now);
        let mut renewed: Vec<u8> = Vec::new();
        if before.contains(&kind) { renewed.push(kind); }
        s.set(kind, now + duration, duration);
        if kind != K_BASIC {
            if p.has("Modulation") && s.last_non_basic.is_some() {
                if s.last_non_basic == Some(name) {
                    // 同じスキルを続けると消える（余韻残響でも戻らない）
                    if let Some(x) = s.until.iter_mut().find(|x| x.0 == K_MODULATION) { x.1 = 0.0; }
                } else {
                    if before.contains(&K_MODULATION) { renewed.push(K_MODULATION); }
                    s.set(K_MODULATION, now + p.es_duration, p.es_duration);
                }
            }
            s.last_non_basic = Some(name);
        }
        self.symphony_retarget(&renewed);
    }

    pub fn symphony_hit(&mut self) {
        self.symphony_settle();
        self.symphony_retarget(&[]);
    }

    /// `element_symphony._amount`
    fn symphony_amount(&self, kinds: &[u8]) -> f64 {
        let p = self.pat();
        let mut amount = 0.0;
        for (i, &k) in kinds.iter().enumerate() {
            let x = p.es_per * self.symphony_scale(k);
            amount = if i == 0 { 0.0 + x } else { amount + x };
        }
        if let Some(s) = &self.st.symphony {
            if let Some(pu) = s.perfect_until { if self.time < pu { amount *= p.perfect.3; } }
        }
        amount
    }

    /// `element_symphony._retarget`（`renewed` は付き直した種類。消える前の分に新しい分も足して比べる）
    fn symphony_retarget(&mut self, renewed: &[u8]) {
        let now = self.time;
        let s = self.symphony();
        let stacks: Vec<(u8, f64)> = s.until.iter().filter(|x| x.1 > now + 1e-9).map(|x| (x.0, x.1)).collect();
        let key = (stacks, s.perfect_until);
        if key == s.target_key { return; }
        let ended = s.target_key.0.iter().any(|x| !key.0.contains(x));
        s.target_key = key;
        let kinds = self.symphony_active();
        let amount = self.symphony_amount(&kinds);
        if ended || self.symphony().target.is_none() {
            self.symphony().measuring = true;
            let (mut rates, crit_up) = self.primary_rates();
            let mut own = self.symphony().target_amount;
            for &k in renewed { own += self.pat().es_per * self.symphony_scale(k); }
            let s = self.symphony();
            s.measuring = false;
            if let Some(t) = s.target {
                rates[t as usize] += own * if t == 0 { 1.0 + crit_up } else { 1.0 };
            }
            s.target = Some(crate::content::misc::highest_rate(&rates));
        }
        self.symphony().target_amount = amount;
    }

    fn symphony_active(&self) -> Vec<u8> {
        match &self.st.symphony { Some(s) => s.active(self.time), None => Vec::new() }
    }

    /// `element_symphony._kind_scale`
    fn symphony_scale(&self, kind: u8) -> f64 {
        let p = self.pat();
        if kind == K_BASIC && p.has("StrongBeat") { p.strong_beat }
        else if kind == K_ULTIMATE && p.has("GrandFinale") { p.grand_finale } else { 1.0 }
    }

    pub fn symphony_raw(&self, ctx: &mut Ctx) {
        let p = self.pat();
        if !(p.has("Tempo") || p.has("Power")) { return; }
        let mut count = 0.0;
        for k in self.symphony_active() { count += self.symphony_scale(k); }
        if p.has("Tempo") { ctx.ws.attack_speed_bonus += p.tempo * count; }
        if p.has("Power") { self.add_adaptive_atk_up(ctx, p.power * count); }
    }

    pub fn symphony_final(&self, ctx: &mut Ctx) {
        let p = self.pat();
        let kinds = self.symphony_active();
        if kinds.is_empty() { return; }
        if let Some(s) = &self.st.symphony {
            if !s.measuring {
                let amount = self.symphony_amount(&kinds);
                match s.target {
                    None => ctx.fs.highest_primary_rate_bonus += amount,
                    Some(t) => ctx.primary_additions.push((t, amount)),
                }
            }
        }
        if p.has("Quartet") && kinds.len() as f64 >= p.quartet.0 { ctx.fs.dmg_genmou += p.quartet.1; }
    }
}

/// `battle_helpers.Cooldown.trigger`（None は ready_time = -inf）
pub fn cooldown_trigger(ready_time: &mut Option<f64>, now: f64, seconds: f64) -> bool {
    if let Some(r) = *ready_time { if !(now + 1e-9 >= r) { return false; } }
    *ready_time = Some(now + seconds);
    true
}
