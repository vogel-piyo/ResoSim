//! 味方のバフのうち、決まった周期で味方が行動するもの（`game_data/allies.py`）。
//! 終盤速唱・ビートパフォーマー（響奏型・狂音型）・味方が使うイマジン。

use super::*;

/// 味方の行動の種類と数（`Beh::Ally` が持つ）
#[derive(Clone, Debug)]
pub enum AllyKind {
    /// `InfiniteThoughtLateChant`: 究極スキルの後、器用さの分をもう1回
    LateChant { amount: f64, interval: f64, start: f64, duration: f64, buff_cls: u32 },
    /// `BeatPerformerResonance`: パッショネート（会心共鳴の2倍）とアンコール（オーバーロード）
    Resonance {
        amount: f64, interval: f64, chant: f64, rage_per_minute: f64, encore_interval: f64, start: f64,
        double_duration: f64, rage_tick: f64, rage_extension: f64, overload_duration: f64,
        double_cls: u32, overload_cls: u32,
    },
    /// `BeatPerformerFinale`: アンコールの後の終幕指令（`active` が偽なら何もしない）
    Finale { active: bool, amount: f64, interval: f64, extension: f64, start: f64, duration: f64, ext_rate: f64, buff_cls: u32 },
    /// `AllyImagine`: 味方が使うイマジンのアクティブの効果
    Imagine { skill: usize, interval: f64, start: f64, strength: f64 },
}

impl Sim<'_> {
    pub fn ally_battle_start(&mut self, m: usize) {
        let Beh::Ally(kind) = self.mods[m].beh.clone() else { return };
        match &*kind {
            AllyKind::LateChant { interval, start, .. } => self.ally_every(m, 0, *interval, *start),
            AllyKind::Resonance { interval, encore_interval, start, .. } => {
                self.ally_every(m, 0, *interval, *start);
                if *encore_interval > 0.0 { self.ally_every(m, 1, *encore_interval, *start); }
            }
            AllyKind::Finale { active, interval, start, .. } => {
                if *active { self.ally_every(m, 0, *interval, *start); }
            }
            AllyKind::Imagine { interval, start, .. } => self.ally_every(m, 0, *interval, *start),
        }
    }

    /// `allies.every`: `start` 秒から `interval` 秒ごとに行動する（`start` が0なら最初の1回はその場で）
    fn ally_every(&mut self, m: usize, act: u8, interval: f64, start: f64) {
        let slot = self.st.ally_counts.len();
        self.st.ally_counts.push(0);
        if start <= 0.0 {
            self.ally_action(m, act, 0);
            self.st.ally_counts[slot] = 1;
            self.schedule_periodic(interval, Periodic::AllyEvery { m, act, slot }, None);
        } else {
            self.schedule_periodic(interval, Periodic::AllyEvery { m, act, slot }, Some(start));
        }
    }

    pub fn ally_every_tick(&mut self, m: usize, act: u8, slot: usize) -> bool {
        if !self.battle_ongoing() { return false; }
        let index = self.st.ally_counts[slot];
        self.ally_action(m, act, index);
        self.st.ally_counts[slot] += 1;
        self.battle_ongoing()
    }

    /// `allies.later`: `delay` 秒後に1回だけ
    fn ally_later(&mut self, m: usize, act: u8, delay: f64) {
        self.schedule_periodic(delay, Periodic::AllyLater { m, act }, Some(delay));
    }

    pub fn ally_later_tick(&mut self, m: usize, act: u8) -> bool {
        if !self.battle_ongoing() { return false; }
        let Beh::Ally(kind) = self.mods[m].beh.clone() else { return false };
        match (&*kind, act) {
            (AllyKind::Resonance { amount, double_duration, double_cls, .. }, _) => {
                self.ally_extend_to(*double_cls, *double_duration, *amount);
            }
            (AllyKind::Finale { amount, extension, ext_rate, buff_cls, .. }, _) => {
                let e = self.buff(Beh::AllyMainBuff { amount: amount * ext_rate }, *buff_cls, H_ARAW);
                self.refresh_buff(e, *extension);
            }
            _ => {}
        }
        false
    }

    fn ally_action(&mut self, m: usize, act: u8, index: u32) {
        let Beh::Ally(kind) = self.mods[m].beh.clone() else { return };
        match &*kind {
            AllyKind::LateChant { amount, duration, buff_cls, .. } => {
                let e = self.buff(Beh::AllyMasteryBuff { amount: *amount }, *buff_cls, H_ARAW);
                self.refresh_buff(e, *duration);
            }
            AllyKind::Resonance {
                amount, interval, chant, rage_per_minute, double_duration, rage_tick, rage_extension,
                overload_duration, double_cls, overload_cls, ..
            } => {
                if act == 1 {
                    let e = self.buff(Beh::AllyMainBuff { amount: *amount }, *overload_cls, H_ARAW);
                    self.refresh_buff(e, *overload_duration);
                    return;
                }
                // is_rage: 1分間の回数を等間隔に配る
                let per_cast = rage_per_minute * interval / 60.0;
                let i = index as f64;
                let rage = ((i + 1.0) * per_cast + 1e-9).trunc() > (i * per_cast + 1e-9).trunc();
                if rage {
                    let ticks = (chant / rage_tick + 1e-9).trunc();
                    self.ally_extend_to(*double_cls, double_duration + ticks * rage_extension, *amount);
                }
                self.ally_later(m, 0, *chant);
            }
            AllyKind::Finale { amount, extension, duration, buff_cls, .. } => {
                let e = self.buff(Beh::AllyMainBuff { amount: *amount }, *buff_cls, H_ARAW);
                self.refresh_buff(e, *duration);
                if *extension > 0.0 { self.ally_later(m, 1, *duration); }
            }
            AllyKind::Imagine { skill, strength, .. } => {
                if *strength < 1.0 { self.receive_party_share(*skill, *strength, None); } else { self.receive_active(*skill, *strength); }
            }
        }
    }

    /// `allies.extend_to`: その型のバフの残りを `seconds` 秒以上にする（足りていればそのまま）
    fn ally_extend_to(&mut self, cls: u32, seconds: f64, amount: f64) {
        let mut remaining = 0.0;
        for &a in &self.actives {
            if self.mods[self.active_pool[a].modifier].cls == cls {
                remaining = pmax(remaining, self.active_pool[a].expire_time - self.time);
            }
        }
        if remaining < seconds {
            let e = self.buff(Beh::AllyMainBuff { amount }, cls, H_ARAW);
            self.refresh_buff(e, seconds);
        }
    }

    /// `imagine.receive_party_share`: 味方が使ったイマジンの「周囲の味方」の分（自身の値の `strength` 倍）
    pub fn receive_party_share(&mut self, s: usize, strength: f64, duration: Option<f64>) {
        let SBeh::Imagine(d) = self.skills[s].beh.clone() else { return };
        let duration = duration.unwrap_or(d.duration);
        if duration <= 1e-9 { return; }
        match self.imagine_active_buff(s) {
            None => {
                let e = self.buff(Beh::ImagineBuff { imagine: s, strength, party_share: true, counts: BuffCounts::default() }, d.buff_cls, d.buff_hooks);
                self.refresh_buff(e, duration);
            }
            Some(a) => {
                let wait = self.active_pool[a].expire_time - self.time;
                if wait >= duration - 1e-9 { return; }
                let until = self.time + duration;
                self.schedule_periodic(wait, Periodic::PartyShareLater { skill: s, strength, until }, Some(wait));
            }
        }
    }

    pub fn party_share_later(&mut self, s: usize, strength: f64, until: f64) -> bool {
        if self.battle_ongoing() {
            let rest = until - self.time;
            self.receive_party_share(s, strength, Some(rest));
        }
        false
    }

    /// 味方のバフの「味方に適したステータス+N」（自分の型のメインステータスへ足す）
    pub fn ally_main_stat(&self, ctx: &mut Ctx, amount: f64) {
        match self.ch.job.main_stat {
            Some(MainStat::Strength) => ctx.ws.strength += amount,
            Some(MainStat::Agility) => ctx.ws.agility += amount,
            Some(MainStat::Intellect) => ctx.ws.intellect += amount,
            None => {}
        }
    }
}
