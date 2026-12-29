"""双炎型のオートアシスト（`scenarios/formless_auto_assist.py`）の振る舞い。

- 双炎ランクがS未満のときは究極スキルとラースアクスを出さない。ランクSでは出す
- 有効にしていないスキル・エネルギー回流は押さない
- クリムゾンブロウは特殊攻撃を有効にすると一緒に有効になる
- アクススパイラルの最中は、止められるスキル（マスタースキル・特殊攻撃・究極スキル）が使えればすぐ止める。順位の低いギアでも
  止め、イマジン・通常攻撃では止めない。通常攻撃の最中は、より順位の高いスキルで止める（ほかのスキルの最中は待つ）
- アクススパイラルのリキャストが明けていてスタミナだけが足りない間は、順位の低いスキル（通常攻撃・ランクS未満のギア）を押さずに待つ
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
from scenarios.twin_striker_formless import SCENARIO, rotation, setup as resources_only
from engine.simulator import Simulator


DURATION = 60
IMAGINE = next(skill.name for skill in SCENARIO.build().skills if skill.skill_type == "imagine")


def run(steps, loop_from=None, seed=0, setup=SCENARIO.setup):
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
        setup(simulator)
        simulator.execute_action(rotation(script=script))
        simulator.run(until=DURATION, from_first_hit=True)
    return presses, simulator


class AutoAssistTest(unittest.TestCase):

    def test_checks_are_delayed_at_random_but_reproducibly(self):
        steps = [("auto_assist", AUTO_SKILLS)]
        first, _ = run(steps, seed=1)
        self.assertEqual(first, run(steps, seed=1)[0])
        self.assertNotEqual([p[0] for p in first], [p[0] for p in run(steps, seed=2)[0]])

    def test_the_delay_is_its_mean_in_the_expected_run(self):
        simulator = Simulator(SCENARIO.build(), seed=0, expected_damage=True)
        self.assertEqual({auto._jitter(simulator) for _ in range(5)}, {auto.JITTER / 2})
        simulator = Simulator(SCENARIO.build(), seed=0)
        delays = [auto._jitter(simulator) for _ in range(200)]
        self.assertTrue(all(0 <= d < auto.JITTER for d in delays))
        self.assertGreater(len(set(delays)), 100)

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
        # イマジンではアクススパイラルを止めない
        imagines = {s.name for s in SCENARIO.build().skills if s.skill_type == "imagine"}
        self.assertFalse({name for activity, name in during if activity == "axe_spiral"} & imagines, during)

    def test_burning_gear_stops_axe_spiral_right_away_below_rank_s(self):
        """ランクS未満ではギアの順位はアクススパイラルより低いが、アクススパイラルを押した直後にギアで止める。"""
        # setup なし＝双炎ランク無しから始める
        presses, _ = run([("auto_assist", ("axe_spiral", "burning_gear"))], setup=lambda simulator: None)
        self.assertEqual([name for _, name, _, _ in presses[:2]], ["axe_spiral", "burning_gear"])
        self.assertFalse(presses[1][2])
        self.assertEqual(presses[1][3], "axe_spiral")
        self.assertLess(presses[1][0] - presses[0][0], 0.1)

    def test_imagine_does_not_stop_axe_spiral(self):
        """イマジンは自動でも手で書いても、アクススパイラルが終わってから出る。"""
        for steps in ([("auto_assist", ("axe_spiral", "@imagine1"))],
                      [("press", "axe_spiral"), ("press", IMAGINE)],
                      [("press", "axe_spiral"), ("imagine", "@imagine1")]):
            with self.subTest(steps=steps):
                script = RotationScript(tuple(steps), len(steps))
                simulator = Simulator(SCENARIO.build(), seed=0, debug_log=True)
                SCENARIO.setup(simulator)
                cancelled = []
                cancel = simulator.activity_manager.cancel
                simulator.activity_manager.cancel = lambda sim, reason: (cancelled.append(reason), cancel(sim, reason))
                simulator.execute_action(rotation(script=script))
                simulator.run(until=20)
                self.assertEqual(cancelled, [])
                imagines = [s.name for s in simulator.character.skills if s.skill_type == "imagine"]
                self.assertGreater(simulator.result.skill_count.get("axe_spiral", 0), 4)
                self.assertTrue(any(simulator.result.skill_count.get(name) for name in imagines))

    def test_basic_waits_while_only_stamina_keeps_axe_spiral_from_being_used(self):
        """リキャストが明けていればスタミナの回復を待って何も押さず、明けていなければ通常攻撃を押す。"""
        def drained(recasting):
            def setup(simulator):
                SCENARIO.setup(simulator)
                state = simulator.state
                stamina = state.resources.get("stamina")
                simulator.spend_resource("stamina", stamina.current)
                if recasting:
                    state.recasts.start(simulator.character.skill("axe_spiral"), state.time)
            return setup

        steps = [("auto_assist", ("axe_spiral", "blazing_swing"))]
        waiting, _ = run(steps, setup=drained(False))
        self.assertEqual(waiting[0][1], "axe_spiral")
        self.assertGreater(waiting[0][0], 0.3)
        recasting, _ = run(steps, setup=drained(True))
        self.assertEqual(recasting[0][1], "blazing_swing")
        self.assertLess(recasting[0][0], 0.1)
        # アクススパイラルを有効にしていなければ待たない
        alone, _ = run([("auto_assist", ("blazing_swing",))], setup=drained(False))
        self.assertLess(alone[0][0], 0.1)

    def test_burning_gear_below_rank_s_waits_for_axe_spiral_too(self):
        """スタミナ待ちの間は使えるギアも待たせ、アクススパイラルを出してからそれを止めてギアを出す。ランクSのギアは待たない。"""
        def drained(rank_s):
            def setup(simulator):
                start = SCENARIO.setup if rank_s else resources_only
                start(simulator)
                simulator.spend_resource("stamina", simulator.state.resources.get("stamina").current)
            return setup

        steps = [("auto_assist", ("axe_spiral", "burning_gear", "blazing_swing"))]
        below, _ = run(steps, setup=drained(False))
        self.assertEqual([name for _, name, _, _ in below[:2]], ["axe_spiral", "burning_gear"])
        self.assertGreater(below[0][0], 0.3)
        self.assertLess(below[1][0] - below[0][0], 0.2)
        rank_s, _ = run(steps, setup=drained(True))
        self.assertEqual(rank_s[0][1], "burning_gear")
        self.assertLess(rank_s[0][0], 0.1)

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
