"""祈願心相晶（S4 の心相投影）の共通部品。

8投影はすべて同じ骨格:

    [固有効果]
      1. 固定: 第六感            6. 分岐C（特異点 or 第六感の枠）
      2. 分岐A（効果 2〜4択）     7. 固定: クラス防御
      3. 固定: 恒常性            8. 分岐D（効果 2〜3択）
      4. 分岐B（効果 2〜3択）     9. 固定: 第六感
      5. 固定: 精錬ノード         10. 分岐E（効果 2択）
                                 11. 固定: 最終ノード

名前は日本版のもの（S4 のリリースで確認。以前は大陸版の中国語名を仮に置いていた）。

因子の枠は全投影で5つ（第六感2〜3・特異点0〜1・恒常性1・クラス防御1）。用語の対応: 第六感＝`JOB`、
共通防御（恒常性）＝`STASIS`、クラス防御＝`JOB_STASIS`、特異点＝`SINGULARITY`。
祈願ダメージ＝シーズンダメージの区分（`FinalStat.dmg_genmou`。S3 の滅妄ダメージと同じ区分とした。**仮**）。

**心相晶のレベル**（Lv1〜100。ゲーム内で確認）: 段はレベルで解放される（`UNLOCK_LEVELS`。固有効果は最初から、
第六感1 が Lv5 で、以後5刻み。分岐B→精錬だけ10刻みで、Lv60 ですべて解放）。解放されていれば分岐を選ばず・因子を
着けずに先へ進めるが、精錬（5段目）と分岐E（10段目）は親ノードで、選ばないと先へ進めない——精錬は選ばない理由が
無いので常に選んだものとし、分岐E を選ばなければ最終ノードは効かない（`FactorNode.requires`）。
レベルそのものも耐久力と祈り強度を足す（`oath_level_stats`）。レベルを指定しなければ（None）すべて解放・加算なしで、
レベルを入れる前と同じ。

**固有効果と精錬は外せる**（`FactorNode.removable` の "core"・"refinement"。`FactorPattern.active_nodes` の `removed`）。
精錬は親ノードなので、外すとそれより後の段（分岐C 以降）にも進めない（`FactorNode.gates`）。固有効果を外しても
ほかの段はそのまま（固有効果がほかの段の親かは未確認——仮）。ゲームの「心相晶を無効」は、レベルの耐久力・祈り強度を
残したまま、固有効果・すべてのノード・因子・映痕を外したもの（実測のステータスと一致）で、両方を外して分岐を
選ばず、因子・映痕を着けないビルドと同じになる。

S3 と同じく、`branches` には**どれかの選択肢がこのシミュレーターで効く分岐だけ**を載せる
（被弾・回復・防御だけの分岐は、どれを選んでも結果が変わらないので省く）。
"""

from dataclasses import replace

from game_data.factor_patterns.factor_branch import FactorBranch
from game_data.factor_patterns.factor_pattern import FactorPattern
from game_data.factor_patterns.psychoscope import has_node_modifier, node
from game_data.skills.skill import Skill
from model.modifier import Modifier


__all__ = (
    "OATH_LEVEL_MAX", "OathStrike", "RefinementNode", "UNLOCK_LEVELS", "branch", "has_node_modifier",
    "node", "oath_level_stats", "oath_pattern",
)


OATH_LEVEL_MAX = 100

# 骨格の段 → 解放されるレベル（分岐は段の文字。ゲーム内で確認）
UNLOCK_LEVELS = {
    "core": 0,
    "sixth_sense_1": 5,
    "a": 10,
    "stasis": 15,
    "b": 20,
    "refinement": 30,
    "c": 35,
    "job_stasis": 40,
    "d": 45,
    "sixth_sense_2": 50,
    "e": 55,
    "capstone": 60,
}

# レベル1つにつき: Lv1〜30 は耐久力+100・祈り強度+20、Lv31 からは祈り強度+10（Lv41 まで確認。その先も同じとした——仮）
ENDURANCE_PER_LEVEL = 100
SEASON_STRENGTH_PER_LEVEL = 20
SEASON_STRENGTH_PER_LEVEL_AFTER = 10
FIRST_TIER = 30


def check_oath_level(level):
    level = int(level)
    if not 1 <= level <= OATH_LEVEL_MAX:
        raise ValueError(f"心相晶のレベルは 1〜{OATH_LEVEL_MAX} です（{level}）")
    return level


def oath_level_stats(level):
    """心相晶のレベルが足す (耐久力, 祈り強度)。"""
    level = check_oath_level(level)
    first = min(level, FIRST_TIER)
    later = level - first
    return (
        first * ENDURANCE_PER_LEVEL,
        first * SEASON_STRENGTH_PER_LEVEL + later * SEASON_STRENGTH_PER_LEVEL_AFTER,
    )


def _unlock(item, step, **changes):
    return replace(item, unlock_level=UNLOCK_LEVELS[step], **changes)


class RefinementNode(Modifier):
    """精錬ノード: 精錬攻撃力+15%（精錬防御の分は被ダメージのモデルが無いので入れていない）。"""

    constant_raw = True
    RATE = 0.15

    def modify_raw(self, context):
        context.working_stat.refinement_up += self.RATE


class OathStrike(Skill):
    """心相投影の固有効果が撃つ攻撃の基底（発動効果: 幸運の一撃が出ず、スキル種別を持たない）。"""

    can_be_lucky = False
    skill_type = None


def branch(prefix, letter, *options):
    """分岐（2〜4択）。`options` は `FactorNode`。"""
    left, right, *extra = options
    return FactorBranch(
        id=f"{prefix}_branch_{letter}", display_name=f"{prefix} 分岐{letter.upper()}",
        left=left, right=right, extra=tuple(extra), unlock_level=UNLOCK_LEVELS[letter],
    )


def oath_pattern(id, display_name, core, branches, capstone):
    """骨格どおりの心相投影。`branches` は効果の分岐（A/B/D/E のうち載せるもの）。

    分岐C（特異点 or 第六感の枠）と、固定の枠ノード・精錬ノードはここで足す。
    """
    slot_branch = FactorBranch(
        id=f"{id}_branch_c", display_name=f"{id} 分岐C",
        left=node(f"{id}_singularity", "特異点", SINGULARITY=1),
        right=node(f"{id}_sixth_sense_c", "第六感", JOB=1),
        unlock_level=UNLOCK_LEVELS["c"],
    )
    nodes = (
        _unlock(core, "core", removable="core"),
        _unlock(node(f"{id}_sixth_sense_1", "第六感", JOB=1), "sixth_sense_1"),
        _unlock(node(f"{id}_stasis", "恒常性", STASIS=1), "stasis"),
        _unlock(node(f"{id}_refinement", "精錬", RefinementNode()), "refinement", removable="refinement", gates=True),
        _unlock(node(f"{id}_job_stasis", "クラス防御", JOB_STASIS=1), "job_stasis"),
        _unlock(node(f"{id}_sixth_sense_2", "第六感", JOB=1), "sixth_sense_2"),
        # 最終ノードは分岐E の選択肢の先にある（分岐E を省いた投影では要らない）
        _unlock(capstone, "capstone", requires=f"{id}_branch_e"),
    )
    return FactorPattern(
        id=id, display_name=display_name,
        branches=(*branches, slot_branch), nodes=nodes,
    )
