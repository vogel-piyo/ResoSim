"""潜在心相晶（因子パターン）の共通部品。

8種の心相投影はほぼ同じ骨格を持つ:

    [固有効果]
      ├─ 分岐①（効果ノードの2択）
      ├─ 固定: 極性 / 恒常性 / クラス因子 / 実像因子（各1枠）
      ├─ 分岐②（効果ノードの2択）
      ├─ 固定: 極性
      ├─ 分岐③（恒常性 or クラス防御の枠）
      ├─ 固定: クラス因子
      ├─ 分岐④（効果ノード＋極性 or クラス因子の枠）
      ├─ 固定: 終盤の因子2枠
      ├─ 分岐⑤（時の秘薬／瞬間ブレスなど）
      └─ 固定: 最終ノード

`FactorPattern.branches` には**どちらかの側に、このシミュレーターで効く違い（効果か枠）が
あるものだけ**を載せる（幻夢の断罪と同じ。時の秘薬・瞬間ブレス・剛体・被弾/撃破が条件の効果の
2択は、どちらを選んでも結果が変わらないので最適化の探索を増やすだけになる）。

用語の対応: 共通攻撃＝極性（`POLARITY`）、共通防御＝恒常性（`STASIS`）、クラス防御＝`JOB_STASIS`、
第六感＝クラス因子（`JOB`）、真実＝実像因子（`REALITY`）。滅妄ダメージ＝`FinalStat.dmg_genmou`。

ここで作るパターンは**恒常性・クラス防御の枠もノードから与える**。
`CharacterBuilder.factor_capacity(FactorType.STASIS, ...)` で恒常性を直接足すと二重になるので、
新しいパターンでは使わないこと（幻夢の断罪のシナリオは従来どおり直接足している）。
"""

from game_data.factor_patterns.factor_node import FactorNode
from game_data.factors.factor_capacity import FactorCapacity
from game_data.factors.factor_type import FactorType
from game_data.skills.skill import Skill
from model.modifier import Modifier


def capacities(**amounts):
    """`capacities(POLARITY=1, JOB=1)` → `FactorCapacity` のタプル。"""
    return tuple(
        FactorCapacity(factor_type=FactorType[name], amount=amount)
        for name, amount in amounts.items()
    )


def node(id, display_name, *modifiers, **amounts):
    """効果（Modifier）と枠を持つ因子ノード。"""
    return FactorNode(
        id=id, display_name=display_name,
        modifiers=tuple(modifiers), capacities=capacities(**amounts),
    )


def has_node_modifier(character, modifier_type):
    """選んだ因子ノードに `modifier_type` の効果が入っているか（分岐の選択を固有効果から見る）。"""
    return any(isinstance(m, modifier_type) for m in character.factor_modifiers or ())


class InstantBreath(Modifier):
    """分岐⑤「瞬間ブレス」のうち計算に効く分: 戦闘時のスタミナ回復率+35/秒（ゲーム内で確認。185 → 220）。

    `skills/twin_striker_common.regenerate_stamina` が `STAMINA_REGEN_BONUS` を因子ノードの効果から足す。
    """

    STAMINA_REGEN_BONUS = 35


# ---------------------------------------------------------------- リンク効果

class LinkBonds(Modifier):
    """絆（リンク）効果のうち計算に効く分: 会心・ファスト・幸運・器用さ・万能のうち最も高い1項目
    +750（リンク12）+1250（リンク25）。

    滅妄強度・耐久力の分は入れていない（滅妄強度はダメージ計算に無く、耐久力は直接入力。
    幻夢の断罪の `Bonds` と同じ）。リンク35の専用効果は投影ごとの `*_EXCLUSIVE`。
    """

    def modify_raw(self, context):
        context.working_stat.add_to_highest_primary(2000)


def bonds_node(prefix):
    return node(f"{prefix}_bonds", "絆ノード", LinkBonds())


# ---------------------------------------------------------------- 汎用ノード

class RefinementFlourish(Modifier):
    """精練異華: 精錬攻撃力・精錬防御力+10%（防御の分は被ダメージのモデルが無いので入れていない）。"""

    RATE = 0.10

    def modify_final(self, context):
        stat = context.final_stat
        stat.atk_refinement *= 1 + self.RATE
        stat.matk_refinement *= 1 + self.RATE


def add_adaptive_atk(stat, job, amount):
    """「攻撃力+N」（自動適応）: ジョブの攻撃の種別の攻撃力へ足す（`WorkingStat`/`FinalStat` どちらでも）。"""
    if job.damage_type == "physical":
        stat.atk += amount
    else:
        stat.atk_magic += amount


def add_job_element_bonus(stat, job, amount):
    """ジョブの属性のボーナス（`FinalStat.<属性>_element_bonus`）へ足す。"""
    field = f"{job.element}_element_bonus"
    setattr(stat, field, getattr(stat, field) + amount)


class PsychoscopeStrike(Skill):
    """心相投影の固有効果が撃つ「自動適応ダメージ」の基底。

    攻撃の種別・属性はジョブに合わせる（`Skill.element` は None のまま）。発動効果なので
    幸運の一撃は出ず（`can_be_lucky`）、スキル種別を持たない（クラススキルの効果に拾われない）。
    """

    can_be_lucky = False
    skill_type = None
