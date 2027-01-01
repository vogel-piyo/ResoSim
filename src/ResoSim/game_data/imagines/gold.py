"""金のバトルイマジン（特殊金・ボス）。

数値は Wiki の一覧（スタレゾ Wiki「バトルイマジン」2026-09-28 取得）から。
防御・回復だけの効果（バリア・被ダメージ軽減・回復・剛体）は実装していない。
変身して別のスキルを使うもの（ナツ・ルーシィ・ドロシー）と、回復だけのキングムークは
実装対象外。各クラスの docstring に、落としている効果と仮に決めたことを書く。
"""

import dataclasses
import math

from game_data.battle_helpers import (
    cooldown, critical_events, lucky_events, roll_chance, state_of,
)
from game_data.imagines.imagine import (
    ADAPTIVE_ATK_UP, GOLD, SPECIAL_GOLD, Hit, add_adaptive_atk_up, add_stat, is_raw_target, Imagine, ImagineBuff, JOB_MAIN_STAT, MAIN_STATS,
    RECAST_90, RECAST_120, RECAST_150, SEASON_LEVEL, STEP_ACTIVE, STEP_DAMAGE,
    STEP_DAMAGE_B, STEP_PASSIVE, add_final_atk_up, equipped_imagines, grow, is_class_skill,
    is_own_proc, is_pressed_class_skill, IMAGINE_CAST_TIME, measured_at, scaled, split_hit,
)
from game_data.imagines.purple import (
    GilmyHunter, GoblinArcher, GoblinGuard, LuckEffectImagine,
)


# 「筋力/知力/敏捷 +6%」（特殊金の多くとバジリスク等のパッシブ）
MAIN_STATS_PASSIVE = ((MAIN_STATS, grow(0.06, STEP_PASSIVE)),)
BOSS_HIT = Hit(grow(15.0, STEP_DAMAGE), 150, break_value=100)


# ======================================================================
# 特殊金
# ======================================================================
class Denvel(Imagine):
    """デンヴェル。アクティブ中は0.2秒ごとに最大HPの0.1%を失う代わりに与ダメージアップ
    （最大HP134000ごとにさらにアップ、合計に上限）。パッシブはダメージ+%。
    最終ダメージ軽減は入れていない。"""

    name = "denvel"
    display_name = "デンヴェル"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_120
    CHARGES = 2
    DURATION = 20
    HITS = (BOSS_HIT,)
    PASSIVE = (("dmg_bonus", grow(0.04, STEP_PASSIVE)),)
    DMG = grow(0.05, STEP_ACTIVE)
    PER_HP = grow(0.03, STEP_ACTIVE)
    CAP = grow(0.20, STEP_ACTIVE)
    HP_STEP = 134000   # シーズンごとに変わる
    DRAIN_INTERVAL = 0.2
    DRAIN_RATE = 0.001

    def active_final(self, context, buff):
        stat = context.final_stat
        bonus = self.value(self.DMG) + self.value(self.PER_HP) * math.floor(stat.hp / self.HP_STEP)
        stat.dmg_bonus += min(bonus, self.value(self.CAP)) * buff.strength

    def on_use(self, simulator):
        super().on_use(simulator)
        # 使い直したら前の減少は止める（効果は付け直しで重ならない）
        token = object()
        setattr(simulator.state, self.state_key("drain"), token)
        # バフは押してから `Season.imagine_buff_delay` 秒後に付く（`Imagine.on_use`）ので、付くまでは減らさずに待つ
        season = getattr(simulator.character.job, "season", None)
        attached_at = simulator.state.time + getattr(season, "imagine_buff_delay", 0.0)

        def drain(sim):
            state = sim.state
            if getattr(state, self.state_key("drain")) is not token:
                return False
            if not self.effect_active(state):
                return state.time < attached_at + 1e-9

            hp = state.resources.get("hp")
            amount = min(hp.maximum * self.DRAIN_RATE, max(0.0, hp.current - 1))
            if amount > 0:
                sim.spend_resource("hp", amount, source=self)
            return True

        simulator.schedule_periodic(self.DRAIN_INTERVAL, drain)


class Igoleus(Imagine):
    """イゴレウス。アクティブは会心アップと、会心率60%を超えた分の一定割合を会心ダメージへ
    （上限あり。会心率はそのまま残す——仮）。パッシブは会心ダメージ+%と、会心の一撃のとき
    会心率と同じ確率で会心ダメージのスタック（0.1秒に1回・5スタック・2秒）。"""

    name = "igoleus"
    display_name = "イゴレウス"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_90
    CHARGES = 2
    DURATION = 20
    # 押してから当たるまで約2.43秒（S4炎舞3分5体の実測: 会心アップのバフ（押してから0.54秒とみた）からヒットまで
    # 1.85〜1.92秒。この測定はバフの記録がダメージより1.21秒早いので、その分を直した値）
    HITS = (dataclasses.replace(BOSS_HIT, at=measured_at(IMAGINE_CAST_TIME, 2.43)),)
    # 当たった敵（測定していない6体目を含む6体）がすべて同じ値で、単体タグの減り方ではない（ムークボスと同じ）
    target_tag = "area"
    ACTIVE = (
        ("crit", grow(0.06, STEP_ACTIVE)),
        ("crit_raw", grow(28000, STEP_ACTIVE)),
    )
    PASSIVE = (("dmg_crit", grow(0.056, STEP_PASSIVE)),)
    CRIT_THRESHOLD = 0.60
    CONVERSION = grow(0.20, STEP_ACTIVE)
    CONVERSION_CAP = grow(0.12, STEP_ACTIVE)
    STACK = (0.0166, 0.0216, 0.0267, 0.0318, 0.0369, 0.042)
    MAX_STACKS = 5
    STACK_DURATION = 2.0

    class _Stacks:
        def __init__(self):
            self.count = 0
            self.until = float("-inf")

    def active_final(self, context, buff):
        # 会心率は全部の効果を積んだ後の値で見る（`FinalStat.crit_excess_to_dmg_crit`。StatCalculator が足す）。
        # ここで読むと、後から足されるイグニッションなどの会心が入らず、会心率60%を超えなかった
        # （S4炎舞3分5体の実測で、イゴレウスの効果中だけラッシュの会心÷非会心が計算の ×1.032＝会心率76.9% の超過分の40%）
        context.final_stat.crit_excess_to_dmg_crit.append((
            self.CRIT_THRESHOLD,
            self.value(self.CONVERSION) * buff.strength,
            self.value(self.CONVERSION_CAP) * buff.strength,
        ))

    def on_hit(self, context, result, simulator):
        state = context.battle_state
        if not critical_events(context, result, simulator, self.state_key("crit")):
            return
        if not roll_chance(simulator, context.final_stat.crit, state, self.state_key("stack")):
            return
        if not self.ready(state, "stack_icd", 0.1):
            return
        stacks = state_of(state, self.state_key("stacks"), self._Stacks)
        now = state.time
        stacks.count = min(self.MAX_STACKS, (stacks.count if now < stacks.until else 0) + 1)
        stacks.until = now + self.STACK_DURATION

    def passive_final(self, context):
        state = context.battle_state
        stacks = state_of(state, self.state_key("stacks"), self._Stacks)
        if state.time < stacks.until:
            context.final_stat.dmg_crit += stacks.count * self.value(self.STACK)


class GensaiNappo(Imagine):
    """幻災ナッポ。直前に使ったスキルで効果が変わる:

    形態ごとの効果は下の `FORMS` に書いてある（マスタリースキルの後のディバインナッポだけは対象1体に当たる）。

    パッシブは筋力/知力/敏捷+%と、クラススキルを使うたびに共鳴スキルのリキャスト短縮
    （1秒に1回。装備しているイマジンすべて——仮）。
    """

    name = "gensai_nappo"
    display_name = "幻災ナッポ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_120
    PASSIVE = MAIN_STATS_PASSIVE
    FORMS = {
        "storm": (Hit(grow(20.0, STEP_DAMAGE), 200, break_value=100), 0.8125),
        "divine": (Hit(grow(60.0, STEP_DAMAGE), 600, break_value=2000, max_targets=1), 0.6875),
        "gale": (Hit(grow(15.0, STEP_DAMAGE), 150, break_value=100), 0.25),
        "beat": (Hit(grow(45.0, STEP_DAMAGE), 450, break_value=300), 0.0),
    }
    GALE_DMG = grow(0.125, STEP_ACTIVE)
    GALE_DURATION = 20
    BEAT_REDUCTION = grow(0.40, STEP_PASSIVE)
    PASSIVE_REDUCTION = grow(0.2, STEP_PASSIVE)

    class _Last:
        def __init__(self):
            self.skill = None
            self.form = "storm"

    def _last(self, battle_state):
        return state_of(battle_state, self.state_key("last"), self._Last)

    def on_cast(self, skill, simulator):
        if skill is self:
            return
        if is_pressed_class_skill(skill) or skill.skill_type == "imagine":
            self._last(simulator.state).skill = skill
            if is_pressed_class_skill(skill) and self.ready(simulator.state, "passive_icd", 1.0):
                for imagine in equipped_imagines(simulator.character):
                    self.reduce_recast(simulator, self.value(self.PASSIVE_REDUCTION), imagine)

    def on_use(self, simulator):
        last = self._last(simulator.state)
        previous = last.skill
        kind = None if previous is None else previous.skill_type
        form = {"mastery": "divine", "ultimate": "gale", "imagine": "beat"}.get(kind, "storm")
        last.form = form
        _, reduction = self.FORMS[form]
        if reduction:
            self.reduce_recast(simulator, self.recast * reduction)
        if form == "gale":
            simulator.buff_manager.refresh(self.Buff(self), self.GALE_DURATION)
        elif form == "beat":
            other_recast = getattr(previous, "charge_time", 0) or previous.recast
            self.reduce_recast(
                simulator, other_recast * self.value(self.BEAT_REDUCTION), previous,
            )

    def attacks_for(self, simulator):
        hit, _ = self.FORMS[self._last(simulator.state).form]
        return (hit.attack(self.refine),)

    def active_final(self, context, buff):
        context.final_stat.dmg_bonus += self.value(self.GALE_DMG) * buff.strength

    def effect_active(self, battle_state):
        return False


class Gatogriff(Imagine):
    """ガトグリフ。現在の型のメインステータス+%（アクティブ・パッシブ）。
    被回復量は入れていない。"""

    name = "gatogriff"
    display_name = "ガトグリフ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_120
    DURATION = 15
    HITS = (Hit(grow(10.5, STEP_DAMAGE), 105, break_value=100),)
    ACTIVE = ((JOB_MAIN_STAT, grow(0.075, STEP_ACTIVE)),)
    PASSIVE = ((JOB_MAIN_STAT, grow(0.06, STEP_PASSIVE)),)
    PARTY_LOCKOUT = 60


class Aruna(Imagine):
    """アルーナ。パッシブの筋力/知力/敏捷+%だけ（アクティブは味方の復活）。"""

    name = "aruna"
    display_name = "アルーナ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_150
    PASSIVE = MAIN_STATS_PASSIVE


class Olvera(Imagine):
    """オルヴェラ。命中時に確率でサンダーシード（10秒）を付け、シードの付いた対象に
    ダメージを与えると魔法ダメージ（2秒に1回）。シード持ちの撃破によるリキャスト短縮は
    撃破のモデルが無いので入れていない。"""

    name = "olvera"
    display_name = "オルヴェラ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_120
    HITS = (Hit(grow(6.12, STEP_DAMAGE), 58, break_value=51),)
    PASSIVE = MAIN_STATS_PASSIVE
    SEED_CHANCE = grow(0.40, STEP_PASSIVE)
    SEED_DURATION = 10.0
    BURST = grow(1.05, STEP_DAMAGE)
    BURST_ICD = 2.0

    def on_hit(self, context, result, simulator):
        state = context.battle_state
        seed = state_of(state, self.state_key("seed"), lambda: [float("-inf")])
        if context.skill is self:
            if roll_chance(simulator, self.value(self.SEED_CHANCE), state, self.state_key("roll")):
                seed[0] = state.time + self.SEED_DURATION
            return
        if is_own_proc(context.skill, self) or state.time >= seed[0]:
            return
        if self.ready(state, "burst_icd", self.BURST_ICD):
            self.proc(simulator, "burst", self.value(self.BURST), fixed=10)

    def effect_active(self, battle_state):
        return False


class Tata(Imagine):
    """タータ。パッシブの筋力/知力/敏捷+%だけ（アクティブは撃破されない効果）。"""

    name = "tata"
    display_name = "タータ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_150
    PASSIVE = MAIN_STATS_PASSIVE


class Tina(Imagine):
    """ティナ。20秒間リキャスト速度+%（進行中のリキャストにも効く）。"""

    name = "tina"
    display_name = "ティナ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_150
    DURATION = 20
    ACTIVE = (("recast_speed", grow(0.50, STEP_ACTIVE)),)
    PASSIVE = MAIN_STATS_PASSIVE
    PARTY_LOCKOUT = 60


class _StackingBuff(ImagineBuff):
    """「N回ごとにスタック・上限の後は延長」を持つバフ（ロローラ・ボイス）。"""

    def __init__(self, imagine=None, strength=1.0):
        super().__init__(imagine, strength)
        self.hits = 0
        self.stacks = 0
        self.extensions = 0


def _spread_hits(hit, first, offsets):
    """1つの攻撃を等分し、発動の `first` 秒後から `offsets` 秒ずつ後に並べる（ヒットの時刻は縮まない）。"""
    return tuple(
        dataclasses.replace(piece, at=measured_at(IMAGINE_CAST_TIME, first + offset))
        for piece, offset in zip(split_hit(hit, len(offsets)), offsets)
    )


class Lolora(Imagine):
    """ロローラ。命中した対象への与ダメージアップ（20秒）。10回ダメージを与えるごとに
    追加アップ（5回まで）、上限の後は10回ごとに効果時間を3秒延長（5回まで）。
    ライフドレイン（与ダメージの1%でHP回復）つき。

    S4炎舞3分320紫の実測（4回の使用）に合わせたこと:
    - **5ヒット**（最初のヒットは発動の0.87秒後、そこから 0・0.41・1.19・1.30・1.36秒。倍率と固定値は等分。
      会心でない3ヒットの値がほぼ同じなので等分とした）
    - 与ダメージアップは2つに分かれている。**基本の分**（対象のバフ Time Tracking の期限）は最後（5つめ）のヒットから20秒で、
      延長されない（`BaseBuff`。82.10秒のクロスは2つめと3つめのヒットの間に当たり、基本の分が乗っていなかった）。**スタックの分**（対象のバフ Enchantment）は最後のヒットから20秒に、延長3秒×5回が足される
      （`Buff`。使用から最後のヒット＋20秒）。実測で基本の分が切れた後（最後のヒットの20秒後から）ラッシュ・クロスの値が計算より
      1/1.10〜1/1.14 低く、Enchantment は最後のヒット＋35秒で消えていた
    - ロローラ自身のヒットには与ダメージアップが乗らない（会心でない1・3・5ヒット目が 31.9k/32.2k/32.9k）
    """

    name = "lolora"
    display_name = "ロローラ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_120
    CHARGES = 2
    DURATION = 20
    # 発動から最初のヒットまで0.87秒、そこからの各ヒットの秒（S4炎舞3分320紫の4回の平均）
    FIRST_HIT = 0.87
    HIT_OFFSETS = (0.0, 0.41, 1.19, 1.30, 1.36)
    HITS = _spread_hits(Hit(grow(15.0, STEP_DAMAGE), 149, break_value=100), FIRST_HIT, HIT_OFFSETS)
    PASSIVE = MAIN_STATS_PASSIVE
    DMG = grow(0.10, STEP_ACTIVE)
    PER_STACK = grow(0.012, STEP_ACTIVE)
    HITS_PER_STACK = 10
    MAX_STACKS = 5
    MAX_EXTENSIONS = 5
    EXTENSION = 3.0
    DRAIN = 0.01

    class Buff(_StackingBuff):
        """スタックと延長の分（使用から最後のヒット＋20秒。延長あり）。"""

        def __init__(self, imagine=None, strength=1.0):
            super().__init__(imagine, strength)
            self.own_hits = 0   # このバフの間に当たった自分のヒット（最後のヒットで基本の分が付く）

    class BaseBuff(ImagineBuff):
        """基本の分（自分のヒットのたびに20秒に付け直す。延長しない）。"""

        affects_recast_speed = False

        def modify_active_raw(self, context):
            pass

        def modify_active_final(self, context):
            imagine = self.imagine
            if context.skill.name != imagine.name:
                context.final_stat.dmg_bonus += imagine.value(imagine.DMG) * self.strength

    def on_use(self, simulator):
        # スタックの分は最後のヒットから20秒（延長は on_hit）。基本の分は自分のヒットで付く
        last_hit = self.FIRST_HIT + self.HIT_OFFSETS[-1]
        simulator.buff_manager.refresh(type(self).Buff(self), self.duration + last_hit)

    def active_final(self, context, buff):
        if context.skill.name == self.name:
            return
        context.final_stat.dmg_bonus += buff.stacks * self.value(self.PER_STACK) * buff.strength

    def on_hit(self, context, result, simulator):
        active = self.active_buff(context.battle_state)
        if context.skill is self:
            # 基本の分は最後のヒットから20秒（バフが無ければヒットのたびに付け直す）
            if active is None:
                simulator.buff_manager.refresh(type(self).BaseBuff(self), self.duration)
            else:
                active.modifier.own_hits += 1
                if active.modifier.own_hits == len(self.HITS):
                    simulator.buff_manager.refresh(type(self).BaseBuff(self), self.duration)
        if active is None:
            return
        buff = active.modifier
        if result.damage > 0:
            simulator.gain_resource("hp", result.damage * self.DRAIN, source=self)
        buff.hits += 1
        if buff.hits % self.HITS_PER_STACK:
            return
        if buff.stacks < self.MAX_STACKS:
            buff.stacks += 1
        elif buff.extensions < self.MAX_EXTENSIONS:
            buff.extensions += 1
            self.extend_buff(simulator, active, self.EXTENSION)


class Boyce(Imagine):
    """ボイス。攻撃力アップ（20秒）。特殊攻撃のたびに追加アップ（5スタック）、上限で攻撃速度・
    詠唱速度のボーナス。上限の後は特殊攻撃のたびに速度のボーナスを3秒延長
    （5回まで。攻撃力アップの効果時間は延びない）。"""

    name = "boyce"
    display_name = "ボイス"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_120
    CHARGES = 2
    DURATION = 20
    element = "ice"
    HITS = (Hit(grow(10.5, STEP_DAMAGE), 105, break_value=100),)
    PASSIVE = MAIN_STATS_PASSIVE
    ATK = grow(0.08, STEP_ACTIVE)
    PER_STACK = grow(0.01, STEP_ACTIVE)
    ATTACK_SPEED = grow(0.05, STEP_ACTIVE)
    CHANT_SPEED = grow(0.10, STEP_ACTIVE)
    MAX_STACKS = 5
    MAX_EXTENSIONS = 5
    EXTENSION = 3.0

    class Buff(_StackingBuff):
        atk_until = None   # 攻撃力アップの切れる時刻（延長したときだけ。None ならバフと同じ）

    def active_raw(self, context, buff):
        stat = context.working_stat
        if buff.atk_until is None or context.battle_state.time < buff.atk_until:
            add_adaptive_atk_up(
                context, (self.value(self.ATK) + buff.stacks * self.value(self.PER_STACK)) * buff.strength
            )
        if buff.stacks >= self.MAX_STACKS:
            stat.attack_speed_bonus += self.value(self.ATTACK_SPEED) * buff.strength
            stat.chant_speed_bonus += self.value(self.CHANT_SPEED) * buff.strength

    def on_cast(self, skill, simulator):
        if skill.skill_type != "special" or not is_pressed_class_skill(skill):
            return
        active = self.active_buff(simulator.state)
        if active is None:
            return
        buff = active.modifier
        if buff.stacks < self.MAX_STACKS:
            buff.stacks += 1
        elif buff.extensions < self.MAX_EXTENSIONS:
            buff.extensions += 1
            if buff.atk_until is None:
                buff.atk_until = active.expire_time
            self.extend_buff(simulator, active, self.EXTENSION)


class Farfalla(Imagine):
    """ファルファラ。領域（15秒）の中で自身がダメージを与えると、自身の防御力に比例する
    ダメージを追加（1秒に1回。常に領域の中にいるものとする）。最終ダメージ軽減・剛体・
    被ダメージ時のリキャスト短縮は入れていない。倍率の「+シーズンLv×1%」のシーズンLvは
    `SEASON_LEVEL`（未入力で0）。"""

    name = "farfalla"
    display_name = "ファルファラ"
    rarity = SPECIAL_GOLD
    RECAST = RECAST_90
    DURATION = 15
    PASSIVE = MAIN_STATS_PASSIVE
    RATIO = grow(2.0, STEP_ACTIVE)
    PER_LEVEL = grow(0.01, STEP_ACTIVE)

    def on_hit(self, context, result, simulator):
        if is_own_proc(context.skill, self) or not self.effect_active(context.battle_state):
            return
        if self.ready(context.battle_state, "defense_icd", 1.0):
            ratio = self.value(self.RATIO) + SEASON_LEVEL * self.value(self.PER_LEVEL)
            self.proc(simulator, "defense_strike", ratio, scaling="defense")


# ======================================================================
# ボス（金）
# ======================================================================
class Predator(Imagine):
    """プレデター。パッシブ: マスタリースキルがダメージを与えると攻撃力アップ（5秒）。
    スタック数はファスト10%につき1（上限7——「ファスト10%につき+1スタック」をこう読んだ。仮）。
    アクティブ: 器用さ5%ごとに1スタックあたりの攻撃力が追加（1スタックあたりの上限あり）。"""

    name = "predator"
    display_name = "プレデター"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (BOSS_HIT,)
    ATK = grow(0.012, STEP_PASSIVE)
    MAX_STACKS = 7
    STACK_DURATION = 5.0
    ACTIVE_PER_MASTERY = grow(0.002, STEP_ACTIVE)
    ACTIVE_CAP = grow(0.024, STEP_ACTIVE)

    def on_hit(self, context, result, simulator):
        if context.skill.skill_type == "mastery":
            until = state_of(context.battle_state, self.state_key("until"), lambda: [0.0])
            until[0] = context.battle_state.time + self.STACK_DURATION

    def modify_settled(self, context):
        state = context.battle_state
        until = state_of(state, self.state_key("until"), lambda: [0.0])
        if state.time >= until[0]:
            return
        stat = context.final_stat
        stacks = min(self.MAX_STACKS, math.floor(stat.fast / 0.10 + 1e-9))
        per_stack = self.value(self.ATK)
        if self.effect_active(state):
            per_stack += min(
                math.floor(stat.mastery / 0.05 + 1e-9) * self.value(self.ACTIVE_PER_MASTERY),
                self.value(self.ACTIVE_CAP),
            )
        add_final_atk_up(context, stacks * per_stack)


class FrenziedOverlord(Imagine):
    """狂悖の覇者。前回と違うクラススキル（通常攻撃は除く）を使うたびに属性ボーナスが
    1スタック（5まで）。同じスキルを続けると消える。上限の後10秒はスタックが変わらず、
    終わると消える。アクティブ中（20秒）は上限で効果2倍。

    「属性ボーナス」は全属性ボーナスへ足す（仮）。
    """

    name = "frenzied_overlord"
    display_name = "狂悖の覇者"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (BOSS_HIT,)
    PER_STACK = grow(0.016, STEP_PASSIVE)
    MAX_STACKS = 5
    LOCK = 10.0

    class _Stacks:
        def __init__(self):
            self.count = 0
            self.last = None
            self.locked_until = None

    def _stacks(self, battle_state):
        stacks = state_of(battle_state, self.state_key("stacks"), self._Stacks)
        if stacks.locked_until is not None and battle_state.time >= stacks.locked_until:
            stacks.count = 0
            stacks.locked_until = None
        return stacks

    def on_cast(self, skill, simulator):
        if not is_pressed_class_skill(skill, include_basic=False):
            return
        state = simulator.state
        stacks = self._stacks(state)
        if stacks.locked_until is not None:
            stacks.last = skill.name
            return
        if skill.name == stacks.last:
            stacks.count = 0
        else:
            stacks.count += 1
            if stacks.count >= self.MAX_STACKS:
                stacks.count = self.MAX_STACKS
                stacks.locked_until = state.time + self.LOCK
        stacks.last = skill.name

    def passive_final(self, context):
        state = context.battle_state
        if self.effect_active(state):
            amount = self.MAX_STACKS * self.value(self.PER_STACK) * 2
        else:
            amount = self._stacks(state).count * self.value(self.PER_STACK)
        context.final_stat.all_element_bonus += amount


class ClockGazer(Imagine):
    """クロックゲイザー。エリア（15秒）の中で攻撃力・攻撃速度・詠唱速度アップ（自身は2.5倍。
    常にエリアの中にいるものとする）。パッシブ（回復スキルで発動）は入れていない。"""

    name = "clock_gazer_imagine"
    display_name = "クロックゲイザー"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 15
    HITS = (Hit(grow(10.5, STEP_DAMAGE), 105, break_value=93),)
    SELF = 2.5
    ACTIVE = (
        (ADAPTIVE_ATK_UP, scaled(grow(0.03, STEP_ACTIVE), SELF)),
        ("attack_speed_bonus", scaled(grow(0.03, STEP_ACTIVE), SELF)),
        ("chant_speed_bonus", scaled(grow(0.06, STEP_ACTIVE), SELF)),
    )


class PassFang(Imagine):
    """峠の牙。ダメージだけ（物理防御力・最大HP・強壮・絶境逢生は防御の効果）。"""

    name = "pass_fang"
    display_name = "峠の牙"
    rarity = GOLD
    RECAST = RECAST_120
    HITS = (BOSS_HIT,)


class BloodBowl(Imagine):
    """ブラッドバウル。アクティブ（20秒）: クラススキルと幸運効果のダメージに攻撃力のX%を
    追加（`FinalStat.extra_atk_ratio`。倍率に足す）。パッシブ: クラススキルが10回ダメージを
    与えるたび、次のダメージに範囲ダメージを追加。"""

    name = "blood_bowl"
    display_name = "ブラッドバウル"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (BOSS_HIT,)
    EXTRA = grow(0.39, STEP_ACTIVE)
    BURST = grow(1.6, STEP_PASSIVE)
    EVERY = 10

    class _Count:
        def __init__(self):
            self.hits = 0
            self.armed = False

    def active_final(self, context, buff):
        skill = context.skill
        if is_class_skill(skill) or skill.luck_effect:
            context.final_stat.extra_atk_ratio += self.value(self.EXTRA) * buff.strength

    def on_hit(self, context, result, simulator):
        skill = context.skill
        if is_own_proc(skill, self):
            return
        count = state_of(context.battle_state, self.state_key("count"), self._Count)
        if count.armed:
            count.armed = False
            self.proc(simulator, "burst", self.value(self.BURST), target_tag="area")
        if is_class_skill(skill):
            count.hits += 1
            if count.hits >= self.EVERY:
                count.hits = 0
                count.armed = True


class RagingGold(Imagine):
    """猛る金色。バリア（15秒。被ダメージのモデルが無いので時間いっぱい残る）を持つ間、
    ダメージを与えると雷撃（0.5秒に1回・雷属性）。バリアそのものは入れていない。

    雷撃はバリアの保持者の攻撃で出る（味方が使ったバリアでも、自分の攻撃で自分の攻撃力の雷撃）ので、
    バフ自身も `on_hit` を持つ。装備しているときはイマジン本体の `on_hit` と2回呼ばれるが、
    0.5秒のクールダウンを共有しているので雷撃は1回しか出ない。"""

    class Buff(ImagineBuff):
        def on_hit(self, context, result, simulator):
            self.imagine.on_hit(context, result, simulator)

    name = "raging_gold"
    display_name = "猛る金色"
    rarity = GOLD
    target_tag = "single"
    RECAST = RECAST_120
    DURATION = 15
    LIGHTNING = grow(0.12, STEP_DAMAGE)

    def on_hit(self, context, result, simulator):
        if is_own_proc(context.skill, self) or not self.effect_active(context.battle_state):
            return
        if self.ready(context.battle_state, "lightning_icd", 0.5):
            self.proc(
                simulator, "lightning", self.value(self.LIGHTNING), fixed=5, element="thunder",
            )


class FrostOgre(Imagine):
    """フロストオーガ。ブレイク効率（アクティブ・パッシブ）は入れていない（ブレイクのモデルが無い）。"""

    name = "frost_ogre"
    display_name = "フロストオーガ"
    rarity = GOLD
    RECAST = RECAST_120
    HITS = (Hit(grow(15.0, STEP_DAMAGE), 150, break_value=15000),)


class FlameOgre(Imagine):
    """フレイムオーガ。パッシブの耐久力+%（最大HPに効く）。回復・バリア・被回復力は入れていない。"""

    name = "flame_ogre"
    display_name = "フレイムオーガ"
    rarity = GOLD
    RECAST = RECAST_120
    HITS = (Hit(grow(11.97, STEP_DAMAGE), 119, break_value=77),)
    PASSIVE = (("endurance_up", grow(0.05, STEP_PASSIVE)),)


class GhostCrabSpider(Imagine):
    """ゴーストカニクモ。器用さアップ（率。`WorkingStat.mastery_bonus`）と器用さ+N。"""

    name = "ghost_crab_spider"
    display_name = "ゴーストカニクモ"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(15.0, STEP_DAMAGE_B), 150, break_value=100),)
    ACTIVE = (("mastery_bonus", grow(0.10, STEP_ACTIVE)),)
    PASSIVE = (("mastery_raw", grow(35840, STEP_PASSIVE)),)


class ForeignBanditChief(LuckEffectImagine):
    """異国の山賊長ヒグマ。アクティブは攻撃力アップ（自身の値。15秒）。パッシブは幸運の一撃で
    燃焼（5秒・火属性物理）。燃焼は1秒ごとに1回のダメージ、付け直すと5秒に戻る（仮）。"""

    name = "foreign_bandit_chief"
    display_name = "異国の山賊長ヒグマ"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 15
    ACTIVE = ((ADAPTIVE_ATK_UP, grow(0.15, STEP_ACTIVE)),)
    BURN = grow(0.291, STEP_PASSIVE)
    BURN_DURATION = 5.0
    BURN_INTERVAL = 1.0
    LUCK_ICD = 0.0

    def fire_luck_effect(self, simulator):
        state = simulator.state
        burn = state_of(state, self.state_key("burn"), lambda: {"until": 0.0, "ticking": False})
        burn["until"] = state.time + self.BURN_DURATION
        if burn["ticking"]:
            return
        burn["ticking"] = True
        ratio = self.value(self.BURN)

        def tick(sim):
            if sim.state.time > burn["until"] + 1e-9 or sim.events.empty():
                burn["ticking"] = False
                return False
            self.proc(sim, "burn", ratio, luck_effect=True, element="fire")
            return True

        simulator.schedule_periodic(self.BURN_INTERVAL, tick)


class VenomineNest(Imagine):
    """ヴェノミーンの巣。爆発と持続ダメージ（8秒。1秒ごと——仮）。攻撃ごとに対象へ脆弱を付け、
    自身は与ダメージアップ（脆弱と合わせて自身の値を与ダメージへ。仮）。"""

    name = "venomine_nest"
    display_name = "ヴェノミーンの巣"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 8
    HITS = (Hit(grow(1.5, STEP_DAMAGE_B), 15, break_value=10),) + tuple(
        Hit(grow(0.94, STEP_DAMAGE_B), 9, break_value=6, delay=float(i)) for i in range(1, 9)
    )
    ACTIVE = (("dmg_bonus", grow(0.08, STEP_ACTIVE)),)
    PASSIVE = MAIN_STATS_PASSIVE


class MukuBoss(Imagine):
    name = "muku_boss"
    display_name = "ムークボス"
    rarity = GOLD
    RECAST = RECAST_90
    CHARGES = 2
    DURATION = 20
    # 発動から1ヒット目まで1.67秒（実測）。発動時間（次のスキルを使えるまで）より後に当たる。
    # 1回の発動で2ヒット（実測）。5体のかかしの1分間の実測で、2ヒット目は1.30秒後、
    # 値は 約3:7（会心でない 29.8k と 71.4k、30.7k と 71.6k）。合計の倍率・固定値をこの比で分ける
    HITS = tuple(
        Hit(tuple(r * share for r in grow(10.0, STEP_DAMAGE)), 100 * share,
            break_value=100 * share, at=measured_at(IMAGINE_CAST_TIME, 1.67 + offset))
        for share, offset in ((0.3, 0.0), (0.7, 1.30))
    )
    # 当たった敵がほぼ同じ値（測定していない6体目も含む6体）で、単体タグの減り方ではない。
    # 6体の値が範囲タグの4体81.2%・5体71.8%を「a+b÷体数」で伸ばした65.5%と合う（属性なしの計算と0.3%）
    target_tag = "area"
    ACTIVE = (
        ("crit_raw", grow(22400, STEP_ACTIVE)),
        ("dmg_crit", grow(0.20, STEP_ACTIVE)),
    )
    PASSIVE = (("dmg_crit", grow(0.10, STEP_PASSIVE)),)


class IronFang(Imagine):
    """鉄牙。ダメージだけ（重傷・剛体・全属性ダメージ軽減は入れていない）。"""

    name = "iron_fang"
    display_name = "鉄牙"
    rarity = GOLD
    RECAST = RECAST_120
    HITS = (BOSS_HIT,)


# 嵐のキングゴブリンの5凸で幸運効果が発動する「平原のバトルイマジン」
# （変異ミーンは実装対象外）
PLAINS_IMAGINES = {
    "foreign_bandit_chief": ForeignBanditChief,
    "goblin_archer": GoblinArcher,
    "gilmy_hunter": GilmyHunter,
}


class StormGoblinKing(LuckEffectImagine):
    """嵐のキングゴブリン。アクティブ（20秒）は幸運と「幸運効果」のダメージアップ、パッシブは
    幸運の一撃で流星（0.3秒に1回）。

    5凸: 流星1回ごとにアクティブのリキャスト-0.5秒（1秒に1回）。アクティブ中は解放済みの平原の
    イマジンの幸運効果もすべて発動する。どれを解放済みかは装備から分からないので、
    `plains` に `(名前, 凸)` の並びで渡す（`.skill("storm_goblin_king", plains=(("goblin_archer", 5),))`。
    既定は無し）。装備しているものは自分で発動するので重ねない。
    """

    name = "storm_goblin_king"
    display_name = "嵐のキングゴブリン"
    rarity = GOLD
    RECAST = RECAST_150
    DURATION = 20
    HITS = (Hit(grow(10.5, STEP_DAMAGE), 105, break_value=100),)
    ACTIVE = (("luck_raw", grow(22400, STEP_ACTIVE)),)
    LUCK_EFFECT = grow(0.16, STEP_ACTIVE)
    METEOR = grow(0.224, STEP_PASSIVE)
    LUCK_ICD = 0.3
    G5_REDUCTION = 0.5

    def __init__(self, refine=None, plains=()):
        for name, _ in plains:
            if name not in PLAINS_IMAGINES:
                raise ValueError(
                    f"{name!r} is not a plains imagine. available: {sorted(PLAINS_IMAGINES)}"
                )
        self.plains = tuple(plains)
        self._plains_instances = None

    def active_final(self, context, buff):
        if context.skill.luck_effect:
            context.final_stat.dmg_bonus += self.value(self.LUCK_EFFECT) * buff.strength

    def fire_luck_effect(self, simulator):
        self.proc(simulator, "meteor", self.value(self.METEOR), luck_effect=True)
        if self.refine == 5 and self.ready(simulator.state, "g5_icd", 1.0):
            self.reduce_recast(simulator, self.G5_REDUCTION)

    def on_hit(self, context, result, simulator):
        if not lucky_events(context, result, simulator, self.state_key("lucky")):
            return
        self.trigger_luck_effect(simulator)
        if self.refine == 5 and self.effect_active(context.battle_state):
            for plains in self._unequipped_plains(simulator.character):
                plains.trigger_luck_effect(simulator)

    def _unequipped_plains(self, character):
        if self._plains_instances is None:
            equipped = {s.name for s in character.skills or ()}
            self._plains_instances = tuple(
                PLAINS_IMAGINES[name](refine)
                for name, refine in self.plains if name not in equipped
            )
        return self._plains_instances


class ThunderOgre(Imagine):
    """サンダーオーガ。パッシブ: 10秒ごとに落雷（雷属性物理）。落雷のたびにアクティブの
    リキャスト-0.5〜2秒。被ダメージによる間隔の短縮・被ダメージ減少は入れていない。
    アクティブの引き寄せの時間は分からないので、ダメージはすぐに出る（仮）。"""

    name = "thunder_ogre"
    display_name = "サンダーオーガ"
    rarity = GOLD
    RECAST = RECAST_120
    HITS = (Hit(grow(10.5, STEP_DAMAGE), 105, break_value=100),)
    LIGHTNING = grow(0.373, STEP_PASSIVE)
    INTERVAL = 10.0
    REDUCTION = (0.5, 0.5, 0.5, 1.0, 1.0, 2.0)

    def on_battle_start(self, simulator):
        def strike(sim):
            # 落雷そのものがイベントを積むので、ほかに何も残っていなければ（戦闘が終わって
            # いれば）撃たずに止まる。撃ってから確かめると PeriodicEvent が永久に続く
            if sim.events.empty():
                return False
            self.proc(sim, "lightning", self.value(self.LIGHTNING), element="thunder", max_targets=1)
            self.reduce_recast(sim, self.value(self.REDUCTION))
            return True

        simulator.schedule_periodic(self.INTERVAL, strike)


class HeavenSky(Imagine):
    name = "heaven_sky"
    display_name = "ヘヴンスカイ"
    rarity = GOLD
    target_tag = "single"
    RECAST = RECAST_120
    DURATION = 20
    element = "ice"
    # 押してから当たるまで約1.39秒（S4炎舞3分5体の実測: ファストアップのバフ（押してから0.54秒とみた）からヒットまで
    # 0.81〜0.89秒。バフの記録の1.21秒のずれを直した値）。主対象が100%・ほかが38%で、単体タグの5体の割り振りと合う
    HITS = (dataclasses.replace(BOSS_HIT, at=measured_at(IMAGINE_CAST_TIME, 1.39)),)
    ACTIVE = (("fast_bonus", grow(0.10, STEP_ACTIVE)),)
    PASSIVE = (("fast_raw", grow(35840, STEP_PASSIVE)),)


class KingGilmy(Imagine):
    """キングギルミー。パッシブ: ダメージを与えると10%の確率でアクティブのリキャスト-5秒、
    さらに次のスキルで物理ダメージを1回追加（5秒に1回。短縮もこの間隔で数える——仮）。
    沈黙は入れていない。"""

    name = "king_gilmy"
    display_name = "キングギルミー"
    rarity = GOLD
    RECAST = RECAST_120
    element = "ice"
    HITS = (BOSS_HIT,)
    CHANCE = 0.10
    REDUCTION = 5.0
    ICD = 5.0
    EXTRA = grow(0.224, STEP_PASSIVE)

    def on_hit(self, context, result, simulator):
        state = context.battle_state
        if is_own_proc(context.skill, self):
            return
        armed = state_of(state, self.state_key("armed"), lambda: [False])
        if armed[0] or not cooldown_ready(state, self.state_key("icd")):
            return
        if roll_chance(simulator, self.CHANCE, state, self.state_key("roll")):
            self.ready(state, "icd", self.ICD)
            self.reduce_recast(simulator, self.REDUCTION)
            armed[0] = True

    def on_cast(self, skill, simulator):
        if skill is self or not (is_pressed_class_skill(skill) or skill.skill_type == "imagine"):
            return
        armed = state_of(simulator.state, self.state_key("armed"), lambda: [False])
        if armed[0]:
            armed[0] = False
            self.proc(simulator, "tide", self.value(self.EXTRA), max_targets=1)

    def effect_active(self, battle_state):
        return False


def cooldown_ready(battle_state, key):
    return cooldown(battle_state, key).ready(battle_state.time)


class _GoblinBuff(ImagineBuff):
    """キングゴブリンが呼んだゴブリンのバフ（ゴブリンごとに型を分けて重ならないようにする）。"""

    EFFECTS = ()

    def modify_active_raw(self, context):
        for target, values in self.EFFECTS:
            if is_raw_target(target):
                add_stat(context, target, self.imagine.value(values) * self.strength)

    def modify_active_final(self, context):
        for target, values in self.EFFECTS:
            if not is_raw_target(target):
                add_stat(context, target, self.imagine.value(values) * self.strength)


class _ArcherBuff(_GoblinBuff):
    EFFECTS = (("luck_raw", grow(17920, STEP_ACTIVE)), ("dmg_luck", grow(0.10, STEP_ACTIVE)))


class _ForestWarriorBuff(_GoblinBuff):
    EFFECTS = (("strength_up", grow(0.10, STEP_ACTIVE)),)


class _StormWarriorBuff(_GoblinBuff):
    EFFECTS = (("wind_element_bonus", grow(0.08, STEP_ACTIVE)),)


class _StormKingBuff(_GoblinBuff):
    EFFECTS = (("luck_raw", grow(22400, STEP_ACTIVE)),)

    def modify_active_final(self, context):
        if context.skill.luck_effect:
            context.final_stat.dmg_bonus += (
                self.imagine.value(StormGoblinKing.LUCK_EFFECT) * self.strength
            )


class _GuardDebuff(_GoblinBuff):
    """キングゴブリンの衛士の防御力ダウン。同じ効果は1つのみ有効なので、ゴブリン衛士（自分・味方）の
    防御力ダウンが付いていれば、それを超える分だけ足す（強い方だけが効く）。"""

    def modify_active_final(self, context):
        if context.character.job.damage_type != "physical":
            return
        other = 0.0
        for active in context.battle_state.active_modifiers:
            buff = active.modifier
            if isinstance(buff, GoblinGuard.Buff):
                other = max(other, buff.imagine.value(GoblinGuard.DEFENSE_DOWN) * buff.strength)
        amount = self.imagine.value(GoblinGuard.DEFENSE_DOWN)
        context.final_stat.defense_down += max(0.0, amount - other) * self.strength


class GoblinKing(Imagine):
    """キングゴブリン。ゴブリン1〜3体を呼び、それぞれのスキルを（キングゴブリンの凸で）使う:

    - ゴブリン衛士かゴブリン弓兵のどちらか（1/2ずつ——仮）を必ず
    - 森のゴブリンウォーリアーを確率で
    - 嵐のゴブリンウォーリアーを確率で（そのうち30%は嵐のキングゴブリン）

    期待値モードでは抽選せず、すべてのゴブリンを確率の重みで出す（攻撃は `damage_weight`、
    バフは強さ）。衛士のレジストは入れていない。パッシブは万能+N。
    """

    name = "goblin_king"
    display_name = "キングゴブリン"
    rarity = GOLD
    RECAST = RECAST_150
    PASSIVE = (("versatility_raw", grow(35840, STEP_PASSIVE)),)
    FOREST_CHANCE = (0.6, 0.8, 0.8, 1.0, 1.0, 1.0)
    STORM_CHANCE = (0.4, 0.6, 0.6, 0.8, 0.8, 1.0)
    STORM_KING_SHARE = 0.3
    BUFF_DURATION = 20
    GUARD_DURATION = 10
    # ゴブリン → (倍率, 固定値, バフの型, 効果時間)
    GOBLINS = {
        "guard": (grow(6.0, STEP_DAMAGE), 60, _GuardDebuff, GUARD_DURATION),
        "archer": (grow(9.0, STEP_DAMAGE), 88, _ArcherBuff, BUFF_DURATION),
        "forest_warrior": (grow(7.5, STEP_DAMAGE), 75, _ForestWarriorBuff, BUFF_DURATION),
        "storm_warrior": (grow(7.5, STEP_DAMAGE), 70, _StormWarriorBuff, BUFF_DURATION),
        "storm_king": (grow(10.5, STEP_DAMAGE), 105, _StormKingBuff, BUFF_DURATION),
    }

    def _summons(self, simulator):
        """(ゴブリン, 重み) の並び。"""
        forest = self.value(self.FOREST_CHANCE)
        storm = self.value(self.STORM_CHANCE)
        if simulator.accumulate_events:
            return [
                ("guard", 0.5), ("archer", 0.5), ("forest_warrior", forest),
                ("storm_warrior", storm * (1 - self.STORM_KING_SHARE)),
                ("storm_king", storm * self.STORM_KING_SHARE),
            ]
        rng = simulator.random(self.state_key("summon"))
        summons = [("guard" if rng.random() < 0.5 else "archer", 1.0)]
        if rng.random() < forest:
            summons.append(("forest_warrior", 1.0))
        if rng.random() < storm:
            king = rng.random() < self.STORM_KING_SHARE
            summons.append(("storm_king" if king else "storm_warrior", 1.0))
        return summons

    def on_use(self, simulator):
        for goblin, weight in self._summons(simulator):
            if weight <= 0:
                continue
            ratio, fixed, buff_type, duration = self.GOBLINS[goblin]
            self.proc(simulator, goblin, self.value(ratio), fixed=fixed, weight=weight,
                      target_tag="single" if goblin == "guard" else "area")
            simulator.buff_manager.refresh(buff_type(self, weight), duration)

    def effect_active(self, battle_state):
        return False


class Basilisk(Imagine):
    name = "basilisk"
    display_name = "バジリスク"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 10
    HITS = (Hit(grow(15.0, STEP_DAMAGE), 150, break_value=96),)
    ACTIVE = (("all_element_bonus", grow(0.05, STEP_ACTIVE)),)
    PASSIVE = MAIN_STATS_PASSIVE
    PARTY_LOCKOUT = 60


class GoblinWarlord(Imagine):
    """ゴブリンウォーロード。マスタリースキルのダメージアップ（回復は入れていない）。
    アクティブ中はマスタリースキルのダメージでこのスキルのリキャスト-0.3秒（1秒に1回）。"""

    name = "goblin_warlord"
    display_name = "ゴブリンウォーロード"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (BOSS_HIT,)
    ACTIVE = (("dmg_bonus@mastery", grow(0.22, STEP_ACTIVE)),)
    PASSIVE = (("dmg_bonus@mastery", grow(0.09, STEP_PASSIVE)),)
    REDUCTION = 0.3

    def on_hit(self, context, result, simulator):
        state = context.battle_state
        if context.skill.skill_type != "mastery" or not self.effect_active(state):
            return
        if self.ready(state, "reduction_icd", 1.0):
            self.reduce_recast(simulator, self.REDUCTION)


def _share(table, factor):
    """効果の表の値をすべて factor 倍する。"""
    return tuple((target, scaled(values, factor)) for target, values in table)


class GeniusCabbageKing(Imagine):
    """天才甘藍大王。パッシブは筋力/知力/敏捷+%と、10秒ごとにランダムで1つ付く効果
    （筋力/知力/敏捷+% / 万能 / 器用さ / ファスト / 全属性ダメージ の5つから）。
    アクティブ（20秒）はランダムの効果を+100〜150%。

    ランダムの効果はどれも足すだけなので、**5つを1/5ずつ常に**付けてある（平均としては同じ。
    戦闘開始から10秒の空白も無視）。アクティブの+100〜150%は平均の+125%。
    """

    name = "genius_cabbage_king"
    display_name = "天才甘藍大王"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (BOSS_HIT,)
    RANDOM = (
        (MAIN_STATS, grow(0.03, STEP_PASSIVE)),
        ("versatility_raw", grow(24640, STEP_PASSIVE)),
        ("mastery_raw", grow(24640, STEP_PASSIVE)),
        ("fast_raw", grow(24640, STEP_PASSIVE)),
        ("all_element_bonus", (0.0225, 0.0292, 0.0359, 0.0426, 0.0493, 0.056)),
    )
    ACTIVE_BOOST = 1.25
    PASSIVE = ((MAIN_STATS, grow(0.03, STEP_PASSIVE)),) + _share(RANDOM, 1 / len(RANDOM))
    ACTIVE = _share(RANDOM, ACTIVE_BOOST / len(RANDOM))


class KokuraiEscortCaptain(Imagine):
    """黒磊兵団の護衛隊長。アクティブは攻撃速度・詠唱速度、パッシブは究極スキルの
    リキャスト速度+%。"""

    name = "kokurai_escort_captain"
    display_name = "黒磊兵団の護衛隊長"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    element = "fire"
    HITS = (BOSS_HIT,)
    ACTIVE = (
        ("attack_speed_bonus", grow(0.10, STEP_ACTIVE)),
        ("chant_speed_bonus", grow(0.30, STEP_ACTIVE)),
    )
    PASSIVE = (("recast_speed@ultimate", grow(0.13, STEP_PASSIVE)),)


class RagingBeast(Imagine):
    """猛る獣。臣獣の攻撃力（アクティブ・パッシブ）は臣獣を持つジョブが無いので入れていない。"""

    name = "raging_beast"
    display_name = "猛る獣"
    rarity = GOLD
    RECAST = RECAST_120
    HITS = (BOSS_HIT,)


class FlameHorn(Imagine):
    """炎角。

    パッシブ: 「絶対幸運」を持っている間は幸運+Nと幸運の一撃のダメージ倍率+%。絶対幸運は
    ダメージ型のマスタリースキルを3回使うと外れ、外れてから15秒で戻る（戦闘開始時は
    持っている——仮）。
    アクティブ（20秒）: 幸運の一撃で爆発（0.1秒に1回）し絶対幸運を得る。効果中に外れた
    絶対幸運は5秒で戻る。
    """

    name = "flame_horn"
    display_name = "炎角"
    rarity = GOLD
    RECAST = RECAST_120
    DURATION = 20
    HITS = (BOSS_HIT,)
    LUCK = grow(22400, STEP_PASSIVE)
    LUCK_DAMAGE = grow(0.08, STEP_PASSIVE)
    EXPLOSION = grow(0.50, STEP_DAMAGE)
    USES = 3
    COOLDOWN = 15.0
    ACTIVE_COOLDOWN = 5.0

    class _Absolute:
        def __init__(self):
            self.uses = FlameHorn.USES
            self.next_grant = None   # None なら持っている

    def _absolute(self, battle_state):
        absolute = state_of(battle_state, self.state_key("absolute"), self._Absolute)
        if absolute.next_grant is not None and battle_state.time >= absolute.next_grant:
            absolute.next_grant = None
            absolute.uses = self.USES
        return absolute

    def modify_raw(self, context):
        super().modify_raw(context)
        if self._absolute(context.battle_state).next_grant is None:
            context.working_stat.luck_raw += self.value(self.LUCK)
            context.working_stat.dmg_luck += self.value(self.LUCK_DAMAGE)

    def on_cast(self, skill, simulator):
        if skill.skill_type != "mastery" or not is_pressed_class_skill(skill):
            return
        if not (skill.attacks or skill.channel_attacks):
            return
        state = simulator.state
        absolute = self._absolute(state)
        if absolute.next_grant is not None:
            return
        absolute.uses -= 1
        if absolute.uses <= 0:
            cooldown = self.ACTIVE_COOLDOWN if self.effect_active(state) else self.COOLDOWN
            absolute.next_grant = state.time + cooldown

    def on_hit(self, context, result, simulator):
        state = context.battle_state
        if not self.effect_active(state):
            return
        if not lucky_events(context, result, simulator, self.state_key("lucky")):
            return
        if self.ready(state, "explosion_icd", 0.1):
            self.proc(simulator, "explosion", self.value(self.EXPLOSION), fixed=5, luck_effect=True)
            absolute = self._absolute(state)
            absolute.next_grant = None
            absolute.uses = self.USES


GOLD_IMAGINES = (
    Denvel,
    Igoleus,
    GensaiNappo,
    Gatogriff,
    Predator,
    FrenziedOverlord,
    ClockGazer,
    PassFang,
    BloodBowl,
    Aruna,
    Olvera,
    Tata,
    Tina,
    Lolora,
    Boyce,
    Farfalla,
    RagingGold,
    FrostOgre,
    FlameOgre,
    GhostCrabSpider,
    ForeignBanditChief,
    VenomineNest,
    MukuBoss,
    IronFang,
    StormGoblinKing,
    ThunderOgre,
    HeavenSky,
    KingGilmy,
    GoblinKing,
    Basilisk,
    GoblinWarlord,
    GeniusCabbageKing,
    KokuraiEscortCaptain,
    RagingBeast,
    FlameHorn,
)
