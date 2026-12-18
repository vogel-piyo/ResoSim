"""双炎型のオートアシスト（`scenarios/formless_auto_assist.py`）の振る舞い。

- 双炎ランクがS未満のときは究極スキルとラースアクスを出さない。ランクSでは出す
- 有効にしていないスキル・エネルギー回流は押さない
- クリムゾンブロウは特殊攻撃を有効にすると一緒に有効になる
- アクススパイラル・通常攻撃の最中に、それより順位の高いスキルで止める（ほかのスキルの最中は待つ）
- オフにした後は押さない。オフの間は書いた手だけを押す（待つ間につなぎを撃たない）
- 手で書いた手は、オートアシストがオンでも出る
"""

import unittest
from unittest import mock

import _bootstrap  # noqa: F401  (sys.path 設定)

from game_data.job_passives.twin_striker_formless import FormlessRank, formless_rank
from scenarios import formless_auto_assist as auto
from scenarios.formless_auto_assist import AUTO_SKILLS
from scenarios.rotation_script import RotationScript
from scenarios.twin_striker_formless import SCENARIO, rotation
from engine.simulator import Simulator


DURATION = 60


def run(steps, loop_from=None, seed=0):
    """`steps` のローテーションで回し、オートアシストが押した手 (時刻, 名前, ランクS か, 実行中のスキル) と Simulator を返す。"""
    script = RotationScript(tuple(steps), len(steps) if loop_from is None else loop_from)
    presses = []
    original = auto._press

    def record(simulator, choice):
        target = choice[0]
        name = "crimson_blow" if target is auto.CRIMSON else target.name
        state = simulator.state
        presses.append((state.time, name, formless_rank(state) >= FormlessRank.MAX_RANK,
                        state.activity.skill.name if state.activity is not None else None))
        original(simulator, choice)

    with mock.patch.object(auto, "_press", record):
        simulator = Simulator(SCENARIO.build(), seed=seed)
        SCENARIO.setup(simulator)
        simulator.execute_action(rotation(script=script))
        simulator.run(until=DURATION, from_first_hit=True)
    return presses, simulator


class AutoAssistTest(unittest.TestCase):

    def test_priority_depends_on_the_rank(self):
        presses, _ = run([("auto_assist", AUTO_SKILLS)])
        names = {name for _, name, _, _ in presses}
        self.assertTrue({"twin_rush", "spiral_blow", "axe_spiral", "crimson_blow", "blazing_swing"} <= names, names)
        below = [name for _, name, rank_s, _ in presses if not rank_s]
        self.assertFalse({"wrath_axe", "vortex_impact"} & set(below), below)
        self.assertNotIn("wrath_axe_2", below)
        above = {name for _, name, rank_s, _ in presses if rank_s}
        self.assertIn("wrath_axe", above)
        self.assertNotIn("energy_reflux", names)

    def test_only_enabled_skills(self):
        presses, _ = run([("auto_assist", ("twin_rush", "axe_spiral"))])
        self.assertEqual({name for _, name, _, _ in presses}, {"twin_rush", "axe_spiral"})

    def test_stops_axe_spiral_and_basic_attack_for_higher_priority(self):
        presses, _ = run([("auto_assist", AUTO_SKILLS)])
        during = {(activity, name) for _, name, _, activity in presses if activity is not None}
        self.assertTrue(any(activity == "axe_spiral" for activity, _ in during), during)
        self.assertTrue(any(activity == "blazing_swing" for activity, _ in during), during)
        # 止めるのはアクススパイラルと通常攻撃だけ。押したのはそれより順位の高いもの
        self.assertTrue(all(activity in ("axe_spiral", "blazing_swing") for activity, _ in during), during)
        self.assertNotIn(("axe_spiral", "blazing_swing"), during)
        self.assertNotIn(("blazing_swing", "blazing_swing"), during)

    def test_crimson_blow_goes_with_the_special_attack(self):
        # クリムゾンブロウはスパイラルブロウと同じボタン: 特殊攻撃を有効にすれば出て、別には選べない
        self.assertNotIn("crimson_blow", AUTO_SKILLS)
        presses, _ = run([("auto_assist", AUTO_SKILLS)])
        self.assertIn("crimson_blow", {name for _, name, _, _ in presses})
        without = tuple(name for name in AUTO_SKILLS if name != "spiral_blow")
        presses, _ = run([("auto_assist", without)])
        self.assertFalse({"crimson_blow", "spiral_blow"} & {name for _, name, _, _ in presses})
        # 以前の書き方（クリムゾンブロウを書いたもの）は読み飛ばす
        old, _ = run([("auto_assist", ("crimson_blow",) + AUTO_SKILLS)])
        new, _ = run([("auto_assist", AUTO_SKILLS)])
        self.assertEqual(old, new)
        old, _ = run([("auto_assist", ("crimson_blow",) + without)])
        new, _ = run([("auto_assist", without)])
        self.assertEqual(old, new)

    def test_off_presses_nothing(self):
        presses, simulator = run([("auto_assist", AUTO_SKILLS), ("wait_seconds", 5.0), ("auto_assist", ())])
        self.assertTrue(presses)
        self.assertLessEqual(max(t for t, _, _, _ in presses), 5.0 + 1e-9)
        # オフの間は書いた手だけ: 何も書かなければ何も押さない（待つ間につなぎを撃たない）
        presses, simulator = run([("wait_seconds", 3.0), ("press", "twin_rush")])
        self.assertEqual(presses, [])
        self.assertEqual(set(simulator.result.skill_count) - {"eruption", "oni_bi"}, {"twin_rush"})

    def test_written_steps_still_fire(self):
        _, simulator = run([("auto_assist", AUTO_SKILLS), ("press", "energy_reflux")], loop_from=1)
        self.assertGreater(simulator.result.skill_count.get("energy_reflux", 0), 0)


if __name__ == "__main__":
    unittest.main()
