"""双炎型で使われる、炎舞でも装備できるマスタースキル
（`src/ResoSim/game_data/skills/twin_striker_common.py` のツインラッシュ・ラースアクス・
アクススパイラル・バーニングギア）の不変条件。

数値ではなく振る舞いを見る: ラースアクスは霊火を1段目でだけ払い、払えたときだけ4段まで続き、
続きの段は受付時間を過ぎると押せない。アクススパイラルは1回転2ヒットで回転ごとにスタミナを払い、
払えなくなった回転の最後のヒットで終わる。ツインラッシュは2チャージ。バーニングギアは
イマジン以外のリキャストを速める。どれも期待値モードが seed に依存しない。
"""

import unittest
from unittest import mock

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.actions import Call, SkillAction, WaitAction, WaitUntil
from engine.rotation.rotation import Rotation
from engine.simulator import Simulator
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.skills.twin_striker_common import AxeSpiral, BurningGear, TwinRush, WrathAxe
from scenarios.base_stat import BASE_STAT
from scenarios.twin_striker_crimson import press_wrath_axe_follow_up


NEW_MASTERY = ("twin_rush", "wrath_axe", "axe_spiral", "burning_gear")


def character(wrath_axe_grade=None):
    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON,
        pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    ).stat(BASE_STAT)
    for name in NEW_MASTERY:
        builder.skill(name, wrath_axe_grade if name == "wrath_axe" else None)
    return builder.build()


def run(actions, setup=None, wrath_axe_grade=None, **kwargs):
    sim = Simulator(character(wrath_axe_grade), seed=0, expected_damage=True, **kwargs)
    if setup is not None:
        setup(sim)
    sim.execute_action(Rotation(list(actions)))
    sim.run()
    return sim


def hits(sim, name):
    return sim.result.skill_count.get(name, 0)


def set_frame_energy(value):
    def setup(sim):
        sim.state.resources.get("frame_energy").current = value
    return setup


FOLLOW = Call(press_wrath_axe_follow_up)


class WrathAxeTest(unittest.TestCase):
    def test_four_stages_pay_frame_energy_once(self):
        sim = run([SkillAction("wrath_axe"), FOLLOW, FOLLOW, FOLLOW, FOLLOW],
                  setup=set_frame_energy(100))
        self.assertEqual(sim.result.resource_spent.get("frame_energy", 0), WrathAxe.FRAME_ENERGY_COST)
        for name, count in (("wrath_axe", 2), ("wrath_axe_2", 2), ("wrath_axe_3", 2), ("wrath_axe_4", 2)):
            self.assertEqual(hits(sim, name), count, name)

    def test_grade_changes_only_the_damage(self):
        for cls in (WrathAxe, TwinRush, AxeSpiral, BurningGear):
            for grade in range(6):
                low = cls(grade)
                self.assertEqual((low.recast, low.charge_time), (cls.recast, cls.charge_time), (cls, grade))

    def test_recast_starts_at_the_last_stage(self):
        seen = {}

        def note(key):
            def record(sim):
                axe = next(s for s in sim.character.skills if s.name == "wrath_axe")
                recasts, now = sim.state.recasts, sim.state.time
                seen[key] = (recasts.held(axe, now), recasts.displayed_remaining(axe, now))
            return Call(record)

        run([SkillAction("wrath_axe"), FOLLOW, FOLLOW, note("third"), FOLLOW, WaitAction(1.0), note("after")],
            setup=set_frame_energy(100))
        self.assertEqual(seen["third"], (True, WrathAxe.recast))
        self.assertFalse(seen["after"][0])
        self.assertLess(seen["after"][1], WrathAxe.recast)
        self.assertGreater(seen["after"][1], WrathAxe.recast - 5)

    def test_recast_starts_when_the_follow_up_window_closes(self):
        seen = []
        run([SkillAction("wrath_axe"), WaitAction(6.0), Call(lambda sim: seen.append(
            sim.state.recasts.held(next(s for s in sim.character.skills if s.name == "wrath_axe"), sim.state.time)))],
            setup=set_frame_energy(100))
        self.assertEqual(seen, [False])

    def test_only_first_stage_without_frame_energy(self):
        sim = run([SkillAction("wrath_axe"), FOLLOW], setup=set_frame_energy(84))
        self.assertEqual(sim.result.resource_spent.get("frame_energy", 0), 0)
        self.assertEqual(hits(sim, "wrath_axe"), 2)
        self.assertEqual(hits(sim, "wrath_axe_2"), 0)

    def test_follow_up_window_expires(self):
        late = WrathAxe.FOLLOW_UP_WINDOW + 0.1
        sim = run([SkillAction("wrath_axe"), WaitAction(late), FOLLOW],
                  setup=set_frame_energy(100))
        self.assertEqual(hits(sim, "wrath_axe_2"), 0)


class AxeSpiralTest(unittest.TestCase):
    def test_only_the_basic_attack_waits_for_the_recovery(self):
        """最後まで回した後、通常攻撃は後隙が明けるまで押せない。止められるスキルはすぐ押せる。"""
        sim = Simulator(character(), seed=0, expected_damage=True)
        swing, rush = sim.character.skill("blazing_swing"), sim.character.skill("twin_rush")
        ended = []
        spiral = sim.character.skill("axe_spiral")
        original = type(spiral).on_channel_end

        def record(skill, simulator):
            original(skill, simulator)
            ended.append((swing.can_use(simulator), swing.usable_by_waiting(simulator), rush.can_use(simulator)))
            wait = simulator.timing.by_attack_speed(simulator, skill, skill.END_RECOVERY)
            now = simulator.state.time
            simulator.state.time = now + wait
            ended.append(swing.can_use(simulator))
            simulator.state.time = now

        with mock.patch.object(type(spiral), "on_channel_end", record):
            sim.execute_action(Rotation([SkillAction("axe_spiral")]))
            sim.run()
        self.assertEqual(ended, [(False, True, True), True])

    def test_spins_until_stamina_runs_out(self):
        sim = run([SkillAction("axe_spiral")])
        maximum = sim.state.resources.get("stamina").maximum
        spins = int(maximum // AxeSpiral.STAMINA_COST)
        self.assertEqual(hits(sim, "axe_spiral"), spins * AxeSpiral.HITS_PER_SPIN)
        self.assertEqual(sim.result.resource_spent["stamina"], spins * AxeSpiral.STAMINA_COST)
        # 最後のヒットの時点で継続が終わっている
        self.assertIsNone(sim.state.activity)

    def test_stamina_recovers_after_the_spin_ends(self):
        from game_data.skills.twin_striker_common import (
            AXE_SPIRAL_REGEN_RESTART, STAMINA_REGEN_PER_SECOND, regenerate_stamina,
        )
        sim = run([SkillAction("axe_spiral")])
        stamina = sim.state.resources.get("stamina")
        left = stamina.current
        state = sim.state._stamina_state
        self.assertFalse(state.blocked)
        end = state.regen_from - AXE_SPIRAL_REGEN_RESTART
        sim.state.time = end + AXE_SPIRAL_REGEN_RESTART - 0.01
        regenerate_stamina(sim)
        self.assertEqual(stamina.current, left)
        sim.state.time = end + AXE_SPIRAL_REGEN_RESTART + 1.0
        regenerate_stamina(sim)
        self.assertAlmostEqual(stamina.current, left + STAMINA_REGEN_PER_SECOND)

    def test_stamina_does_not_recover_during_the_spin(self):
        # 回転の合間が回復の遅れ（0.30秒）より長くても、継続中は回復しない
        from game_data.skills.twin_striker_common import regenerate_stamina
        seen = []

        def check(simulator):
            stamina = simulator.state.resources.get("stamina")
            before = stamina.current
            simulator.state.time += 0.5
            regenerate_stamina(simulator)
            simulator.state.time -= 0.5
            seen.append((simulator.state._stamina_state.blocked, stamina.current - before,
                         simulator.state.activity is not None))

        run([SkillAction("axe_spiral"), WaitUntil(lambda s: s.state.time > 0.8), Call(check)])
        self.assertEqual(seen, [(True, 0, True)])

    def test_retap_ends_the_spin(self):
        sim = run([SkillAction("axe_spiral"), WaitAction(0.1),
                   SkillAction("axe_spiral", interrupt=True)])
        self.assertLess(hits(sim, "axe_spiral"), 8)


class TwinRushTest(unittest.TestCase):
    def test_two_charges(self):
        # 2チャージで2回出て、1回は2ヒット
        sim = run([SkillAction("twin_rush")] * 3)
        self.assertEqual(hits(sim, "twin_rush"), 4)


class BurningGearTest(unittest.TestCase):
    def test_speeds_up_class_skill_recast(self):
        sim = Simulator(character(), seed=0)
        skill = sim.character.skill("wrath_axe")
        before = sim.final_stat(skill).recast_speed
        sim.buff_manager.add(BurningGear.Buff(), BurningGear.duration)
        self.assertAlmostEqual(sim.final_stat(skill).recast_speed - before, BurningGear.RECAST_SPEED)


class ExpectedModeTest(unittest.TestCase):
    def test_expected_damage_is_seed_independent(self):
        actions = lambda: [
            SkillAction("burning_gear"), SkillAction("wrath_axe"), FOLLOW, FOLLOW, FOLLOW,
            SkillAction("twin_rush"), SkillAction("axe_spiral"),
        ]
        totals = []
        for seed in (0, 1):
            sim = Simulator(character(), seed=seed, expected_damage=True)
            sim.state.resources.get("frame_energy").current = 100
            sim.execute_action(Rotation(actions()))
            sim.run()
            totals.append(sim.result.total_damage)
        self.assertGreater(totals[0], 0)
        self.assertEqual(totals[0], totals[1])


class FlameAreaTest(unittest.TestCase):
    """炎舞エリアは1つだけ: 張り直すと前のエリアの残りの tick は出ない（5体のかかしの1分間の実測）。"""

    def test_new_area_cancels_the_remaining_ticks_of_the_old_one(self):
        from game_data.skills.twin_striker_crimson import FLAME_AREA_TICKS, create_flame_area

        def area(sim):
            create_flame_area(sim, None)

        once = run([Call(area)])
        self.assertEqual(hits(once, "flame_area"), FLAME_AREA_TICKS)
        # 1つめは 0.56秒の1発だけが出て、1.5秒で張り直した2つめが5発
        twice = run([Call(area), WaitAction(1.5), Call(area)])
        self.assertEqual(hits(twice, "flame_area"), 1 + FLAME_AREA_TICKS)


if __name__ == "__main__":
    unittest.main()


class SkillGradeTest(unittest.TestCase):
    def test_grades_keep_the_name_and_change_only_the_numbers(self):
        from game_data.skills.twin_striker_common import AxeSpiral, BurningGear, TwinRush, WrathAxe

        for cls, grade in ((TwinRush, 0), (WrathAxe, 0), (AxeSpiral, 3), (BurningGear, 0)):
            graded = cls(grade)
            with self.subTest(skill=cls.name):
                self.assertIsInstance(graded, cls)
                self.assertEqual(graded.name, cls.name)
                self.assertEqual(graded.grade, grade)
                self.assertIs(type(cls(grade)), type(graded))
                self.assertIs(type(cls(cls.DEFAULT_GRADE)), cls)
        self.assertAlmostEqual(sum(a.ratio for a in TwinRush(0).attacks), 5.00)
        self.assertAlmostEqual(BurningGear(0).RECAST_SPEED, 0.12)
        for grade, level in ((7, 30), (-1, 30), (6, 0), (6, 31)):
            with self.assertRaises(ValueError):
                TwinRush(grade, level)

    def test_wrath_axe_follow_ups_use_the_grade_of_the_first_stage(self):
        from game_data.skills.twin_striker_common import WrathAxe

        def stage_damage(grade):
            sim = run([SkillAction("wrath_axe"), FOLLOW, FOLLOW, FOLLOW], wrath_axe_grade=grade)
            return [sim.result.skill_damage[n] for n in ("wrath_axe", "wrath_axe_2", "wrath_axe_3", "wrath_axe_4")]

        # G0 の倍率は各段とも G6 の 5/7（固定値も倍率に比例）なので、どの段も同じ比で下がる
        g0, g6 = stage_damage(0), stage_damage(None)
        ratios = [low / high for low, high in zip(g0, g6)]
        self.assertLess(ratios[0], 0.8)
        for ratio in ratios[1:]:
            self.assertAlmostEqual(ratio, ratios[0], places=2)
