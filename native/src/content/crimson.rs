//! スキルのフック（炎舞のスキル・ツインストライカー共通のスキル・追加発動）。イマジンは `imagine.rs`。

use super::*;

pub const TAG_COMBO: u32 = 2 << 24;

/// `attacks_for` の結果（たいていはクラスの攻撃をそのまま返すので、写さずに持つ）
pub enum Atks<'a> { Shared(Rc<SkillData>), Static(&'a [Attack]), Owned(Vec<Attack>) }

impl<'a> Atks<'a> {
    pub fn get(&self) -> &[Attack] {
        match self { Atks::Shared(d) => &d.attacks, Atks::Static(a) => a, Atks::Owned(v) => v }
    }
}
pub const TAG_SWING: u32 = 4 << 24;
pub const TAG_WRATH: u32 = 5 << 24;

/// スキルごとの数（クラスの属性）
#[derive(Clone, Debug, Default)]
pub struct SkillConsts {
    pub swing_stages: Vec<(f64, Vec<Attack>)>,
    pub swing_cancel_min_gap: f64,
    pub swing_frame_energy: f64,
    pub combo_attacks: Vec<Attack>,
    pub wrath_stage_attacks: Vec<Vec<Attack>>,
}

/// `FinalStat.add_final_dmg`（最終ダメージの効果どうしは掛け算）
pub fn add_final_dmg(f: &mut crate::fields::FinalStat, bonus: f64) {
    f.final_dmg_bonus = (1.0 + f.final_dmg_bonus) * (1.0 + bonus) - 1.0;
}

impl<'a> Sim<'a> {

    // ---------------------------------------------------------------- Modifier としてのフック
    pub fn skill_raw(&self, s: usize, ctx: &mut Ctx) {
        if let SBeh::Imagine(d) = &self.skills[s].beh { self.imagine_raw(s, d, ctx); }
    }

    pub fn skill_final(&self, s: usize, ctx: &mut Ctx) {
        match &self.skills[s].beh {
            SBeh::Imagine(d) => self.imagine_final(s, d, ctx),
            SBeh::FinalStrike { crits } => {
                if ctx.skill != s { return; }
                let (per, cap, capped, multiplier) = self.cc().final_strike;
                let mut bonus = per * crits * multiplier;
                if capped != 0.0 { bonus = pmin(cap, bonus); }
                add_final_dmg(&mut ctx.fs, bonus);
            }
            SBeh::FlameSpin { genmou } => {
                if ctx.skill == s { ctx.fs.dmg_genmou += genmou; }
            }
            _ => self.fx_skill_final(s, ctx),
        }
    }

    /// `modify_settled`（率が決まった後）
    pub fn skill_settled(&self, s: usize, ctx: &mut Ctx) {
        match &self.skills[s].beh {
            SBeh::Imagine(d) => self.imagine_settled(s, d, ctx),
            SBeh::DreamArrow => {
                let cc = self.cc();
                let stat = &mut ctx.fs;
                if cc.node_lucky {
                    stat.crit *= 2.0;
                    stat.dmg_crit += stat.crit;
                }
                if cc.node_mastery { stat.dmg_genmou += stat.mastery; }
                if cc.node_sharp { stat.defense_ignore += 1.0; }
            }
            SBeh::WillShock => if ctx.skill == s { self.will_shock_settled(ctx) },
            SBeh::IllusionImpact => if ctx.skill == s { self.illusion_impact_settled(ctx) },
            SBeh::MoonCurse { .. } => if ctx.skill == s {
                ctx.fs.dmg_crit = self.skills[s].props.fd("CRIT_DAMAGE", 0.5);
                ctx.fs.crit_excess_dmg_crit = 0.0;
            },
            _ => {}
        }
    }

    pub fn skill_on_hit(&mut self, s: usize, ctx: &Ctx, result: &AttackResult) {
        let own = ctx.skill == s;
        let tag = ctx.attack.map(|a| a.tag);
        match self.skills[s].beh.clone() {
            SBeh::BlazeAxe => {
                if !own { return; }
                let r = self.cc().r_hp;
                let heal = self.resources[r].maximum * self.skills[s].k.heal_rate;
                self.gain_resource(r, heal);
                let fe = self.skills[s].k.frame_energy;
                self.gain_frame_energy(fe, s);
            }
            SBeh::LavaImpact => {
                if own && tag == Some(TAG_ATTACKS) { self.create_flame_area(); }
            }
            SBeh::BurningCross => {
                if !own { return; }
                let r = self.cc().r_hp;
                let amount = result.damage * self.skills[s].k.hp_conversion;
                self.gain_resource(r, amount);
                if tag == Some(TAG_ATTACKS) {
                    let cls = self.cc().c.lifesteal;
                    let e = self.buff(Beh::Lifesteal { rate: self.skills[s].k.lifesteal }, cls, H_HIT);
                    let duration = self.skills[s].k.lifesteal_duration;
                    self.refresh_buff(e, duration);
                }
            }
            SBeh::CrimsonImpact => {
                if own && (tag == Some(TAG_ATTACKS) || tag == Some(TAG_COMBO)) { self.create_flame_area(); }
            }
            SBeh::Imagine(d) => self.imagine_on_hit(s, &d, ctx, result),
            _ => {}
        }
    }

    pub fn skill_on_cast(&mut self, s: usize, skill: usize) {
        if let SBeh::Imagine(d) = self.skills[s].beh.clone() { self.imagine_on_cast(s, &d, skill); }
    }

    // ---------------------------------------------------------------- スキルのフック
    pub fn skill_attacks_for(&mut self, s: usize) -> Atks<'a> {
        let ch = self.ch;
        match &self.skills[s].beh {
            SBeh::BlazingSwing => {
                let index = self.st.combo_index.unwrap_or(-1);
                let stages = &ch.content.sc.swing_stages;
                Atks::Static(&stages[index.rem_euclid(stages.len() as i32) as usize].1)
            }
            SBeh::CrimsonImpact => {
                if ch.content.has_impact_combo { Atks::Static(&ch.content.sc.combo_attacks) } else { Atks::Shared(self.skills[s].d.clone()) }
            }
            SBeh::WrathAxe { stage, follow: true } => {
                if self.st.wrath_stage_from.is_some() {
                    Atks::Static(&ch.content.sc.wrath_stage_attacks[*stage])
                } else {
                    Atks::Shared(self.skills[s].d.clone())
                }
            }
            SBeh::Imagine(_) => match self.imagine_attacks_for(s) {
                Some(a) => Atks::Owned(a),
                None => Atks::Shared(self.skills[s].d.clone()),
            },
            SBeh::FlameSpin { .. } if self.ch.job.flame_spin_overlap_drops => {
                let start = self.time + self.skills[s].d.hit_delay;
                let until = self.st.flame_spin_until;
                let kept: Vec<Attack> = self.skills[s].d.attacks.iter().copied()
                    .filter(|a| start + a.delay > until + EPS).collect();
                if let Some(last) = kept.last() { self.st.flame_spin_until = pmax(until, start + last.delay); }
                Atks::Owned(kept)
            }
            SBeh::FlameSpin { .. } if self.ch.job.flame_spin_max_active > 0 => {
                // 同時に存在できるのは上限まで。上限に達しているときの発動は何も出さない（FlameSpin.attacks_for）
                let now = self.time;
                let life = self.ch.job.flame_spin_lifetime;
                self.st.flame_spins.retain(|&t| t + life > now + EPS);
                if self.st.flame_spins.len() >= self.ch.job.flame_spin_max_active {
                    Atks::Owned(Vec::new())
                } else {
                    self.st.flame_spins.push(now);
                    Atks::Shared(self.skills[s].d.clone())
                }
            }
            _ => Atks::Shared(self.skills[s].d.clone()),
        }
    }

    pub fn skill_hit_is_live(&self, s: usize, _attack: &Attack) -> bool {
        match self.skills[s].beh {
            SBeh::FlameArea => self.st.current_flame_area.map_or(true, |a| a == s),
            _ => true,
        }
    }

    pub fn skill_cancelable_by(&mut self, s: usize, act: usize, other: usize) -> bool {
        match self.skills[s].beh {
            SBeh::BlazingSwing => {
                // BlazingSwing.cancelable_by: 押してから最短の秒がたてば段の途中でも中止できる。スイング自身はヒットの後だけ
                let a = self.activities[act];
                let elapsed = self.time - a.start_time;
                if elapsed < self.cc().sc.swing_cancel_min_gap - 1e-9 { return false; }
                if matches!(self.skills[other].beh, SBeh::BlazingSwing) {
                    return self.swing_hit_landed();
                }
                true
            }
            // AxeSpiral.cancelable_by: ほかのマスタースキル・特殊攻撃・究極スキルなら中止できる（回転中も同じ。`Sim::channel_blocks`）
            SBeh::AxeSpiral => !matches!(self.skills[other].beh, SBeh::AxeSpiral)
                && matches!(self.skills[other].d.stype, SkillType::Mastery | SkillType::Special | SkillType::Ultimate),
            _ => false,
        }
    }

    fn swing_hit_landed(&self) -> bool {
        self.st.swing_first_hit.map_or(false, |t| self.time >= t - 1e-9)
    }

    /// `Skill.activation_length`: 発動の長さ（ブレイズスイングは段の長さ）
    pub fn skill_activation_length(&self, s: usize, timing: &SkillTiming) -> f64 {
        match self.skills[s].beh {
            SBeh::BlazingSwing => {
                let index = self.st.combo_index.unwrap_or(-1);
                let stages = &self.cc().sc.swing_stages;
                let length = stages[index.rem_euclid(stages.len() as i32) as usize].0;
                length * timing.activation_time / self.skills[s].d.cast_time
            }
            _ => timing.activation_time,
        }
    }

    pub fn skill_costs(&self, s: usize) -> Vec<(usize, f64)> {
        match self.skills[s].beh {
            SBeh::BurningCross if self.st.free_burning_cross => Vec::new(),
            _ => self.skills[s].d.costs.clone(),
        }
    }

    pub fn skill_can_use(&mut self, s: usize) -> bool {
        match self.skills[s].beh.clone() {
            SBeh::BurningRush => {
                if self.final_strike_ready() { return true; }
                if let Some(until) = self.st.rush_locked_until { if self.time < until - EPS { return false; } }
                let hp = self.resources[self.cc().r_hp];
                hp.current >= hp.maximum * self.skills[s].k.hp_gate
            }
            SBeh::LavaImpact => !(self.st.lava_uses >= 2.0),
            SBeh::WrathAxe { stage, follow: true } => {
                self.st.wrath_next == Some(stage) && self.time <= self.st.wrath_deadline.unwrap_or(f64::NEG_INFINITY) + EPS
            }
            SBeh::Imagine(_) => self.imagine_can_use(s),
            // アクススパイラルの後隙（BlazingSwing.can_use）
            SBeh::BlazingSwing => self.st.axe_recovery_until.map_or(true, |t| self.time >= t - EPS),
            SBeh::AxeSpiral => {
                self.regenerate_stamina();
                let cost = self.stamina_cost(s);
                self.resources[self.cc().r_stamina].current >= cost
            }
            _ => true,
        }
    }

    /// 待つだけで `can_use` が真になるか（`Skill.usable_by_waiting`。状態を変えない）
    pub fn skill_usable_by_waiting(&mut self, s: usize) -> bool {
        match self.skills[s].beh.clone() {
            SBeh::BurningRush => {
                if self.final_strike_ready() { return true; }
                let hp = self.resources[self.cc().r_hp];
                hp.current >= hp.maximum * self.skills[s].k.hp_gate
            }
            SBeh::AxeSpiral => {
                let stamina = self.resources[self.cc().r_stamina];
                self.stamina_cost(s) <= stamina.maximum && self.cc().stamina_regen > 0.0
            }
            SBeh::BlazingSwing => true,
            _ => self.skill_can_use(s),
        }
    }

    pub fn skill_on_use(&mut self, s: usize) {
        match self.skills[s].beh.clone() {
            SBeh::Ignition => self.st.ignition_in_boiling = self.st.boiling,
            SBeh::AxeSpiral => {
                self.regenerate_stamina();
                self.st.stamina_regen_blocked = true;
            }
            SBeh::BlazingSwing => {
                let n = self.cc().sc.swing_stages.len() as i32;
                let previous = self.last_pressed.map(|p| self.skills[p].d.name);
                let mut index = self.st.combo_index.unwrap_or(-1);
                if previous != Some(self.skills[s].d.name) { index = -1; }
                index = (index + 1).rem_euclid(n);
                self.st.combo_index = Some(index);
                let length = self.cc().sc.swing_stages[index as usize].0;
                let timing = self.for_skill(s);
                let cast_time = self.skills[s].d.cast_time;
                self.busy_until = pmax(self.busy_until, self.time + length * timing.activation_time / cast_time);
                let first = self.cc().sc.swing_stages[index as usize].1.iter().map(|x| x.at.unwrap())
                    .fold(f64::INFINITY, |m, x| if x < m { x } else { m });
                self.st.swing_first_hit = Some(self.time + timing.use_delay + first * timing.activation_time);
            }
            SBeh::VortexImpact => {
                let cls = self.cc().c.vortex_buff;
                let e = self.buff(Beh::VortexBuff, cls, H_AFINAL);
                let duration = self.skills[s].k.duration;
                self.add_buff(e, duration);
                let r = self.cc().r_frame_energy;
                let max = self.resources[r].maximum;
                self.gain_resource(r, max);
            }
            SBeh::BurningRush => {
                let keep = self.by_attack_speed(s, self.skills[s].k.hit_keep_time);
                self.busy_until = pmax(self.busy_until, self.time + keep);
            }
            SBeh::BurningCross => self.st.free_burning_cross = false,
            SBeh::WrathAxe { stage, follow } => {
                self.st.wrath_next = None;
                self.st.wrath_pending = None;
                if !follow {
                    self.st.wrath_stage_from = Some(s);
                    let r = self.cc().r_frame_energy;
                    let cost = self.skills[s].k.frame_energy_cost;
                    if self.resources[r].current < cost { return; }
                    self.spend_resource(r, cost);
                }
                let first = self.st.wrath_stage_from.unwrap_or(s);
                if stage + 1 < 4 {
                    self.st.wrath_pending = Some(stage + 1);
                    self.recast_hold(first, Some(f64::INFINITY));
                } else {
                    self.recast_hold(first, None);
                }
            }
            SBeh::Imagine(d) => self.imagine_on_use(s, &d),
            _ => {}
        }
    }

    pub fn skill_on_activate(&mut self, _s: usize) {}

    pub fn skill_on_finish(&mut self, s: usize) {
        match self.skills[s].beh.clone() {
            SBeh::BlazingSwing => { let fe = self.cc().sc.swing_frame_energy; self.gain_frame_energy(fe, s); }
            SBeh::BurningGear => {
                // バフは発動の終わりに付く（BurningGear.on_finish）
                let cls = self.cc().c.gear_buff;
                let e = self.buff(Beh::GearBuff {
                    recast_speed: self.skills[s].k.recast_speed, fast_raw: self.skills[s].k.fast_raw, fast: self.skills[s].k.fast,
                }, cls, H_ARAW | H_AFINAL);
                let duration = self.skills[s].k.duration;
                self.refresh_buff(e, duration);
                self.fx_gear_finish();
            }
            SBeh::LavaImpact | SBeh::CrimsonImpact | SBeh::TwinRush => {
                let fe = self.skills[s].k.frame_energy;
                self.gain_frame_energy(fe, s);
            }
            SBeh::Ignition => {
                let c = self.cc().c;
                let delay = self.skills[s].k.buff_delay;
                if self.count_active(c.ignition_buff) == 0.0 {
                    let e = self.buff(Beh::IgnitionLead, c.ignition_lead, H_ARAW);
                    self.refresh_buff(e, delay);
                }
                self.schedule_periodic(delay, Periodic::IgnitionApply { skill: s }, Some(delay));
            }
            SBeh::WrathAxe { .. } => {
                self.st.wrath_next = self.st.wrath_pending.take();
                let deadline = self.time + self.skills[s].k.follow_up_window;
                self.st.wrath_deadline = Some(deadline);
                if self.st.wrath_next.is_some() {
                    let first = self.st.wrath_stage_from.unwrap_or(s);
                    self.recast_hold(first, Some(deadline));
                }
            }
            SBeh::AxeSpiral => {
                let cost = self.stamina_cost(s);
                self.spend_stamina(cost);
            }
            SBeh::Imagine(_) => self.imagine_on_finish(s),
            _ => self.fx_skill_on_finish(s),
        }
    }

    pub fn ignition_apply(&mut self, s: usize) {
        let cls = self.cc().c.ignition_buff;
        let e = self.buff(Beh::IgnitionBuff {
            crit: self.skills[s].k.crit, crit_raw: self.skills[s].k.crit_raw, rush_hits: 0.0, extended: 0.0,
        }, cls, H_ARAW | H_AFINAL);
        let duration = self.skills[s].k.duration - self.skills[s].k.buff_delay;
        self.refresh_buff(e, duration);
        self.four_piece_ignition_buff();
    }

    pub fn skill_on_channel_tick(&mut self, s: usize, index: usize) {
        match self.skills[s].beh {
            SBeh::BurningRush => {
                let timing = match self.activity { Some(a) => self.current_tick_timing(a), None => None };
                let timing = timing.unwrap_or_else(|| self.for_skill(s));
                let ratio = self.skills[s].k.payment_interval / self.skills[s].d.channel_interval;
                self.rush_fund(s, self.time + timing.channel_interval, timing.channel_interval * ratio, timing.final_stat);
            }
            SBeh::AxeSpiral => {
                let hit = index + 2;
                let per_spin = self.skills[s].k.hits_per_spin as usize;
                let cost = self.stamina_cost(s);
                if hit % per_spin == 1 {
                    self.spend_stamina(cost);
                    return;
                }
                self.regenerate_stamina();
                if self.resources[self.cc().r_stamina].current < cost {
                    if let Some(a) = self.activity { self.activities[a].end_time = Some(self.time); }
                }
            }
            _ => {}
        }
    }

    pub fn skill_on_cancel(&mut self, s: usize) {
        match self.skills[s].beh {
            SBeh::BlazingSwing => {
                // 段のヒットが出た後に中止されたときも霊火は入る（BlazingSwing.on_cancel）
                if self.swing_hit_landed() { let fe = self.cc().sc.swing_frame_energy; self.gain_frame_energy(fe, s); }
            }
            SBeh::BurningRush => self.rush_lock(s),
            SBeh::AxeSpiral => self.restart_stamina_regen(),
            _ => {}
        }
    }

    pub fn skill_on_channel_end(&mut self, s: usize) {
        match self.skills[s].beh {
            SBeh::BurningRush => self.rush_lock(s),
            SBeh::AxeSpiral => {
                self.restart_stamina_regen();
                self.st.axe_recovery_until = Some(self.time + self.by_attack_speed(s, self.skills[s].k.end_recovery));
            }
            _ => {}
        }
    }

    /// アクススパイラルが終わった後の回復の再開（`AXE_SPIRAL_REGEN_RESTART`）
    fn restart_stamina_regen(&mut self) {
        self.st.stamina_regen_blocked = false;
        self.st.stamina_regen_from = self.time + 0.08;
    }

    fn rush_lock(&mut self, s: usize) {
        let lockout = self.skills[s].k.end_lockout_lag + self.by_attack_speed(s, self.skills[s].k.end_lockout);
        self.st.rush_locked_until = Some(self.time + lockout);
    }

    fn rush_fund(&mut self, s: usize, horizon: f64, payment: f64, mut stat: Option<FinalStat>) {
        let Some(a) = self.activity else { return };
        if self.activities[a].end_time.is_none() { return; }
        while self.activities[a].end_time.unwrap() < horizon - EPS {
            if !self.rush_pay(s, stat) { return; }
            stat = None;
            let end = self.activities[a].end_time.unwrap();
            self.activities[a].end_time = Some(end + payment);
        }
    }

    fn rush_pay(&mut self, s: usize, stat: Option<FinalStat>) -> bool {
        let cc = self.cc();
        let (r_fe, r_hp) = (cc.r_frame_energy, cc.r_hp);
        let cost = self.skills[s].k.frame_energy_cost;
        let gate = self.skills[s].k.hp_gate;
        if self.resources[r_fe].current >= cost {
            let stat = stat.unwrap_or_else(|| self.final_stat(s));
            self.spend_resource(r_fe, cost / (1.0 + stat.general_attack_speed));
        } else if self.resources[r_hp].current >= self.resources[r_hp].maximum * gate {
            let amount = self.resources[r_hp].maximum * self.skills[s].k.cost_rate;
            self.spend_resource(r_hp, amount);
        } else {
            return false;
        }
        true
    }

    // ---------------------------------------------------------------- スタミナ
    pub fn regenerate_stamina(&mut self) {
        if self.st.stamina_regen_blocked { return; }
        let now = self.time;
        let elapsed = now - self.st.stamina_regen_from;
        if elapsed <= 0.0 { return; }
        self.st.stamina_regen_from = now;
        let r = self.cc().r_stamina;
        if self.resources[r].current < self.resources[r].maximum {
            let amount = elapsed * self.cc().stamina_regen;
            self.gain_resource(r, amount);
        }
    }
    fn spend_stamina(&mut self, amount: f64) {
        self.regenerate_stamina();
        let r = self.cc().r_stamina;
        self.spend_resource(r, amount);
        self.st.stamina_regen_from = self.time + 0.30;
    }
    fn stamina_cost(&self, s: usize) -> f64 { self.skills[s].k.stamina_cost * self.cc().axe_spiral_stamina_rate }

    // ---------------------------------------------------------------- 派生・追加発動
    pub fn create_flame_area(&mut self) {
        let c = self.cc().c;
        let e = self.buff(Beh::FlameAreaZone, c.flame_area_zone, 0);
        self.refresh_buff(e, 5.0);
        let area = self.spawn(c.flame_area);
        self.st.current_flame_area = Some(area);
        self.trigger_skill(area, 0.0);
    }

    pub fn use_crimson_impact(&mut self) -> bool {
        if !(self.st.lava_uses >= 2.0) { return false; }
        if self.activity.is_some() { self.cancel_activity(); }
        self.st.lava_uses = 0.0;
        let skill = self.spawn(self.cc().c.crimson_impact);
        let timing = self.for_skill(skill);
        self.busy_until = pmax(self.busy_until, self.time + timing.activation_time);
        self.last_pressed = Some(skill);
        self.trigger_skill(skill, 0.0);
        true
    }

    // ---- 最後の一撃（ラッシュのボタンの派生。`abilities/twin_striker_crimson.py` の `use_final_strike`）
    pub fn final_strike_ready(&self) -> bool { self.st.flash_ready }

    pub fn use_final_strike(&mut self) -> bool {
        if !self.final_strike_ready() { return false; }
        let crits = self.st.flash_crits;
        self.st.flash_ready = false;
        self.st.flash_crits = 0.0;
        if self.activity.is_some() { self.cancel_activity(); }
        let skill = self.spawn(self.cc().c.final_strike);
        self.skills[skill].beh = SBeh::FinalStrike { crits };
        let timing = self.for_skill(skill);
        self.busy_until = pmax(self.busy_until, self.time + timing.activation_time);
        self.last_pressed = Some(skill);
        self.trigger_skill(skill, 0.0);
        true
    }

    pub fn skill_derived_ready(&self, s: usize) -> bool {
        match self.skills[s].beh {
            SBeh::BurningRush => self.final_strike_ready(),
            SBeh::SpiralBlow => self.crimson_blow_ready(),
            _ => false,
        }
    }

    /// 派生スキルを出し、元のスキルを押し直せる時刻を返す（`Skill.press_derived`。None なら押し直さない）
    pub fn skill_press_derived(&mut self, s: usize) -> Option<f64> {
        if let SBeh::SpiralBlow = self.skills[s].beh {
            // SpiralBlow.press_derived: クリムゾンブロウ1段目を出し、押し直さない
            self.use_crimson_blow();
            return None;
        }
        self.use_final_strike();
        Some(pmax(self.busy_until, self.st.rush_locked_until.unwrap_or(f64::NEG_INFINITY)))
    }

    pub fn press_wrath_axe_follow_up(&mut self) {
        let Some(next) = self.st.wrath_next else { return };
        if self.time > self.st.wrath_deadline.unwrap_or(f64::NEG_INFINITY) + EPS { return; }
        let cls = self.cc().c.wrath_follow[next - 1];
        let skill = self.spawn(cls);
        let mut e = Event::new(self.time, EvType::SkillUse);
        e.skill = skill;
        self.schedule(e);
    }
}
