"""シーズン4で増えたバトルイマジン14種（`imagines/registry.py` の一覧に載る）。

数値の出典はスタレゾふぁん！「シーズン4のバトルイマジン一覧・性能まとめ」（大陸版の翻訳。2026-10-29 取得。
https://blueprotocol-fan.com/bpsr-battle-imagine-s4/ ）。記事の Lv1〜Lv6 を0凸〜5凸とした。
固定値（「+150」）は凸で変わらない（S3 の一覧と同じ書き方）。生ステータスの値（会心+89600 など）は
S4 の変換率の尺度。

S3 のイマジンと同じく、防御・回復だけの効果（シールド・被ダメージ減少・デバフ解除・眩暈）、被弾が条件の
効果は入れていない。各クラスの docstring に、落とした効果と仮に決めたことを書く。
"""

from engine.battle.target import extra_target_rate
from game_data.battle_helpers import counter, lucky_events, state_of, target_state
from game_data.imagines.gold import _StackingBuff
from game_data.imagines.imagine import (
    ADAPTIVE_ATK_UP, GOLD, MAIN_STATS, PURPLE, RECAST_90, RECAST_120, STEP_ACTIVE,
    STEP_DAMAGE, STEP_PASSIVE, Hit, Imagine, ImagineBuff, ImagineProc, grow, is_class_skill,
    is_own_proc, is_pressed_class_skill,
)
from game_data.skills.skill import Attack, Skill


BOSS_HIT = Hit(grow(15.0, STEP_DAMAGE), 150, break_value=100)


def _rate_steps(raw, per, step, cap):
    """「生ステータス1万ごとに率+per（上限cap）」。"""
    return min(cap, per * (raw // step))


# ---------------------------------------------------------------- ガシャ金

class _ScalingRemnant(Imagine):
    """蝕花の残影・幻花の残骸の共通部分（見る率だけが違う）。

    パッシブ: 生の X 1万ごとに X の率+（上限あり）。アクティブ（20秒）: X 5%ごとに、物理/魔法攻撃力の
    N% の全属性攻撃力。X が90%に届いていれば追加の効果。

    **仮**: パッシブの率は、生ステータスの段（`modify_raw`）でその時点の生の値から決める（後から足される生の
    値は数えない）。全属性攻撃力は攻撃力の変換後の値（`FinalStat.atk`）から作る。
    """

    rarity = GOLD
    RECAST = RECAST_120
    CHARGES = 2
    DURATION = 20
    HITS = (BOSS_HIT,)
    RAW_FIELD = None            # "mastery_raw" / "fast_raw"
    RATE_FIELD = None           # "mastery" / "fast"
    BONUS_FIELD = None          # 率へ直接足すフィールド（WorkingStat）
    PASSIVE_PER_10K = 0.0
    PASSIVE_CAP = 0.0
    ELEMENT_ATK_PER_STEP = grow(0.006, STEP_ACTIVE)
    RATE_STEP = 0.05
    THRESHOLD = 0.90

    def modify_raw(self, context):
        super().modify_raw(context)
        stat = context.working_stat
        bonus = _rate_steps(
            getattr(stat, self.RAW_FIELD), self.value(self.PASSIVE_PER_10K), 10_000,
            self.value(self.PASSIVE_CAP),
        )
        setattr(stat, self.BONUS_FIELD, getattr(stat, self.BONUS_FIELD) + bonus)

    def active_final(self, context, buff):
        stat = context.final_stat
        rate = getattr(stat, self.RATE_FIELD)
        steps = int(rate // self.RATE_STEP)
        atk = stat.atk if context.character.job.damage_type == "physical" else stat.atk_magic
        stat.atk_all_element += atk * self.value(self.ELEMENT_ATK_PER_STEP) * steps * buff.strength
        if rate >= self.THRESHOLD:
            self.threshold_effect(context, buff)

    def threshold_effect(self, context, buff):
        raise NotImplementedError


class EclipseBloomShade(_ScalingRemnant):
    """蝕花の残影（奥義！終焉の化身）。器用さ版。器用さ90%でクラススキルのメイン対象へのダメージ+15〜30%
    （汎用ダメージの区分とした。仮）。ほかの敵へのダメージには乗らない。"""

    class Buff(ImagineBuff):
        def adjust_target_damages(self, context, damages, indices):
            stat = context.final_stat
            extra = stat.main_target_dmg_bonus
            region = 1 + stat.dmg_bonus + stat.skill_dmg_bonus
            if not extra or region <= 0:
                return
            lead = context.battle_state.target.alive_indices()[0]
            for position, index in enumerate(indices):
                if index != lead:
                    damages[position] *= (region - extra) / region

    name = "eclipse_bloom_shade"
    display_name = "蝕花の残影"
    RAW_FIELD = "mastery_raw"
    RATE_FIELD = "mastery"
    BONUS_FIELD = "mastery_bonus"
    PASSIVE_PER_10K = grow(0.004, STEP_PASSIVE)
    PASSIVE_CAP = grow(0.06, STEP_PASSIVE)
    CLASS_DMG = grow(0.15, STEP_ACTIVE)

    def threshold_effect(self, context, buff):
        if is_class_skill(context.skill):
            amount = self.value(self.CLASS_DMG) * buff.strength
            context.final_stat.dmg_bonus += amount
            context.final_stat.main_target_dmg_bonus += amount


class PhantomBloomWreck(_ScalingRemnant):
    """幻花の残骸。ファスト版。ファスト90%でクラススキルのリキャスト加速+15〜30%（リキャスト速度とした。仮）。

    パッシブのファストは、生のファスト1万ごとに+0.4〜1%（上限6〜15%）。
    """

    name = "phantom_bloom_wreck"
    display_name = "幻花の残骸"
    HITS = (Hit(grow(14.98, STEP_DAMAGE), 149, break_value=98),)
    RAW_FIELD = "fast_raw"
    RATE_FIELD = "fast"
    BONUS_FIELD = "fast_bonus"
    PASSIVE_PER_10K = grow(0.004, STEP_PASSIVE)
    PASSIVE_CAP = grow(0.06, STEP_PASSIVE)
    RECAST_SPEED = grow(0.15, STEP_ACTIVE)

    def threshold_effect(self, context, buff):
        if is_class_skill(context.skill):
            context.final_stat.recast_speed += self.value(self.RECAST_SPEED) * buff.strength


class MoonCurse(ImagineProc):
    """月影の呪い（必ず会心、会心ダメージは50%で固定）。"""

    CRIT_DAMAGE = 0.50

    def modify_settled(self, context):
        if context.skill is self:
            context.final_stat.dmg_crit = self.CRIT_DAMAGE
            context.final_stat.crit_excess_dmg_crit = 0.0    # 超過分の変換も置き換わる


class MoonAndHaze(Imagine):
    """陽炎＆月影。アクティブ（20秒）は幸運+5〜10%と、幸運効果の会心率+35〜70%（幸運効果のダメージ30回ごとに
    -5.25〜10.5%、3回まで）。パッシブの月影の呪いは、幸運の一撃のたびに攻撃力34〜85%の
    魔法ダメージ（幸運効果・必ず会心・会心ダメージ50%で固定。0.1秒に1回）。

    「30回」は、アクティブの間に当たった幸運効果のヒット（月影の呪いも含む）を敵の数によらず1回と数える（仮）。
    入れていないもの: 陽炎の祝福（回復）。
    """

    name = "moon_and_haze"
    display_name = "陽炎＆月影"
    rarity = GOLD
    RECAST = RECAST_120
    CHARGES = 2
    DURATION = 20
    HITS = (BOSS_HIT,)
    ACTIVE = (("luck", grow(0.05, STEP_ACTIVE)),)
    CURSE = grow(0.34, STEP_PASSIVE)
    ICD = 0.1
    LUCK_CRIT = grow(0.35, STEP_ACTIVE)
    LUCK_CRIT_DROP = grow(0.0525, STEP_ACTIVE)
    HITS_PER_DROP = 30
    MAX_DROPS = 3

    class Buff(_StackingBuff):
        pass

    def active_final(self, context, buff):
        if context.skill.luck_effect:
            drops = min(self.MAX_DROPS, buff.hits // self.HITS_PER_DROP)
            context.final_stat.crit += (
                self.value(self.LUCK_CRIT) - drops * self.value(self.LUCK_CRIT_DROP)
            ) * buff.strength

    def on_hit(self, context, result, simulator):
        if context.skill.luck_effect:
            active = self.active_buff(simulator.state)
            if active is not None:
                active.modifier.hits += 1
        if is_own_proc(context.skill, self):
            return
        if lucky_events(context, result, simulator, self.state_key("lucky")) and self.ready(
                simulator.state, "curse", self.ICD):
            simulator.trigger_skill(MoonCurse(
                f"{self.name}_curse", self.value(self.CURSE), source=self.name,
                luck_effect=True, always_crit=True,
            ))


class TonatiuhEcho(Skill):
    """トナティウのアクティブ: 通常攻撃に追加で1回、そのダメージの一定割合（倍率の連鎖を通さない）。"""

    name = "tonatiuh_echo"
    skill_type = None
    can_be_lucky = False

    def __init__(self, damage):
        self.flat_damage = damage
        self.attacks = (Attack(ratio=0.0, fixed=0.0),)


class Tonatiuh(Imagine):
    """トナティウ。アクティブ（20秒）: 通常攻撃のたびに、そのダメージの50〜100%を追加で1回。
    パッシブ: マスタリースキルを使うと、10秒以内の次の通常攻撃の会心ダメージ+3〜7.5%（8スタックまで）。

    **仮**: パッシブはマスタリースキル1回で1スタック、通常攻撃に乗ったら全部消える。追加の1回は会心の判定を
    しない（元のダメージの割合をそのまま与える）。
    """

    name = "tonatiuh"
    display_name = "トナティウ"
    rarity = GOLD
    RECAST = RECAST_90
    CHARGES = 2
    DURATION = 20
    HITS = (BOSS_HIT,)
    ECHO = grow(0.50, STEP_ACTIVE)
    CRIT_DAMAGE = grow(0.03, STEP_PASSIVE)
    MAX_STACKS = 8
    STACK_DURATION = 10.0

    class _Stacks:
        def __init__(self):
            self.count = 0
            self.until = float("-inf")

    def _stacks(self, battle_state):
        stacks = state_of(battle_state, self.state_key("stacks"), self._Stacks)
        if battle_state.time > stacks.until:
            stacks.count = 0
        return stacks

    def on_cast(self, skill, simulator):
        if skill.skill_type == "mastery" and is_pressed_class_skill(skill):
            stacks = self._stacks(simulator.state)
            stacks.count = min(self.MAX_STACKS, stacks.count + 1)
            stacks.until = simulator.state.time + self.STACK_DURATION

    def passive_final(self, context):
        if context.skill.skill_type == "basic":
            stacks = self._stacks(context.battle_state)
            context.final_stat.dmg_crit += self.value(self.CRIT_DAMAGE) * stacks.count

    def on_hit(self, context, result, simulator):
        if context.skill.skill_type != "basic":
            return
        self._stacks(simulator.state).count = 0
        active = self.active_buff(simulator.state)
        if active is not None and result.damage:
            simulator.trigger_skill(TonatiuhEcho(
                result.damage * self.value(self.ECHO) * active.modifier.strength,
            ))


# ---------------------------------------------------------------- 金（ボス）

class StreamShadowBurst(Skill):
    """渓流の異影のダミーが周囲へ与えるダメージ（受けたダメージの一定割合。倍率の連鎖を通さない）。"""

    name = "stream_shadow_burst"
    skill_type = None
    can_be_lucky = False
    by_summon = True
    target_tag = "full"     # 周囲の敵すべてに同じ値

    def __init__(self, damage):
        self.flat_damage = damage
        self.attacks = (Attack(ratio=0.0, fixed=0.0),)


class StreamShadow(Imagine):
    """渓流の異影。パッシブ: 筋力/知力/敏捷+6〜15%。アクティブ: 15秒間の敵対の訓練用ダミーを置き、ダミーが
    2秒ごとに、受けたダメージの3〜6%を周囲に与える。

    **仮**: ダミーは敵のすぐそばに立つもう1体の敵とみなし、範囲に届く自分の攻撃（当たる敵の数に余りのあるもの）が、
    体数による減り方のとおりに当たる。2秒ごとに出るのは、その2秒に受けた分。ダミーが増えることで元の敵への
    ダメージが減ることは数えない。味方の攻撃も数えない。
    """

    name = "stream_shadow"
    display_name = "渓流の異影"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 15
    PASSIVE = ((MAIN_STATS, grow(0.06, STEP_PASSIVE)),)
    RATIO = grow(0.03, STEP_ACTIVE)
    INTERVAL = 2.0

    class _Dummy:
        def __init__(self):
            self.taken = 0.0
            self.token = None

    def _dummy(self, battle_state):
        return state_of(battle_state, self.state_key("dummy"), self._Dummy)

    def on_use(self, simulator):
        super().on_use(simulator)
        dummy = self._dummy(simulator.state)
        dummy.taken = 0.0
        dummy.token = token = object()      # 置き直したら前のダミーは消える
        season = getattr(simulator.character.job, "season", None)
        start = getattr(season, "imagine_buff_delay", 0.0)
        until = simulator.state.time + start + self.duration

        def burst(sim):
            if dummy.token is not token or sim.state.time > until + 1e-9:
                return False
            taken, dummy.taken = dummy.taken, 0.0
            if taken > 0:
                sim.trigger_skill(StreamShadowBurst(taken * self.value(self.RATIO)))
            return True

        simulator.schedule_periodic(self.INTERVAL, burst, delay=start + self.INTERVAL)

    def on_hit(self, context, result, simulator):
        skill = context.skill
        if isinstance(skill, StreamShadowBurst) or not self.effect_active(simulator.state):
            return
        season = getattr(context.character.job, "season", None)
        tag = season.target_tag(skill) if season is not None else skill.target_tag
        if skill.flat_damage is not None and tag != "full":
            return      # 実ダメージの決まった追加発動は主対象だけに当たる
        if skill.target_indices is not None:
            return      # 当たる敵が決まっている攻撃
        target = target_state(context.battle_state)
        reached = 1 if target is None or not target.multi else len(result.target_damages)
        for limit in (skill.max_targets, context.attack.max_targets):
            if limit is not None and limit <= reached:
                return
        if reached:
            self._dummy(simulator.state).taken += result.primary_damage * extra_target_rate(tag, reached)


class WanderingTraveler(Imagine):
    """流浪の旅人（奥義！斬鉄式）。アクティブ（20秒）: 幸運+10〜20%。パッシブ: 幸運+35840〜89600。"""

    name = "wandering_traveler"
    display_name = "流浪の旅人"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(10.5, STEP_DAMAGE), 105, break_value=100),)
    ACTIVE = (("luck", grow(0.10, STEP_ACTIVE)),)
    PASSIVE = (("luck_raw", grow(35840, STEP_PASSIVE)),)


class ShellCultist(Imagine):
    """貝を集めし邪教徒。アクティブ（20秒）: 会心+10〜20%。パッシブ: 会心+35840〜89600。"""

    name = "shell_cultist"
    display_name = "貝を集めし邪教徒"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (BOSS_HIT,)
    ACTIVE = (("crit", grow(0.10, STEP_ACTIVE)),)
    PASSIVE = (("crit_raw", grow(35840, STEP_PASSIVE)),)


class ValleyVanguard(Imagine):
    """渓谷の尖兵。アクティブ（15秒）: 属性ボーナス+3.5〜7%（全属性ボーナスとした）。パッシブ: 戦闘中2秒ごとに
    攻撃力160〜400%の範囲物理ダメージ。

    入れていないもの: レジストごとの追加（20回まで、上限で効果×1.2。被弾・レジストのモデルが無い）。
    """

    name = "valley_vanguard"
    display_name = "渓谷の尖兵"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 15
    HITS = (BOSS_HIT,)
    ACTIVE = (("all_element_bonus", grow(0.035, STEP_ACTIVE)),)
    PULSE = grow(1.60, STEP_PASSIVE)
    INTERVAL = 2.0

    def on_battle_start(self, simulator):
        def pulse(sim):
            if sim.events.empty():
                return False
            self.proc(sim, "pulse", self.value(self.PULSE), target_tag="area")
            return True

        simulator.schedule_periodic(self.INTERVAL, pulse)


class DreamHost(Imagine):
    """夢現の宿主。シールドがある間（15秒）、攻撃力+6〜12%（自分にも付くものとした。仮）。

    入れていないもの: シールドそのもの、パッシブ（シールド系のクラススキルで発動。炎舞には無い）。
    """

    name = "dream_host"
    display_name = "夢現の宿主"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 15
    HITS = (BOSS_HIT,)
    ACTIVE = ((ADAPTIVE_ATK_UP, grow(0.06, STEP_ACTIVE)),)


# ---------------------------------------------------------------- 紫（精鋭）

class ShrimpshroomParalyze(Imagine):
    """エビキノコパライズ。攻撃だけ（眩暈・被ダメージ減少は入れていない）。"""

    name = "shrimpshroom_paralyze"
    display_name = "エビキノコパライズ"
    rarity = PURPLE
    RECAST = RECAST_90
    HITS = (Hit((7.51, 8.636, 9.763, 10.889, 12.016, 13.142), 73, break_value=100),)


class ValleyBrawler(Imagine):
    """渓谷の闘技者。パッシブ: 筋力/知力/敏捷+4〜10%。旋渦の継続ダメージの回数が分からないので1ヒット（仮）。"""

    name = "valley_brawler"
    display_name = "渓谷の闘技者"
    rarity = PURPLE
    RECAST = RECAST_90
    CHARGES = 2
    HITS = (Hit(grow(0.88, STEP_DAMAGE), 8, break_value=16),)
    PASSIVE = ((MAIN_STATS, grow(0.04, STEP_PASSIVE)),)


class GoblinSage(Imagine):
    """ゴブリンセージ。パッシブ: 詠唱速度+2〜5%・攻撃速度+4〜10%。アクティブ（20秒）の間はパッシブが2倍。"""

    name = "goblin_sage"
    display_name = "ゴブリンセージ"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit((5.25, 5.6437, 6.0374, 7.2187, 7.6125, 8.0062), 52, break_value=100),)
    PASSIVE = (
        ("chant_speed_bonus", grow(0.02, STEP_PASSIVE)),
        ("attack_speed_bonus", grow(0.04, STEP_PASSIVE)),
    )
    ACTIVE = PASSIVE


class ValleyHunter(Imagine):
    """渓谷の遊猟者。使える回数はパッシブのチャージだけで得る: プレイヤーが押したクラススキル1回ごとに
    チャージ+2〜5%（100%で1回）。リキャストは無い。

    **仮**: チャージは1回分まで溜まる（溜まっている間は進まない）。戦闘開始は0。
    """

    name = "valley_hunter"
    display_name = "渓谷の遊猟者"
    rarity = PURPLE
    HITS = (Hit(grow(50.0, STEP_DAMAGE), 500, break_value=100),)
    CHARGE_PER_SKILL = grow(0.02, STEP_PASSIVE)

    def _charge(self, battle_state):
        return counter(battle_state, self.state_key("charge"))

    def on_cast(self, skill, simulator):
        if is_pressed_class_skill(skill):
            charge = self._charge(simulator.state)
            charge.value = min(1.0, charge.value + self.value(self.CHARGE_PER_SKILL))

    def can_use(self, simulator):
        return self._charge(simulator.state).value >= 1.0 - 1e-9

    def on_use(self, simulator):
        self._charge(simulator.state).value = 0.0


class DarkRiverFin(Imagine):
    """ダークリバーフィン。パッシブ: プレイヤーが押したクラススキル1回ごとに自分のリキャスト-0.4〜1秒（仮: 自分だけ・
    内部クールダウン無し）。眩暈は入れていない。"""

    name = "dark_river_fin"
    display_name = "ダークリバーフィン"
    rarity = PURPLE
    RECAST = RECAST_90
    CHARGES = 3
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 75, break_value=100),)
    REDUCTION = grow(0.4, STEP_PASSIVE)

    def on_cast(self, skill, simulator):
        if is_pressed_class_skill(skill):
            self.reduce_recast(simulator, self.value(self.REDUCTION))


S4_NEW_IMAGINES = (
    EclipseBloomShade,
    PhantomBloomWreck,
    MoonAndHaze,
    Tonatiuh,
    StreamShadow,
    WanderingTraveler,
    ShellCultist,
    ValleyVanguard,
    DreamHost,
    ShrimpshroomParalyze,
    ValleyBrawler,
    GoblinSage,
    ValleyHunter,
    DarkRiverFin,
)
