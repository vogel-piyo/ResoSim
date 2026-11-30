"""パワーコア（モジュールの効果）の定義。

数値の出典は https://blueprotocol-fan.com/sr-module/ （Lv1~6 と、それが有効になる
リンクレベルの閾値 +1/+4/+8/+12/+16/+20）。`VALUES` の並びは Lv1→Lv6。

**回復・防御の効果は未実装**（このシミュレーターはDPSを見るもので、被ダメージ・
軽減・味方への回復のモデルを持たない）。該当するコアも数値ステータスの行だけは
入れてあり、何を落としているかは各クラスの docstring に書いてある。
"""

from game_data.battle_helpers import add_stacks, count_active, roll_chance, target_is_elite
from game_data.modules.module import (
    ADAPTIVE_ATK,
    ADAPTIVE_ATK_UP,
    ADAPTIVE_MAIN_STAT,
    Module,
    _resolve_field,
)
from model.modifier import Modifier


# ---------------------------------------------------------------- 基礎ステータス系

class DamageTypeBoost(Module):
    """「物理/魔法ダメージ+X%」（`_type_damage`）を、`Job.damage_type` が
    `DAMAGE_TYPE` と同じジョブにだけ足すコア。"""

    DAMAGE_TYPE = None

    def modify_final(self, context):
        if context.character.job.damage_type == self.DAMAGE_TYPE:
            context.final_stat.dmg_bonus += self.value("_type_damage")

class StrengthBoost(Module):
    """筋力強化（力量加持）"""

    name = "strength_boost"
    display_name = "筋力強化"

    VALUES = {
        "atk":            (5, 10, 15, 20, 25, 30),
        "strength":       (0, 0, 10, 20, 30, 40),
        "defense_ignore": (0, 0, 0, 0, 0.115, 0.188),
    }


class AgilityBoost(DamageTypeBoost):
    """敏捷強化（敏捷加持）

    「物理ダメージ+X%」は専用フィールドが無いので `dmg_bonus` に寄せている
    （装備の物理/魔法ダメージと同じ扱い）。**物理のジョブにだけ**乗る
    （`DamageTypeBoost`）。
    """

    name = "agility_boost"
    display_name = "敏捷強化"

    DAMAGE_TYPE = "physical"

    VALUES = {
        "atk":          (5, 10, 15, 20, 25, 30),
        "agility":      (0, 0, 10, 20, 30, 40),
        "_type_damage": (0, 0, 0, 0, 0.036, 0.06),   # 物理ダメージ
    }


class IntellectBoost(DamageTypeBoost):
    """知力強化（智力加持）

    「魔法ダメージ+X%」は `AgilityBoost` の物理ダメージと同じく `dmg_bonus` で、
    **魔法のジョブにだけ**乗る。
    """

    name = "intellect_boost"
    display_name = "知力強化"

    DAMAGE_TYPE = "magic"

    VALUES = {
        "atk_magic":    (5, 10, 15, 20, 25, 30),
        "intellect":    (0, 0, 10, 20, 30, 40),
        "_type_damage": (0, 0, 0, 0, 0.036, 0.06),   # 魔法ダメージ
    }


class SpecialDamageBoost(Module):
    """特攻ダメージ強化（特攻伤害加持）

    Lv5/Lv6 の効果「特殊攻撃の属性ダメージ+7.2%/+12%」は `skill_element_bonus` で、
    スキル種別が特殊攻撃（`skill_type == "special"`）のときだけ乗る。

    出典の表は Lv6 の行が Lv5 と同じ数値になっているが、実際の Lv6 は
    +30/+40/+12%（確認済み）。
    """

    name = "special_damage_boost"
    display_name = "特攻ダメージ強化"

    SKILL_TYPE = "special"

    VALUES = {
        ADAPTIVE_ATK:       (5, 10, 15, 20, 25, 30),
        ADAPTIVE_MAIN_STAT: (0, 0, 10, 20, 30, 40),
        "_special_element": (0, 0, 0, 0, 0.072, 0.12),
    }

    def modify_final(self, context):
        if context.skill.skill_type == self.SKILL_TYPE:
            context.final_stat.skill_element_bonus += self.value("_special_element")


class EliteStrike(Module):
    """精鋭打撃（精英打击）

    「精鋭以上の対象へのダメージ+X%」は対象が精鋭以上のときだけ（`battle_helpers.target_is_elite`。
    対象のモデルが無ければ常時ON。アビリティ「焚攻」と同じ扱い）。
    """

    name = "elite_strike"
    display_name = "精鋭打撃"

    VALUES = {
        ADAPTIVE_ATK:       (5, 10, 15, 20, 25, 30),
        ADAPTIVE_MAIN_STAT: (0, 0, 10, 20, 30, 40),
        "_elite_dmg":       (0, 0, 0, 0, 0.039, 0.066),
    }

    def modify_final(self, context):
        if target_is_elite(context.battle_state):
            context.final_stat.dmg_bonus += self.value("_elite_dmg")


# ---------------------------------------------------------------- 回復系（効果は未実装）

class SpecialHealBoost(Module):
    """特攻回復強化（特攻治疗加持）

    Lv5/Lv6 の「特殊攻撃回復+7.2%/+12%」は**未実装**（回復のモデルが無い）。
    """

    name = "special_heal_boost"
    display_name = "特攻回復強化"

    VALUES = {
        "atk_magic": (5, 10, 15, 20, 25, 30),
        "intellect": (0, 0, 10, 20, 30, 40),
    }


class MasteryHealBoost(Module):
    """マスタリー回復強化（专精治疗加持）

    Lv5/Lv6 の「マスタリースキル回復+7.2%/+12%」は**未実装**（回復のモデルが無い）。
    """

    name = "mastery_heal_boost"
    display_name = "マスタリー回復強化"

    VALUES = {
        "atk_magic": (5, 10, 15, 20, 25, 30),
        "intellect": (0, 0, 10, 20, 30, 40),
    }


# ---------------------------------------------------------------- 防御系（効果は未実装）

class MagicResist(Module):
    """魔法耐性（抵御魔法）

    Lv5/Lv6 の「魔法軽減+3.6%/+6%」は**未実装**（被ダメージのモデルが無い）。
    """

    name = "magic_resist"
    display_name = "魔法耐性"

    VALUES = {
        "endurance": (30, 60, 90, 120, 150, 180),
        "hp_up":     (0, 0, 0.01, 0.02, 0.03, 0.04),
    }


class PhysicalResist(Module):
    """物理耐性（抵御物理）

    「物理防御力+80~+480」と Lv5/Lv6 の「物理軽減+3.6%/+6%」は**未実装**
    （防御力はダメージ計算で使われておらず、`WorkingStat` に受け皿も無い）。
    """

    name = "physical_resist"
    display_name = "物理耐性"

    VALUES = {
        "atk_all_element": (0, 0, 5, 10, 15, 20),
    }


# ---------------------------------------------------------------- 集中系

class ChantFocus(Module):
    """集中・詠唱（施法专注）"""

    name = "chant_focus"
    display_name = "集中・詠唱"

    VALUES = {
        ADAPTIVE_ATK:        (5, 10, 20, 30, 40, 50),
        "chant_speed_bonus": (0, 0, 0, 0, 0.072, 0.12),
    }


class AttackSpeedFocus(Module):
    """集中・攻撃速度（攻速专注）

    スキル種別を問わない攻撃速度なので `WorkingStat.attack_speed_bonus` へ積む
    （`modify_final` で `attack_speed` に足すとスキル種別ごとの分として扱われ、
    ステータス画面に相当する `general_attack_speed` に入らない）。
    """

    name = "attack_speed_focus"
    display_name = "集中・攻撃速度"

    VALUES = {
        ADAPTIVE_ATK:         (5, 10, 20, 30, 40, 50),
        "attack_speed_bonus": (0, 0, 0, 0, 0.036, 0.06),
    }


class CritFocus(Module):
    """集中・会心（暴击专注）

    Lv5/Lv6 の「会心回復+7.1%/+12%」は**未実装**（回復のモデルが無い）。
    """

    name = "crit_focus"
    display_name = "集中・会心"

    VALUES = {
        "hp_bonus":             (300, 600, 900, 1200, 1500, 1800),
        "all_element_strength": (0, 0, 20, 40, 60, 80),
        "dmg_crit":             (0, 0, 0, 0, 0.071, 0.12),
    }


class LuckFocus(Module):
    """集中・幸運（幸运专注）

    Lv5/Lv6 の「幸運の一撃回復の倍率+3.7%/+6.2%」は**未実装**（回復のモデルが無い）。
    """

    name = "luck_focus"
    display_name = "集中・幸運"

    VALUES = {
        "hp_bonus":             (300, 600, 900, 1200, 1500, 1800),
        "all_element_strength": (0, 0, 20, 40, 60, 80),
        "dmg_luck":             (0, 0, 0, 0, 0.047, 0.078),
    }


# ---------------------------------------------------------------- 極系

class DamageAmpStack(Modifier):
    """極・ダメージ増強のバフ（1スタックにつき与ダメージ+X%）。

    タイマーはスタック全体で1つで、付くたびに（上限でも）効果時間が戻る
    （`battle_helpers.add_stacks`。アビリティの `SoulFlameStack` と同じ形）。
    """

    affects_recast_speed = False

    def __init__(self, amount, stacks=1):
        self.amount = amount
        self.stacks = stacks

    def modify_active_final(self, context):
        context.final_stat.dmg_bonus += self.amount * self.stacks


class KiwamiDamageAmp(Module):
    """極・ダメージ増強（极·伤害叠加）

    Lv5/Lv6: ダメージを与えたとき20%の確率で、その対象へ与えるダメージ
    +1.65%/+2.75%。最大4スタック、持続8秒。

    「その対象へ」は対象が1体しかいないので区別せず `dmg_bonus` に積む。
    抽選は `roll_chance`（期待値モードでは確率を積んで1に届くごとに1回）。
    """

    name = "kiwami_damage_amp"
    display_name = "極・ダメージ増強"

    CHANCE = 0.20
    DURATION = 8
    CAP = 4

    VALUES = {
        ADAPTIVE_ATK:       (10, 20, 30, 40, 50, 60),
        ADAPTIVE_MAIN_STAT: (0, 0, 20, 40, 60, 80),
        "_stack_dmg":       (0, 0, 0, 0, 0.0165, 0.0275),
    }

    def on_hit(self, context, result, simulator):
        amount = self.value("_stack_dmg")
        if not amount:
            return

        # 期待値モードで確率つき（damage_weight < 1）に必ず撃たれる発動は、実際には
        # その確率ぶんしか命中しないので、抽選の確率も同じ重みで割り引く。
        # 上限でも抽選する（当たれば効果時間が戻る）
        count = roll_chance(
            simulator, self.CHANCE * context.skill.damage_weight,
            simulator.state, "_kiwami_damage_amp",
        )
        add_stacks(simulator, DamageAmpStack, lambda n: DamageAmpStack(amount, n),
                   count, self.CAP, self.DURATION)


class KiwamiAdaptability(Module):
    """極・適応力（极·灵活身法）

    Lv5/Lv6: 戦闘開始後、移動速度+18%/+30%、攻撃力+6%/+10%。攻撃を受けると消失し、
    5秒間ダメージを受けなければ再獲得する。

    被ダメージのモデルが無いので、攻撃力+%は**付いている割合を掛けた平均**で常に足す
    （戦闘の状況 `game_data/allies.py` の `adaptability_uptime`。何も載っていなければ常時ON。
    ダメージは攻撃力にほぼ比例するので、付いたり消えたりする平均とほぼ同じになる）。
    移動速度は未実装。
    """

    name = "kiwami_adaptability"
    display_name = "極・適応力"

    VALUES = {
        ADAPTIVE_ATK:       (10, 20, 30, 40, 50, 60),
        ADAPTIVE_MAIN_STAT: (0, 0, 20, 40, 60, 80),
        "_atk_up":          (0, 0, 0, 0, 0.06, 0.10),
    }

    # 状況（味方の並び）は戦闘中に変わらないので、足す量は戦闘中ずっと同じ
    constant_raw = True

    def modify_raw(self, context):
        super().modify_raw(context)
        amount = self.value("_atk_up")
        uptime = 1.0
        for ally in context.character.allies:
            uptime *= getattr(ally, "adaptability_uptime", 1.0)
        if amount and uptime:
            field = _resolve_field(ADAPTIVE_ATK_UP, context.character.job)
            stat = context.working_stat
            setattr(stat, field, getattr(stat, field) + amount * uptime)


class KiwamiHpCondense(Module):
    """極・HP凝縮（极·生命凝聚）

    Lv5/Lv6 の「HPが50%を上回るとき、超過量5%につき回復量+0.66%/+1.1%」は
    **未実装**（回復量のモデルが無い）。
    """

    name = "kiwami_hp_condense"
    display_name = "極・HP凝縮"

    VALUES = {
        ADAPTIVE_ATK:       (10, 20, 30, 40, 50, 60),
        ADAPTIVE_MAIN_STAT: (0, 0, 20, 40, 60, 80),
    }


class KiwamiFirstAid(Module):
    """極・応急処置（极·急救措施）

    Lv5/Lv6 の回復オーラ（味方のHPを毎秒7.2%/12%回復）は**未実装**。
    """

    name = "kiwami_first_aid"
    display_name = "極・応急処置"

    VALUES = {
        "atk_magic": (10, 20, 30, 40, 50, 60),
        "intellect": (0, 0, 20, 40, 60, 80),
    }


class KiwamiLastStand(Module):
    """極・絶境守護（极·绝境守护）

    Lv5/Lv6 のダメージ軽減は**未実装**（被ダメージのモデルが無い）。
    """

    name = "kiwami_last_stand"
    display_name = "極・絶境守護"

    VALUES = {
        "hp_bonus": (600, 1200, 1800, 2400, 3000, 3600),
        "strength": (0, 0, 20, 40, 60, 80),
    }


class HpWaveStack(Modifier):
    """極・HP変動のバフ（最も高いステータス1つ +X）。

    「会心/器用さ/ファスト/万能/幸運のうち最も高いもの」は**変換後の率**で比べ、
    そこへ加算する（`FinalStat.add_to_highest_primary`。行き先は全部の効果を積んだ後に
    決まり、ファストなら速度、器用さなら属性ボーナスまで届く）——出典の「+6%」を
    率への加算と読んだもので、**仮**（生値への乗算という読み方もありうる）。
    """

    def __init__(self, amount):
        self.amount = amount

    def modify_active_final(self, context):
        context.final_stat.add_to_highest_primary(self.amount)


class KiwamiHpWave(Module):
    """極・HP変動（极·生命波动）

    Lv5/Lv6: 現在HPが変化すると、会心・器用さ・ファスト・万能・幸運のうち
    最も高いもの1つが +6%/+10%。持続5秒。

    HPの増減（`gain_resource`/`spend_resource`）を見てバフを付ける。スタックする
    効果ではないので、既に付いていれば付け直さない（＝**持続時間の更新はしない**。
    HPが動き続ける間はほぼ張りっぱなしになるので差は小さい）。

    木人ではHPがほとんど動かない（ラッシュのHP払いと回復だけ。付いているのはダメージの約3割）。
    実戦・攻撃してくるかかしではHPが常に変化するので、戦闘の状況 `real_combat`/`dummy_attacking`
    （`game_data/allies.py`。`keeps_hp_changing = True` を持つもの）が載っていれば
    **常時発動**として扱う。
    """

    name = "kiwami_hp_wave"
    display_name = "極・HP変動"

    DURATION = 5

    VALUES = {
        "hp_bonus":         (600, 1200, 1800, 2400, 3000, 3600),
        ADAPTIVE_MAIN_STAT: (0, 0, 20, 40, 60, 80),
        "_highest_stat":    (0, 0, 0, 0, 0.06, 0.10),
    }

    @staticmethod
    def _always_active(character):
        return any(getattr(ally, "keeps_hp_changing", False) for ally in character.allies)

    def modify_final(self, context):
        if self._always_active(context.character):
            amount = self.value("_highest_stat")
            if amount:
                context.final_stat.add_to_highest_primary(amount)

    def on_resource_gain(self, name, gained, simulator):
        # 自分の見ているリソース以外は名前で弾く（ハンドラの再入を防ぐ規約）
        if name == "hp" and gained > 0:
            self._refresh(simulator)

    def on_resource_spend(self, name, spent, simulator):
        if name == "hp" and spent > 0:
            self._refresh(simulator)

    def _refresh(self, simulator):
        if self._always_active(simulator.character):
            return
        amount = self.value("_highest_stat")
        if not amount:
            return
        if count_active(simulator.state, HpWaveStack):
            return
        simulator.buff_manager.add(HpWaveStack(amount), self.DURATION)


class KiwamiHpDrain(Module):
    """極・HP吸収（极·生命吸取）

    Lv5/Lv6 の「クラススキルのダメージの1.8%/3%を回復（最大HPの5%まで）」は
    **未実装**（回復の効果は入れないと決めている）。
    """

    name = "kiwami_hp_drain"
    display_name = "極・HP吸収"

    VALUES = {
        "atk":      (10, 20, 30, 40, 50, 60),
        "strength": (0, 0, 20, 40, 60, 80),
    }


class KiwamiLuckCrit(Module):
    """極・幸運会心（极·全队幸暴）

    Lv5/Lv6: パーティ全員の会心ダメージ+3.1%/+5.2%、幸運ダメージ+2%/+3.4%。
    **自身は2倍**なので、表に入れてあるのは倍にした後の値（+6.2%/+10.4%、+4%/+6.8%）。

    出典の Lv4 は「適応物理/魔法攻撃力+640」だが +40 の誤記（確認済み）。
    """

    name = "kiwami_luck_crit"
    display_name = "極・幸運会心"

    VALUES = {
        ADAPTIVE_ATK:       (10, 20, 30, 40, 50, 60),
        ADAPTIVE_MAIN_STAT: (0, 0, 20, 40, 60, 80),
        "dmg_crit":         (0, 0, 0, 0, 0.062, 0.104),
        "dmg_luck":         (0, 0, 0, 0, 0.04, 0.068),
    }
