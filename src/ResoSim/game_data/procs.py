from model.modifier import Modifier
from game_data.skills.skill import Skill


class ProcOnHit(Modifier):
    """特定スキルがダメージを与えた時、確率で別スキルを追加発動する Modifier の基底クラス。

    継承して trigger_skill/chance/proc_skill() を定義するだけで、
    アビリティ/因子の発動効果（proc）を追加できる。
    発動したスキルは対象スキル自身のクールダウン/コストを無視して即時発動する
    （Simulator.trigger_skill 参照）。
    """
    # None なら任意のスキル。判定は名前で行う（シーズン違いのサブクラスでも同じスキルとみなすため）
    trigger_skill: type[Skill] | None = None
    chance: float = 1.0

    def proc_skill(self) -> Skill:
        raise NotImplementedError

    def proc_key(self):
        """抽選に使う乱数の流れの名前（`roll_proc` の key）。既定はクラス名。"""
        return f"proc/{type(self).__name__}"

    def on_hit(self, context, result, simulator):
        if self.trigger_skill is not None and context.skill.name != self.trigger_skill.name:
            return
        skill = roll_proc(simulator, self.chance, self.proc_skill, key=self.proc_key())
        if skill is not None:
            simulator.trigger_skill(skill)


def roll_proc(simulator, chance, make_skill, key):
    """確率で追加発動するスキルを1つ返す（発動しないなら None）。

    通常モードは `simulator.random(key)` で抽選する（seed 指定で実行を再現できるようにするため、
    モジュールグローバルの random は使わないこと）。`key` は乱数の流れの名前で、発動効果ごとに
    一意にする（グレード違いは同じ名前に。`Simulator.random`）。

    期待値モード（Simulator(expected_damage=True)）では抽選せず、必ず発動させたうえで
    Skill.damage_weight に確率を入れる。ダメージだけを期待値に差し替えるモードなのに
    追加発動が乱数のままだと、期待値モードの合計ダメージが seed で変わってしまうため
    （tests/test_invariants.py の test_expected_damage_is_seed_independent）。
    """
    if chance <= 0:
        return None
    if simulator.accumulate_events:
        skill = make_skill()
        skill.damage_weight = min(chance, 1.0)
        return skill
    if simulator.random(key).random() >= chance:
        return None
    return make_skill()
