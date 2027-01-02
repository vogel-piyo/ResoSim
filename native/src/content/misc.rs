//! Modifier のフック（ジョブの常在効果・アビリティ・バフ・モジュール・因子・心相晶・映痕）。

use super::*;
use super::crimson::add_final_dmg;
use crate::content::Beh as B;

#[derive(Clone, Copy, Default, Debug)]
pub struct TsConsts {
    pub fire_element_atk: f64,
    pub strength: f64,
    pub main_stat_rate_bonus: f64,
    pub fast_to_attack_speed: f64,
    pub mastery_damage_strength: f64,
    pub mastery_damage_up: f64,
    pub soul_boost_strength: f64,
    pub soul_attack_speed: f64,
    pub soul_attack_speed_boosted: f64,
    pub soul_dmg_luck: f64,
    pub soul_dmg_crit: f64,
    pub special_stack_duration: f64,
    pub special_stack_cap: f64,
    pub hp_advantage_damage: f64,
    pub hp_advantage_soul_boost: f64,
    pub frame_energy_max_bonus: f64,
    pub frame_energy_per_soul: f64,
    pub gauge_rate: f64,
    pub boiling_final_dmg: f64,
    pub boiling_drain: f64,
    pub boiling_tick: f64,
}

/// 特殊攻撃のスタック（`SpecialHitStack`）の数
#[derive(Clone, Copy, Default, Debug)]
pub struct SpecialConsts { pub base: f64, pub below: f64, pub min: f64, pub max: f64, pub full_at: f64 }

impl SpecialConsts {
    pub fn enhancement_at(&self, ratio: f64) -> f64 {
        if ratio >= self.below { return 0.0; }
        let span = self.below - self.full_at;
        let progress = pmin((self.below - ratio) / span, 1.0);
        self.min + (self.max - self.min) * progress
    }
    pub fn damage_up_at(&self, ratio: f64) -> f64 { self.base * (1.0 + self.enhancement_at(ratio)) }
}

impl<'a> Sim<'a> {
    // ---------------------------------------------------------------- 読み出し
    pub fn boiling(&self) -> bool { self.st.boiling }
    pub fn crimson_gauge_percent(&self) -> f64 {
        if self.st.boiling { 100.0 } else { self.resource_percent(self.cc().r_crimson_gauge) }
    }
    pub fn gauge_is_full(&self) -> bool {
        if !self.resources_registered { return false; }
        let g = self.resources[self.cc().r_crimson_gauge];
        g.maximum > 0.0 && g.current >= g.maximum - 1e-6
    }
    pub fn ignition_active(&self) -> bool { self.has_active(self.cc().c.ignition_buff) }
    pub fn in_flame_area(&self) -> bool { self.has_active(self.cc().c.flame_area_zone) }
    pub fn target_is_elite(&self) -> bool { self.target.as_ref().map_or(true, |t| t.def.elite) }
    pub fn alive_targets(&self, skill: usize, attack: Option<&Attack>) -> f64 {
        match &self.target { None => 1.0, Some(t) => t.reach(&self.skills[skill], attack) as f64 }
    }
    fn stype(&self, ctx: &Ctx) -> SkillType { self.skills[ctx.skill].d.stype }
    fn sname(&self, ctx: &Ctx) -> u32 { self.skills[ctx.skill].d.name }
    fn is_combo(&self, name: u32) -> bool {
        let n = &self.cc().n;
        name == n.burning_cross || name == n.lava_impact || name == n.crimson_impact
    }
    pub fn name_starts_with(&self, name: u32, prefix: &str) -> bool {
        name != NO_NAME && self.ch.names.names[name as usize].starts_with(prefix)
    }
    pub fn add_adaptive_atk_up(&self, ctx: &mut Ctx, amount: f64) {
        if self.ch.job.physical { ctx.ws.atk_up += amount; } else { ctx.ws.atk_magic_up += amount; }
    }
    pub fn gain_frame_energy(&mut self, amount: f64, source: usize) -> f64 {
        let rate = 1.0 + self.final_stat(source).frame_energy_up;
        let r = self.cc().r_frame_energy;
        self.gain_resource(r, amount * rate)
    }

    // ---------------------------------------------------------------- modify_raw
    pub fn raw_hook(&self, m: usize, ctx: &mut Ctx) {
        let ts = self.ts();
        match &self.mods[m].beh {
            B::CrimsonGaugeConversion => ctx.ws.crimson_gauge_rate += ts.gauge_rate,
            B::TwinStrikerPassive => {
                let s = &mut ctx.ws;
                s.atk_fire_element += ts.fire_element_atk;
                s.strength += ts.strength;
                s.main_stat_rate_bonus += ts.main_stat_rate_bonus;
                s.fast_to_attack_speed_up += ts.fast_to_attack_speed;
                s.frame_energy_max_bonus += ts.frame_energy_max_bonus;
                // 炎魂が最大のときの効果（炎舞は何もしない。双炎型は攻撃力+8%＝`TwinStrikerFormlessPassive.MAX_SOUL_ATK_UP`）
                if self.cc().fx.enabled && self.resource_is_full(self.cc().r_frame_soul) { s.atk_up += 0.08; }
            }
            B::SoulFlame { thresholds, up } => {
                let gauge = self.crimson_gauge_percent();
                let stacks = thresholds.iter().filter(|&&t| gauge >= t - 1e-9).count() as f64;
                if stacks == 0.0 { return; }
                let scale = if self.boiling() { 2.0 } else { 1.0 };
                ctx.ws.atk_up += up * stacks * scale;
            }
            B::FlameContract { up, .. } => if self.ignition_active() { ctx.ws.crimson_gauge_up += up },
            B::InfernoMastery { up, .. } => if self.ignition_active() { ctx.ws.strength_up += up },
            B::FlameCrit { threshold, up } => {
                if self.crimson_gauge_percent() <= *threshold { return; }
                ctx.ws.atk_fire_element_up += up;
            }
            B::FlameAreaSpiritFire { fe, .. } => if self.in_flame_area() { ctx.ws.frame_energy_up += fe },
            B::LinkBonds => ctx.ws.highest_primary_bonus += 2000.0,
            B::Inspiration => self.inspiration_raw(ctx),
            B::MeritMarksCore => self.merit_raw(ctx),
            B::StackingBurstCore => self.stacking_raw(ctx),
            B::ElementSymphonyCore => self.symphony_raw(ctx),
            _ => self.fx_raw(m, ctx),
        }
    }

    // ---------------------------------------------------------------- modify_settled（率が決まった後）
    pub fn settled_hook(&self, m: usize, ctx: &mut Ctx) {
        match &self.mods[m].beh {
            B::TwinStrikerPassive => self.ts_settled(ctx),
            B::SixthSenseX1 { crit_damage } => {
                if self.sname(ctx) == self.cc().n.eruption { ctx.fs.dmg_crit = *crit_damage; ctx.fs.crit_excess_dmg_crit = 0.0; }
            }
            B::SingularityX2 { axe_hit_share } => {
                let name = self.sname(ctx);
                let axe = self.name_starts_with(name, "axe_spiral");
                if axe || self.name_starts_with(name, "oni_bi") {
                    let amount = 2.0 * ctx.fs.luck + 2.0 * ctx.fs.mastery;
                    ctx.fs.dmg_genmou += amount;
                }
                // 着けているとアクススパイラルの1ヒットは 4/7（`SingularityX2.AXE_SPIRAL_HIT_SHARE`）
                if axe { ctx.fs.damage_multiplier *= axe_hit_share; }
            }
            B::SingularityX3 { crit_damage } => {
                if let SBeh::FinalStrike { .. } = self.skills[ctx.skill].beh {
                    ctx.fs.dmg_crit += crit_damage * ctx.fs.crit;
                }
            }
            _ => {}
        }
    }

    // ---------------------------------------------------------------- modify_final
    pub fn final_hook(&self, m: usize, ctx: &mut Ctx) {
        let n = self.cc().n;
        match &self.mods[m].beh {
            B::CrimsonGaugeConversion => if self.boiling() { add_final_dmg(&mut ctx.fs, self.ts().boiling_final_dmg) },
            B::TwinStrikerPassive => self.ts_final(ctx),
            B::FlameArmorBreak { v } => ctx.fs.defense_ignore_crit += v,
            B::MultiFlameSlash { per, max } => {
                if self.stype(ctx) != SkillType::Mastery { return; }
                let targets = self.alive_targets(ctx.skill, ctx.attack.as_ref());
                ctx.fs.skill_dmg_bonus += pmin(*max, per * targets);
            }
            B::FlameBreakingSlash { v } => ctx.fs.dmg_crit += v,
            B::RagingFlameEdge2 { per } => {
                if self.stype(ctx) != SkillType::Mastery { return; }
                ctx.fs.recast_speed += ctx.fs.fast * per;
            }
            B::CrimsonImpactCombo { per } => {
                if self.sname(ctx) != n.crimson_impact { return; }
                ctx.fs.skill_dmg_bonus += self.crimson_gauge_percent() * per;
            }
            B::FlameAreaHaste { per } => {
                if !self.in_flame_area() { return; }
                ctx.speed_to.push((1, 0.0, *per));
            }
            B::FlameFocus { threshold, per } => {
                if self.stype(ctx) != SkillType::Mastery { return; }
                ctx.speed_to.push((0, *threshold, *per));
            }
            B::FlameContract { cost, .. } => if self.ignition_active() { ctx.fs.crimson_gauge_cost_rate *= cost },
            B::BurnAttack { v } => if self.target_is_elite() { ctx.fs.fire_element_bonus += v },
            B::CrimsonResolve { v } => if self.boiling() { ctx.fs.fire_element_bonus += v },
            B::FlameChain { .. } => {
                let name = self.sname(ctx);
                if !self.is_combo(name) { return; }
                add_final_dmg(&mut ctx.fs, self.st.flame_chain_applied.get(&name).copied().unwrap_or(0.0));
            }
            B::EruptionFlameDance { .. } => {
                let name = self.sname(ctx);
                if name == n.burning_rush || name == n.eruption { ctx.fs.lucky_disabled = true; }
            }
            B::FallenFlameFate { per, .. } => {
                let name = self.sname(ctx);
                if !self.is_combo(name) { return; }
                let used = self.st.fallen_fate.get(&name).copied().unwrap_or(0.0);
                ctx.fs.fire_element_bonus += used * per;
            }
            B::FallingFlameDanceSecond { v, area } => {
                let name = self.sname(ctx);
                if name != n.lava_impact && name != n.crimson_impact { return; }
                let mut bonus = *v;
                if self.in_flame_area() { bonus += area; }
                ctx.fs.fire_element_bonus += bonus;
            }
            B::FlameAcceleration { v } => if self.sname(ctx) == n.burning_rush { ctx.fs.attack_speed += v },
            B::FlameAreaSpiritFire { dmg, .. } => {
                if self.sname(ctx) != n.burning_rush { return; }
                if self.in_flame_area() { ctx.fs.skill_dmg_bonus += dmg; }
            }
            B::DamageTypeBoost { physical, v } => if self.ch.job.physical == *physical { ctx.fs.dmg_bonus += v },
            B::SpecialDamageBoost { v } => if self.stype(ctx) == SkillType::Special { ctx.fs.skill_element_bonus += v },
            B::EliteStrike { v } => if self.target_is_elite() { ctx.fs.dmg_bonus += v },
            B::KiwamiHpWave { amount, .. } => {
                let uptime = self.cc().hp_wave_uptime;
                if uptime != 0.0 && *amount != 0.0 && !self.st.hp_wave_measuring
                    && (uptime >= 1.0 || self.count_active(self.cc().c.hp_wave_stack) == 0.0) {
                    match self.st.hp_wave_target {
                        None => ctx.fs.highest_primary_rate_bonus += amount * uptime,
                        Some(t) => ctx.primary_additions.push((t, *amount * uptime)),
                    }
                }
            }
            B::SixthSenseX1 { .. } => {
                if self.sname(ctx) == n.eruption {
                    let before = ctx.fs.crit;
                    ctx.fs.crit = pmax(before, 1.0);
                    ctx.fs.lucky_crit -= ctx.fs.crit - before; // 幸運の一撃の会心率は変えない
                }
            }
            B::SixthSenseX4 { final_dmg, .. } => {
                if self.sname(ctx) == n.eruption && self.count_active(self.cc().c.gear_buff) != 0.0 {
                    // 熱き戦意の最終ダメージと足し合わず、別に掛かる（SixthSenseX4 の docstring）
                    ctx.fs.damage_multiplier *= 1.0 + final_dmg;
                }
            }
            B::SixthSenseX6 { up } => if self.count_active(self.cc().c.ignition_buff) != 0.0 { ctx.fs.crimson_gauge_up += up },
            B::SixthSenseX7 { per, max } => {
                if self.sname(ctx) != n.flame_spin { return; }
                let extra = self.alive_targets(ctx.skill, ctx.attack.as_ref()) - 1.0;
                if extra > 0.0 { ctx.fs.skill_dmg_bonus += pmin(*max, per * extra); }
            }
            B::SingularityX1 { v } => if self.name_starts_with(self.sname(ctx), "wrath_axe") { ctx.fs.dmg_genmou += v },
            B::SingularityX4 { v } => if self.sname(ctx) == n.burning_rush { ctx.fs.dmg_genmou += v },
            B::RefinementFlourish { rate } => {
                ctx.fs.atk_refinement *= 1.0 + rate;
                ctx.fs.matk_refinement *= 1.0 + rate;
            }
            B::ImprintSkill { prefix, value } => {
                let name = self.sname(ctx);
                let matched = match prefix {
                    None => name == NO_NAME,
                    Some(p) => self.name_starts_with(name, p),
                };
                if matched { ctx.fs.dmg_genmou += value; }
            }
            B::Weaken { v } => if self.time < self.st.weaken { ctx.fs.dmg_genmou += v },
            B::ImagineManifestCore => self.manifest_final(ctx),
            B::Inspiration => self.inspiration_final(ctx),
            B::MeritMarksCore => self.merit_final(ctx),
            B::StackingBurstCore => self.stacking_final(ctx),
            B::ElementSymphonyCore => self.symphony_final(ctx),
            B::GenmuTwoPiece { max, below } => {
                if self.sname(ctx) != n.burning_cross { return; }
                let bonus = match &self.target {
                    None => *max,
                    Some(t) => { let full_at = 1.0 - below; max * pmin(t.lost_ratio() / full_at, 1.0) }
                };
                ctx.fs.equipment_final_dmg_bonus += bonus;
            }
            B::SkillFinal { names, field, amount } => {
                if names.contains(&self.sname(ctx)) { *ctx.fs.field_mut(*field) += amount; }
            }
            B::FinalRateBonus { field, amount } => *ctx.fs.field_mut(*field) += amount,
            B::AmpBonus { physical, amount, cond } => {
                if self.ch.job.physical != *physical { return; }
                let ok = match cond {
                    AmpCond::Always => true,
                    AmpCond::SkillType(t) => self.stype(ctx) == *t,
                    AmpCond::Channel => self.skills[ctx.skill].d.channel,
                    AmpCond::BuffActive(b) => *b != u32::MAX && self.count_active(*b) > 0.0,
                };
                if !ok { return; }
                if *physical { ctx.fs.physical_amp += amount; } else { ctx.fs.magic_amp += amount; }
            }
            B::LuckyAmpBonus { physical, amount } => if self.ch.job.physical == *physical { ctx.fs.lucky_amp += amount },
            B::UnityPower { up } => ctx.fs.damage_multiplier *= 1.0 + up,
            B::VerdantOracle { rate } => {
                ctx.fs.crit += rate;
                ctx.fs.luck += rate;
                ctx.fs.versatility += rate;
            }
            _ => self.fx_final(m, ctx),
        }
    }

    fn ts(&self) -> &TsConsts { &self.cc().ts }

    fn hp_above_target(&self) -> bool {
        let Some(t) = &self.target else { return true };
        if !self.resources_registered { return true; }
        let hp = self.resources[self.cc().r_hp];
        hp.current / hp.maximum > t.ratio()
    }

    fn ts_final(&self, ctx: &mut Ctx) {
        let ts = *self.ts();
        let stype = self.stype(ctx);
        let strength = ctx.ws.strength;
        if stype == SkillType::Mastery && strength >= ts.mastery_damage_strength {
            ctx.fs.skill_dmg_bonus += ts.mastery_damage_up;
        }
        let souls = self.resource_amount(self.cc().r_frame_soul);
        if self.hp_above_target() {
            let mut advantage = ts.hp_advantage_damage;
            let at_cast = self.st.souls_at_cast.get(&self.sname(ctx)).copied().unwrap_or(0.0);
            if souls != 0.0 || at_cast != 0.0 { advantage *= 1.0 + ts.hp_advantage_soul_boost; }
            ctx.fs.dmg_bonus += advantage;
        }
        if souls == 0.0 { return; }
        if stype == SkillType::Mastery {
            let per = if strength >= ts.soul_boost_strength { ts.soul_attack_speed_boosted } else { ts.soul_attack_speed };
            ctx.fs.attack_speed += per * souls;
        }
    }

    fn ts_settled(&self, ctx: &mut Ctx) {
        let souls = self.resource_amount(self.cc().r_frame_soul);
        if souls == 0.0 { return; }
        let ts = *self.ts();
        if ctx.fs.luck >= ctx.fs.crit {
            ctx.fs.dmg_luck += ts.soul_dmg_luck * souls;
        } else {
            ctx.fs.dmg_crit += ts.soul_dmg_crit * souls;
        }
    }

    pub fn ts_adjust(&self, ctx: &Ctx, bonuses: &mut [f64], indices: &[usize]) {
        if self.skills[ctx.skill].d.by_summon { return; }
        let sp_cls = self.cc().c.special_hit_stack;
        let stacks: Vec<(Option<usize>, f64)> = self.actives.iter().filter_map(|&a| {
            let m = &self.mods[self.active_pool[a].modifier];
            if !self.is_a(m.cls, sp_cls) { return None; }
            match m.beh { B::SpecialHitStack { target } => Some((target, m.stacks)), _ => None }
        }).collect();
        if stacks.is_empty() || stacks.iter().all(|s| s.0.is_none()) { return; }
        let Some(target) = &self.target else { return };
        let sc = self.cc().special;
        let bonus = |index: usize| {
            let up = sc.damage_up_at(target.ratio_of(index));
            let mut total = 0.0;
            let mut first = true;
            for s in &stacks {
                if s.0.is_none() || s.0 == Some(index) {
                    total = if first { 0.0 + s.1 } else { total + s.1 };
                    first = false;
                }
            }
            up * total
        };
        let lead = bonus(target.alive_indices()[0]);
        for (position, &index) in indices.iter().enumerate() {
            bonuses[position] += bonus(index) - lead;
        }
    }

    /// `KiwamiDamageAmp.adjust_target_bonuses`
    pub fn damage_amp_adjust(&self, bonuses: &mut [f64], indices: &[usize]) {
        let stacks: Vec<(usize, f64)> = self.actives.iter().filter_map(|&a| {
            let m = &self.mods[self.active_pool[a].modifier];
            match m.beh { B::DamageAmpStack { amount, target: Some(i) } => Some((i, amount * m.stacks)), _ => None }
        }).collect();
        if stacks.is_empty() { return; }
        let Some(target) = &self.target else { return };
        let get = |index: usize| stacks.iter().find(|s| s.0 == index).map_or(0.0, |s| s.1);
        let lead = get(target.alive_indices()[0]);
        for (position, &index) in indices.iter().enumerate() { bonuses[position] += get(index) - lead; }
    }

    // ---------------------------------------------------------------- modify_active_raw / final
    pub fn active_raw_hook(&self, m: usize, ctx: &mut Ctx) {
        let entry = &self.mods[m];
        match &entry.beh {
            B::StarfireStack { atk } => ctx.ws.atk_fire_element += atk * entry.stacks,
            B::IgnitionBuff { crit_raw, .. } => {
                ctx.ws.crit_raw += crit_raw;
                ctx.ws.frame_energy_up += self.cc().ignition_frame_energy_up;
            }
            B::IgnitionLead => ctx.ws.frame_energy_up += self.cc().ignition_frame_energy_up,
            B::GearBuff { fast_raw, fast, .. } => {
                ctx.ws.fast_raw += fast_raw;
                ctx.ws.fast_bonus += fast;
            }
            B::ImagineBuff { imagine, strength, counts, .. } => self.apply_active(*imagine, ctx, *strength, true, *counts),
            B::GoblinBuff { imagine, strength } => self.goblin_buff(*imagine, *strength, entry.cls, ctx, true),
            B::AllyMainBuff { amount } => self.ally_main_stat(ctx, *amount),
            B::AllyMasteryBuff { amount } => ctx.ws.mastery_bonus += amount,
            _ => self.fx_active_raw(m, ctx),
        }
    }

    pub fn active_final_hook(&self, m: usize, ctx: &mut Ctx) {
        let entry = &self.mods[m];
        let n = self.cc().n;
        match &entry.beh {
            B::SpecialHitStack { target } => {
                if self.skills[ctx.skill].d.by_summon { return; }
                if let Some(index) = target {
                    if let Some(t) = &self.target {
                        let lead = if t.alive_count() > 0 { t.alive_indices()[0] } else { 0 };
                        if *index != lead { return; }
                    }
                }
                let sc = self.cc().special;
                let enhancement = match &self.target { None => sc.max, Some(t) => sc.enhancement_at(t.ratio()) };
                ctx.fs.dmg_bonus += sc.base * (1.0 + enhancement) * entry.stacks;
            }
            B::RagingFlameEdge1Stack { crit } => ctx.fs.crit_up += crit * entry.stacks,
            B::EndingFlameBuff { v } => ctx.fs.fire_element_bonus += v,
            B::CrossRushBuff { up } => if self.sname(ctx) == n.burning_rush || matches!(self.skills[ctx.skill].beh, SBeh::FinalStrike { .. }) { ctx.fs.skill_dmg_bonus += up },
            B::IgnitionBuff { crit, .. } => ctx.fs.crit += crit,
            B::GearBuff { recast_speed, .. } => {
                let st = self.stype(ctx);
                if !matches!(st, SkillType::None | SkillType::Imagine | SkillType::Other) || self.is_other_not_role(ctx) {
                    ctx.fs.recast_speed += recast_speed;
                }
            }
            B::VortexBuff => if self.stype(ctx) == SkillType::Mastery { ctx.fs.recast_speed += self.cc().vortex_recast_speed },
            B::ImagineBuff { imagine, strength, counts, .. } => self.apply_active(*imagine, ctx, *strength, false, *counts),
            B::GoblinBuff { imagine, strength } => self.goblin_buff(*imagine, *strength, entry.cls, ctx, false),
            B::LoloraBase { imagine, strength } => self.lolora_base_final(*imagine, *strength, ctx),
            B::DamageAmpStack { amount, target } => {
                if let (Some(index), Some(t)) = (target, &self.target) {
                    let lead = if t.alive_count() > 0 { t.alive_indices()[0] } else { 0 };
                    if *index != lead { return; }
                }
                ctx.fs.dmg_bonus += amount * entry.stacks;
            }
            B::HpWaveStack { amount, target } => ctx.primary_additions.push((*target, *amount)),
            B::LingeringBuff => if self.stype(ctx) == SkillType::Mastery { ctx.fs.dmg_genmou += self.cc().lingering.1 },
            B::GaleBuff => ctx.fs.dmg_genmou += self.cc().gale.1,
            B::SpecialistBuff { count } => {
                if self.stype(ctx) == SkillType::Mastery {
                    let (_, final_dmg, per_arrow) = self.cc().specialist;
                    add_final_dmg(&mut ctx.fs, final_dmg + per_arrow * count);
                }
            }
            B::ErosionBuff => ctx.fs.dmg_genmou += self.cc().pat.erosion.1,
            B::BurstBuff { marks } => self.burst_buff_final(ctx, *marks),
            _ => self.fx_active_final(m, ctx),
        }
    }

    /// `skill_type not in (None, "imagine", "role")` の "Other"（role 以外の未知の種別）
    fn is_other_not_role(&self, ctx: &Ctx) -> bool {
        self.stype(ctx) == SkillType::Other && !self.skills[ctx.skill].props.s("skill_type").map_or(false, |s| s == "role")
    }

    // ---------------------------------------------------------------- on_hit
    pub fn hit_hook(&mut self, m: usize, ctx: &Ctx, result: &AttackResult) {
        let n = self.cc().n;
        let name = self.sname(ctx);
        match self.mods[m].beh.clone() {
            B::CrimsonGaugeConversion => {
                if self.st.boiling { return; }
                if self.gauge_is_full() {
                    if !self.cc().has_crimson_resolve { self.start_boiling(); }
                    return;
                }
                let f = &ctx.fs;
                let rate = f.crimson_gauge_rate * (1.0 + f.crimson_gauge_up) * (1.0 + f.crimson_gauge_final_up);
                if rate <= 0.0 { return; }
                let damage = if self.skills[ctx.skill].d.separate_target_hits { result.damage } else { result.primary_damage() };
                // イゴレウスの会心率→会心ダメージの変換で増えた分は数えない（`CrimsonGaugeConversion._without_crit_conversion`）。
                // Rust はいつも期待値モードなので、会心率で重み付けした割合
                let mut keep = 1.0;
                let delta = f.crit_excess_dmg_crit;
                let d = &self.skills[ctx.skill].d;
                if delta != 0.0 && self.skills[ctx.skill].flat_damage.is_none() && (d.always_crit || d.can_crit) {
                    let crit = if d.always_crit { 1.0 } else { pmin(pmax(f.crit, 0.0), 1.0) };
                    let whole = 1.0 - crit + crit * (1.0 + f.dmg_crit);
                    keep = (whole - crit * delta) / whole;
                }
                let r = self.cc().r_crimson_gauge;
                self.gain_resource(r, damage * rate * keep);
            }
            B::TwinStrikerPassive => {
                let stype = self.stype(ctx);
                if stype == SkillType::Basic || stype == SkillType::Special {
                    let r = self.cc().r_frame_soul;
                    self.gain_resource(r, 1.0);
                }
                if stype != SkillType::Special { return; }
                let ts = *self.ts();
                let cls = self.cc().c.special_hit_stack;
                let hooks = H_AFINAL;
                let no_damages = match &result.target_damages { None => true, Some(d) => d.is_empty() };
                if self.target.is_none() || no_damages {
                    self.add_stacks(cls, |e| matches!(e.beh, B::SpecialHitStack { target: None }),
                                    |k| ModEntry { beh: B::SpecialHitStack { target: None }, cls, hooks, affects_recast_speed: false, stacks: k },
                                    1.0, ts.special_stack_cap, ts.special_stack_duration);
                    return;
                }
                let indices: Vec<usize> = match &result.target_indices {
                    Some(ix) if !ix.is_empty() => ix.clone(),
                    _ => {
                        let t = self.target.as_ref().unwrap();
                        let len = result.target_damages.as_ref().unwrap().len();
                        t.alive_indices().into_iter().take(len).collect()
                    }
                };
                for index in indices {
                    self.add_stacks(cls, |e| matches!(e.beh, B::SpecialHitStack { target: Some(i) } if i == index),
                                    |k| ModEntry { beh: B::SpecialHitStack { target: Some(index) }, cls, hooks, affects_recast_speed: false, stacks: k },
                                    1.0, ts.special_stack_cap, ts.special_stack_duration);
                }
            }
            B::BurningCharge { chance } => {
                if name != n.blaze_axe { return; }
                let Some(cross) = self.ch.equipped_skill(n.burning_cross) else { return };
                let reached = self.alive_targets(ctx.skill, ctx.attack.as_ref()) as usize;
                if self.accumulate {
                    self.st.burning_charge += chance * reached as f64;
                } else {
                    let stream = self.stream_slot(0, "crimson_burning_charge");
                    let mut hits = 0i64;
                    for _ in 0..reached { if self.random_at(stream) < chance { hits += 1; } }
                    self.st.burning_charge += hits as f64;
                }
                while self.st.burning_charge >= 1.0 {
                    self.st.burning_charge -= 1.0;
                    self.grant_charge(cross);
                    self.st.free_burning_cross = true;
                }
            }
            B::FlameSecretArt { hits: per_hits, ext, max_ext, .. } => {
                if name != n.burning_rush { return; }
                let ib = self.cc().c.ignition_buff;
                let weight = self.skills[ctx.skill].damage_weight;
                let found = self.actives.iter().copied().find(|&a| self.is_a(self.mods[self.active_pool[a].modifier].cls, ib));
                let Some(a) = found else { return };
                let bm = self.active_pool[a].modifier;
                let (mut hits, extended) = match self.mods[bm].beh { B::IgnitionBuff { rush_hits, extended, .. } => (rush_hits, extended), _ => (0.0, 0.0) };
                hits += weight;
                let mut added = 0.0;
                while hits >= per_hits && extended + added < max_ext - 1e-9 {
                    hits -= per_hits;
                    added += ext;
                }
                if let B::IgnitionBuff { rush_hits, .. } = &mut self.mods[bm].beh { *rush_hits = hits; }
                if added != 0.0 {
                    if let B::IgnitionBuff { extended: e, .. } = &mut self.mods[bm].beh { *e = extended + added; }
                    let remaining = self.active_pool[a].expire_time - self.time;
                    self.refresh_existing(bm, remaining + added);
                }
            }
            B::FlameChain { per, cap } => {
                if name != n.burning_rush { return; }
                self.st.flame_chain = pmin(cap, self.st.flame_chain + per);
            }
            B::EruptionFlameDance { base } => {
                if name != n.burning_rush { return; }
                let scale = base + ctx.fs.crit;
                let attack = ctx.attack.unwrap();
                let ratio = attack.ratio * scale;
                if ratio <= 0.0 { return; }
                let chances = self.eruption_chances();
                self.trigger_eruptions_with(ctx, ratio, attack.fixed, chances, 3, "crimson_eruption");
            }
            B::FlameFlash { threshold } => {
                if name != n.burning_rush { return; }
                // 期待値の1本道では会心率をそのまま積む（`FlameFlash.on_hit`）
                let crits = if self.accumulate { pmin(pmax(ctx.fs.crit, 0.0), 1.0) }
                    else if result.critical { 1.0 } else { return };
                self.st.flash_crits += crits;
                self.st.flame_flash += crits;
                if self.st.flame_flash >= threshold - 1e-9 {
                    self.st.flame_flash -= threshold;
                    self.st.flash_ready = true;
                }
            }
            B::CrossRush { duration, .. } => {
                // クロスの1ヒット目（HP吸収のバフと同じ）
                if name != n.burning_cross || ctx.attack.map(|a| a.tag) != Some(TAG_ATTACKS) { return; }
                let cls = self.cc().c.cross_rush_buff;
                let up = self.cc().cross_rush_up;
                let e = self.buff(B::CrossRushBuff { up }, cls, H_AFINAL);
                self.refresh_buff(e, duration);
            }
            B::FlameDanceUltimate { base, divisor, stacks } => {
                if name != n.burning_rush { return; }
                let chance = pmin(1.0, base + ctx.fs.fast / divisor);
                let gain = self.cc().bloodline_gain;
                let roll = if self.accumulate { chance }
                    else if self.random_slot(1, "crimson_flame_bloodline") < chance { 1.0 } else { 0.0 };
                self.st.bloodline += gain * roll;
                while self.st.bloodline >= stacks {
                    self.st.bloodline -= stacks;
                    let fs = self.spawn(self.cc().c.flame_spin);
                    self.trigger_skill(fs, 0.0);
                }
            }
            B::Starfire { duration, cap } => {
                if self.stype(ctx) != SkillType::Mastery { return; }
                let cls = self.cc().c.starfire_stack;
                let atk = self.cc().starfire_atk;
                self.add_stacks(cls, |_| true,
                                |k| ModEntry { beh: B::StarfireStack { atk }, cls, hooks: H_ARAW, affects_recast_speed: false, stacks: k },
                                1.0, cap, duration);
            }
            B::Lifesteal { rate } => {
                let r = self.cc().r_hp;
                self.gain_resource(r, result.damage * rate);
            }
            B::KiwamiDamageAmp { amount, chance, duration, cap } => {
                if amount == 0.0 { return; }
                let p = chance * self.skills[ctx.skill].damage_weight;
                let cls = self.cc().c.damage_amp_stack;
                let targets: Vec<Option<usize>> = match (&result.target_damages, &result.target_indices) {
                    (Some(_), Some(ix)) => ix.iter().map(|&i| Some(i)).collect(),
                    _ => vec![None],
                };
                for target in targets {
                    let count = if p <= 0.0 { 0.0 }
                        else if self.accumulate {
                            match target {
                                None => self.take_progress("_kiwami_damage_amp", p, 1.0) as f64,
                                Some(i) => self.take_progress(&format!("_kiwami_damage_amp_{i}"), p, 1.0) as f64,
                            }
                        }
                        else if self.random_slot(2, "_kiwami_damage_amp") < p { 1.0 } else { 0.0 };
                    self.add_stacks(cls, |e| matches!(e.beh, B::DamageAmpStack { target: t, .. } if t == target),
                                    |k| ModEntry { beh: B::DamageAmpStack { amount, target }, cls, hooks: H_AFINAL, affects_recast_speed: false, stacks: k },
                                    count, cap, duration);
                }
            }
            B::BattleWillCore => self.battle_will_hit(ctx),
            B::ImagineBuff { imagine, .. } => {
                if let SBeh::Imagine(d) = &self.skills[imagine].beh {
                    if let super::imagine::ImagineKind::RagingGold { lightning } = d.kind { self.raging_gold_hit(imagine, ctx.skill, lightning); }
                }
            }
            B::IllusionCollapseCore => {
                if !matches!(self.skills[ctx.skill].beh, SBeh::IllusionImpact) { self.illusion_hit(); }
            }
            B::ImagineManifestCore => self.manifest_hit(ctx),
            B::StackingBurstCore => self.stacking_hit(ctx),
            B::ElementSymphonyCore => self.symphony_hit(),
            B::KiwamiHpWave { amount, duration } => self.hp_wave_retarget(amount, duration),
            _ => self.fx_hit(m, ctx, result),
        }
    }

    pub fn class_f(&self, cls: u32, key: &str) -> f64 {
        self.ch.classes.info.get(&cls).map(|i| i.props.f(key)).unwrap_or_else(|| panic!("class props: {key}"))
    }

    /// `BuffManager.refresh(buff, duration)` で、付いているバフのインスタンスをそのまま付け直す
    pub fn refresh_existing(&mut self, m: usize, duration: f64) {
        let cls = self.mods[m].cls;
        let same: Vec<usize> = self.actives.iter().copied()
            .filter(|&a| self.mods[self.active_pool[a].modifier].cls == cls).collect();
        for a in same { self.remove_buff(a); }
        self.add_buff_mod(m, duration);
    }

    pub fn eruption_chances(&self) -> [f64; 3] {
        let base = [0.20, 0.10, 0.05];
        let mut bonus = 0.0;
        for &f in &self.cc().eruption_bonus_factors {
            if let B::SixthSenseX4 { stage_bonus, .. } = self.mods[f].beh {
                bonus += if self.count_active(self.cc().c.gear_buff) != 0.0 { stage_bonus } else { 0.0 };
            }
        }
        if bonus == 0.0 { return base; }
        [base[0] + bonus, base[1] + bonus, base[2] + bonus]
    }

    /// `trigger_eruptions(simulator, context, ratio, fixed, chances, rng_key)`（`slot` は乱数の流れの番号を覚えておく場所）
    pub fn trigger_eruptions_with(&mut self, ctx: &Ctx, ratio: f64, fixed: f64, chances: [f64; 3], slot: usize, key: &str) {
        let struck: Vec<Option<usize>> = match &self.target {
            Some(t) => t.struck_indices(&self.skills[ctx.skill], ctx.attack.as_ref()).into_iter().map(Some).collect(),
            None => vec![None],
        };
        if struck.is_empty() { return; }
        // `capped_stage_chances`: 合計が1を超えるときは比例で縮める
        let total = chances[0] + chances[1] + chances[2];
        let chances = if total <= 1.0 { chances } else { [chances[0] / total, chances[1] / total, chances[2] / total] };
        if self.accumulate {
            // 期待値の1本道: 抽選せず、期待段数を damage_weight に載せた1発を当たった全員に当てる
            let cls = self.cc().c.eruption;
            let e = self.spawn(cls);
            let mut d = (*self.skills[e].d).clone();
            d.attacks = vec![Attack { ratio, fixed, delay: 0.0, at: None, max_targets: None, tag: 0 }];
            d.max_targets = Some(struck.len());
            self.skills[e].d = Rc::new(d);
            let mut weight = 0.0;
            for (i, c) in chances.iter().enumerate() {
                let x = (i + 1) as f64 * c;
                weight = if i == 0 { 0.0 + x } else { weight + x };
            }
            self.skills[e].damage_weight = weight;
            if self.target.is_some() {
                self.skills[e].target_indices = Some(Rc::new(struck.into_iter().map(|i| i.unwrap()).collect()));
            }
            self.trigger_skill(e, 0.0);
            return;
        }
        let stream = self.stream_slot(slot, key);
        let mut groups: Vec<(usize, Vec<Option<usize>>)> = Vec::new();
        for index in struck {
            let roll = self.random_at(stream);
            let mut threshold = 0.0;
            let mut count = 0;
            for c in (1..=3).rev() {
                threshold += chances[c - 1];
                if roll < threshold { count = c; break; }
            }
            if count != 0 {
                match groups.iter_mut().find(|g| g.0 == count) {
                    Some(g) => g.1.push(index),
                    None => groups.push((count, vec![index])),
                }
            }
        }
        groups.sort_by_key(|g| g.0);
        let cls = self.cc().c.eruption;
        for (count, indices) in groups {
            let e = self.spawn(cls);
            let attack = Attack { ratio, fixed, delay: 0.0, at: None, max_targets: None, tag: 0 };
            let mut d = (*self.skills[e].d).clone();
            d.attacks = (0..count).map(|i| Attack { tag: i as u32, ..attack }).collect();
            d.max_targets = Some(indices.len());
            self.skills[e].d = Rc::new(d);
            if self.target.is_some() {
                self.skills[e].target_indices = Some(Rc::new(indices.into_iter().map(|i| i.unwrap()).collect()));
            }
            self.trigger_skill(e, 0.0);
        }
    }

    // ---------------------------------------------------------------- on_cast
    pub fn cast_hook(&mut self, m: usize, skill: usize) {
        let n = self.cc().n;
        let name = self.skills[skill].d.name;
        let stype = self.skills[skill].d.stype;
        match self.mods[m].beh.clone() {
            B::TwinStrikerPassive => {
                let souls = self.resource_amount(self.cc().r_frame_soul);
                self.st.souls_at_cast.insert(name, souls);
            }
            B::EndingFlame { duration } => {
                if stype != SkillType::Ultimate { return; }
                let cls = self.cc().c.ending_flame_buff;
                let v = self.cc().ending_flame_v;
                let e = self.buff(B::EndingFlameBuff { v }, cls, H_AFINAL);
                self.add_buff(e, duration);
            }
            B::FallingFlameDanceFirst { uses } => {
                if name != n.lava_impact { return; }
                self.st.lava_uses = pmin(self.st.lava_uses + 1.0, uses);
            }
            B::CrimsonResolve { .. } => {
                if stype == SkillType::Ultimate && self.gauge_is_full() { self.start_boiling(); }
            }
            B::InfernoMastery { souls, .. } => {
                if name != n.ignition { return; }
                let r = self.cc().r_frame_soul;
                self.gain_resource(r, souls);
            }
            B::FlameChain { .. } => {
                if name == n.burning_rush { self.st.flame_chain = 0.0; return; }
                if !self.is_combo(name) { return; }
                let v = self.st.flame_chain;
                self.st.flame_chain_applied.insert(name, v);
                self.st.flame_chain = 0.0;
            }
            B::FallenFlameFate { max, .. } => {
                if !self.is_combo(name) { return; }
                let souls = self.resource_amount(self.cc().r_frame_soul);
                let used = pmin(max, souls.trunc());
                if used != 0.0 && !(self.ignition_active() && self.cc().has_inferno_mastery) {
                    let r = self.cc().r_frame_soul;
                    self.spend_resource(r, used);
                }
                self.st.fallen_fate.insert(name, used);
            }
            B::FlameFlash { .. } => if name == n.burning_rush { self.st.flash_crits = 0.0 },
            B::SixthSenseX7 { .. } => {
                if name == n.burning_cross {
                    let fs = self.spawn(self.cc().c.flame_spin);
                    self.trigger_skill(fs, 0.0);
                }
            }
            B::SixthSenseX8 { spins, reduction } => {
                if !matches!(self.skills[skill].beh, SBeh::FlameSpin { .. }) { return; }
                self.st.sixth_x8 += 1.0;
                if self.st.sixth_x8 < spins { return; }
                self.st.sixth_x8 -= spins;
                if let Some(u) = self.ch.equipped_skill(n.vortex_impact) { self.recast_reduce(u, reduction); }
            }
            B::DreamArrowRainCore { icd, max, reset, special } => self.dream_arrow_rain(skill, icd, max, reset, special),
            B::ImagineManifestCore => self.manifest_cast(skill),
            B::ElementSymphonyCore => self.symphony_cast(skill),
            B::KiwamiHpWave { amount, duration } => self.hp_wave_retarget(amount, duration),
            _ => self.fx_cast(m, skill),
        }
    }

    fn dream_arrow_rain(&mut self, skill: usize, icd: f64, max: f64, reset: f64, special: f64) {
        let now = self.time;
        let mut state = self.st.rain.unwrap_or(RainState { count: 1.0, ready_time: 0.0, last_summon: None });
        let cc = self.cc();
        let stype = self.skills[skill].d.stype;
        if stype == SkillType::Special {
            let reduction = if cc.node_raid { cc.raid_special } else { special };
            state.ready_time = pmax(state.ready_time - reduction, now);
            self.st.rain = Some(state);
            return;
        }
        let d = &self.skills[skill].d;
        let damage_mastery = (stype == SkillType::Mastery || d.used_as_mastery) && (!d.attacks.is_empty() || !d.channel_attacks.is_empty());
        if !damage_mastery || now + 1e-9 < state.ready_time {
            self.st.rain = Some(state);
            return;
        }
        if let Some(last) = state.last_summon { if now - last > reset { state.count = 1.0; } }
        let volley = cc.node_volley;
        let count = state.count * if volley { cc.volley_mult } else { 1.0 };
        let (lingering, gale, specialist, chasing) = (cc.node_lingering, cc.node_gale, cc.node_specialist, cc.node_chasing);
        let (ling_dur, gale_dur, spec_dur) = (cc.lingering.0, cc.gale.0, cc.specialist.0);
        let chasing_extra = cc.chasing_extra;
        let volley_icd = cc.volley_icd;
        let can_crit = !cc.node_mastery;
        let ratio = cc.dream_arrow_ratio;
        let (first, interval) = (cc.dream_arrow_first, cc.dream_arrow_interval);
        let s = self.spawn(cc.c.dream_arrow);
        let mut data = (*self.skills[s].d).clone();
        data.attacks = (0..count as usize).map(|i| Attack { ratio, fixed: 0.0, delay: first + interval * i as f64, at: None, max_targets: None, tag: i as u32 }).collect();
        data.can_crit = can_crit;
        self.skills[s].d = Rc::new(data);
        self.trigger_skill(s, 0.0);
        let c = self.cc().c;
        if lingering { let e = self.buff(B::LingeringBuff, c.lingering_buff, H_AFINAL); self.refresh_buff(e, ling_dur); }
        if gale { let e = self.buff(B::GaleBuff, c.gale_buff, H_AFINAL); self.refresh_buff(e, gale_dur); }
        if specialist { let e = self.buff(B::SpecialistBuff { count }, c.specialist_buff, H_AFINAL); self.refresh_buff(e, spec_dur); }
        let maximum = max + if chasing { chasing_extra } else { 0.0 };
        state.count = pmin(state.count + 1.0, maximum);
        state.ready_time = now + if volley { volley_icd } else { icd };
        state.last_summon = Some(now);
        self.st.rain = Some(state);
    }

    // ---------------------------------------------------------------- on_resource_gain / spend
    pub fn gain_hook(&mut self, m: usize, res: usize, gained: f64) {
        let cc = self.cc();
        match self.mods[m].beh.clone() {
            B::TwinStrikerPassive => {
                if res != cc.r_frame_energy || gained <= 0.0 { return; }
                let step = cc.ts.frame_energy_per_soul;
                let souls = progress_take(&mut self.st.frame_energy_souls, gained, step);
                if souls != 0 {
                    let r = self.cc().r_frame_soul;
                    self.gain_resource(r, souls as f64);
                }
            }
            B::FlameSecretArt { fraction, base, max_red, .. } => {
                if res != cc.r_crimson_gauge || gained <= 0.0 { return; }
                let maximum = self.resources[res].maximum;
                if progress_take(&mut self.st.secret_art, gained, maximum * fraction) == 0 { return; }
                self.st.secret_art = 0.0;
                let Some(target) = self.ch.equipped_skill(self.cc().n.ignition) else { return };
                let reduction = pmin(max_red, base + self.final_stat(target).fast);
                self.recast_reduce(target, reduction);
            }
            B::KiwamiHpWave { amount, duration } => {
                if res == cc.r_hp && gained > 0.0 { self.hp_wave_refresh(amount, duration); }
            }
            _ => {}
        }
    }

    pub fn spend_hook(&mut self, m: usize, res: usize, spent: f64) {
        let cc = self.cc();
        match self.mods[m].beh.clone() {
            B::RagingFlameEdge1 { loss, duration, cap } => {
                if res != cc.r_hp || spent <= 0.0 { return; }
                let step = if self.resources_registered { self.resources[cc.r_hp].maximum * loss } else { 0.0 };
                let count = progress_take(&mut self.st.rage1, spent, step);
                let cls = self.cc().c.rage1_stack;
                let crit = self.cc().rage1_crit;
                self.add_stacks(cls, |_| true,
                                |k| ModEntry { beh: B::RagingFlameEdge1Stack { crit }, cls, hooks: H_AFINAL, affects_recast_speed: false, stacks: k },
                                count as f64, cap, duration);
            }
            B::KiwamiHpWave { amount, duration } => {
                if res == cc.r_hp && spent > 0.0 { self.hp_wave_refresh(amount, duration); }
            }
            _ => {}
        }
    }

    fn hp_wave_refresh(&mut self, amount: f64, duration: f64) {
        if self.cc().hp_wave_uptime >= 1.0 || amount == 0.0 { return; }
        let cls = self.cc().c.hp_wave_stack;
        if self.count_active(cls) != 0.0 { return; }
        let target = self.hp_wave_measure();
        let e = self.buff(B::HpWaveStack { amount, target }, cls, H_AFINAL);
        self.add_buff(e, duration);
    }

    /// `battle_helpers.primary_rates`（2つめは `crit_up`）
    pub fn primary_rates(&self) -> ([f64; 5], f64) {
        let f = self.final_stat(0);
        ([f.crit, f.fast, f.luck, f.mastery, f.versatility], f.crit_up)
    }

    /// `KiwamiHpWave._retarget`
    fn hp_wave_retarget(&mut self, amount: f64, duration: f64) {
        let uptime = self.cc().hp_wave_uptime;
        if uptime == 0.0 || amount == 0.0 { return; }
        if self.st.hp_wave_target.is_some() && self.time < self.st.hp_wave_until { return; }
        if uptime < 1.0 && self.count_active(self.cc().c.hp_wave_stack) != 0.0 { return; }
        self.st.hp_wave_target = Some(self.hp_wave_measure());
        self.st.hp_wave_until = self.time + duration;
    }

    /// `KiwamiHpWave._measure`
    fn hp_wave_measure(&mut self) -> u8 {
        self.st.hp_wave_measuring = true;
        let rates = self.primary_rates().0;
        self.st.hp_wave_measuring = false;
        highest_rate(&rates)
    }

    pub fn battle_start_hook(&mut self, m: usize) {
        if let B::BattleWillCore = self.mods[m].beh { self.battle_will_start(); return; }
        if let B::CrossRush { bonus, .. } = self.mods[m].beh {
            if let Some(cross) = self.ch.equipped_skill(self.cc().n.burning_cross) { self.set_max_charge_bonus(cross, bonus); }
        }
    }

    pub fn kill_hook(&mut self, m: usize, ctx: &Ctx) {
        if let B::SpiritFireHarvest { fe } = self.mods[m].beh { self.gain_frame_energy(fe, ctx.skill); }
    }

    // ---------------------------------------------------------------- 熱き戦意
    pub fn start_boiling(&mut self) {
        if self.st.boiling { return; }
        self.st.boiling = true;
        let tick = self.ts().boiling_tick;
        self.schedule_periodic(tick, Periodic::BoilingDrain, None);
        let seconds_base = self.cc().s4_four_piece;
        if seconds_base != 0.0 {
            self.four_piece_extend(seconds_base);
        }
    }

    /// S4 のレイド装備の4部位: 付いているイグニッションのバフを延ばす（`S4CrimsonFourPiece._extend`）
    fn four_piece_extend(&mut self, seconds_base: f64) {
        let ib = self.cc().c.ignition_buff;
        let found = self.actives.iter().copied().find(|&a| self.mods[self.active_pool[a].modifier].cls == ib);
        if let Some(a) = found {
            let m = self.active_pool[a].modifier;
            let remaining = self.active_pool[a].expire_time - self.time;
            let seconds = seconds_base * (1.0 + self.final_stat(0).fast);
            self.refresh_existing(m, remaining + seconds);
        }
    }

    /// イグニッションのバフが付いたとき（`S4CrimsonFourPiece.on_ignition_buff`）
    pub fn four_piece_ignition_buff(&mut self) {
        let seconds_base = self.cc().s4_four_piece;
        if seconds_base != 0.0 && (self.st.boiling || self.st.ignition_in_boiling) { self.four_piece_extend(seconds_base); }
    }

    /// 熱き戦意が終わったとき（`S4CrimsonFourPiece.on_crimson_boiling_end`）
    fn four_piece_boiling_end(&mut self) {
        let seconds_base = self.cc().s4_four_piece;
        if seconds_base == 0.0 { return; }
        let Some(ignition) = self.ch.equipped_skill(self.cc().n.ignition) else { return };
        let seconds = seconds_base * (1.0 + self.final_stat(0).fast);
        self.recast_reduce(ignition, seconds);
    }

    pub fn boiling_drain(&mut self) -> bool {
        let r = self.cc().r_crimson_gauge;
        let drain = self.ts().boiling_drain;
        if self.resources[r].current > 0.0 {
            let amount = self.resources[r].maximum * drain;
            self.spend_resource(r, amount);
        }
        if self.resources[r].current <= 1e-9 || !self.battle_ongoing() {
            self.st.boiling = false;
            self.four_piece_boiling_end();
            return false;
        }
        true
    }
}

/// `battle_helpers.highest_rate`
pub fn highest_rate(rates: &[f64; 5]) -> u8 {
    let mut best = 0;
    for i in 1..5 { if rates[i] > rates[best] { best = i; } }
    best as u8
}
