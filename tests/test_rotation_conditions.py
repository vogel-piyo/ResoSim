"""ローテーションの条件（`scenarios/rotation_conditions.py`）と、条件を扱う最適化の手法のテスト。

- 条件付きの手順は、条件が真なら包まないときと**ビット単位で同じ**経過になる（乱択でも）
- 条件が偽なら包んだ手順は出ない。押した回数の条件は数えたとおりに止める
- 近傍の「条件を付ける/外す/替える/反転」「しきい値の増減」がどれも組めて範囲の中に収まる
- 手法（`optimizer/rotation_methods.py`）のレースの段と、精度用のしきい値の格子探索
"""

import statistics
import unittest
from dataclasses import replace

import _bootstrap  # noqa: F401  (sys.path 設定)

from game_data.battle_helpers import counter
from optimizer.evaluator import Estimate
from optimizer.optimizer import Optimizer
from optimizer.presets import PRESETS, TWIN_STRIKER_CRIMSON
from optimizer.rotation_methods import METHODS, rotation_method
from optimizer.rotation_search import (
    THRESHOLD_DELTAS, labeled_rotation_neighbors, step_params, threshold_grid,
    uses_any, wait_conditions,
)
from optimizer.spec import build_rotation
from scenarios import twin_striker_crimson as crimson
from scenarios.twin_striker_crimson_oath import SCENARIO as CRIMSON_SCENARIO
from scenarios.rotation_conditions import (
    THRESHOLD_KINDS, compile_condition, numeric_params, replace_at, uses_key,
)
from scenarios.rotation_script import RotationScript, format_step

ALWAYS = ("resource_pct", "hp", ">=", 0.0)
NEVER = ("resource_pct", "hp", "<", 0.0)


def _guard_all(script, kind_name, condition):
    """`kind_name`（押す/即押しの対象のスキル）の手順をすべて条件付きにする。"""
    return script.replace_steps(tuple(
        ("if", condition, step) if len(step) > 1 and step[1] == kind_name and step[0] in ("press", "use")
        else step
        for step in script.steps
    ))


def _run(script, seed, expected=False):
    scenario = replace(CRIMSON_SCENARIO, rotation=lambda: crimson.rotation(script=script))
    return scenario.run(seed=seed, expected_damage=expected)


class GuardTest(unittest.TestCase):

    def test_true_guard_does_not_change_the_run(self):
        """条件が常に真なら、包まないときとダメージも乱数の消費もまったく同じ。"""
        script = crimson.ROTATION
        for skill in ("blaze_axe", "ignition", "burning_rush"):
            guarded = _guard_all(script, skill, ALWAYS)
            self.assertNotEqual(guarded, script)
            for seed in (0, 1):
                self.assertEqual(
                    _run(guarded, seed).result.total_damage,
                    _run(script, seed).result.total_damage,
                    f"{skill} seed={seed}",
                )

    def test_false_guard_skips_the_step(self):
        guarded = _guard_all(crimson.ROTATION, "blaze_axe", NEVER)
        sim = _run(guarded, 0)
        self.assertEqual(counter(sim.state, uses_key("blaze_axe")).value, 0)
        self.assertGreater(counter(_run(crimson.ROTATION, 0).state, uses_key("blaze_axe")).value, 0)

    def test_uses_condition_stops_after_the_count(self):
        """押した回数の条件で、イグニッションを1回までにできる。"""
        guarded = _guard_all(crimson.ROTATION, "ignition", ("uses", "ignition", "<", 1))
        self.assertEqual(counter(_run(guarded, 0).state, uses_key("ignition")).value, 1)
        self.assertGreater(counter(_run(crimson.ROTATION, 0).state, uses_key("ignition")).value, 1)

    def test_charge_conditions_read_the_recast_state(self):
        """チャージの条件は `RecastManager` のチャージ数と、次のチャージまでの表示上の残りを読む。"""
        sim = _run(crimson.ROTATION, 0)
        cross = sim.character.skill("burning_cross")
        now = sim.state.time
        charges = sim.state.recasts.charges(cross, now)
        left = sim.state.recasts.displayed_charge_remaining(cross, now)
        self.assertTrue(compile_condition(("charges", "burning_cross", ">=", charges))(sim))
        self.assertFalse(compile_condition(("charges", "burning_cross", ">=", charges + 1))(sim))
        self.assertTrue(compile_condition(("charge_remaining", "burning_cross", "<=", left))(sim))
        self.assertFalse(compile_condition(("charge_remaining", "burning_cross", ">", left))(sim))

    def test_charge_remaining_counts_down_and_is_zero_when_full(self):
        from engine.battle.recast_manager import RecastManager

        class TwoCharges:
            recast = 0.5
            charge_time = 12
            max_charges = 2

        recasts = RecastManager()
        self.assertEqual((recasts.charges(TwoCharges, 0), recasts.displayed_charge_remaining(TwoCharges, 0)), (2, 0.0))
        recasts.start(TwoCharges, 0)
        recasts.start(TwoCharges, 3)
        self.assertEqual(recasts.charges(TwoCharges, 3), 0)
        self.assertAlmostEqual(recasts.displayed_charge_remaining(TwoCharges, 3), 9.0)
        self.assertEqual(recasts.charges(TwoCharges, 12), 1)
        self.assertAlmostEqual(recasts.displayed_charge_remaining(TwoCharges, 13), 11.0)
        self.assertEqual(recasts.displayed_charge_remaining(TwoCharges, 24), 0.0)

    def test_wait_until_runs_and_is_deterministic_in_expected_mode(self):
        script = crimson.ROTATION.replace_steps(
            crimson.ROTATION.steps[:6]
            + (("wait_until", ("resource_pct", "crimson_gauge", "<=", 0.3)),)
            + crimson.ROTATION.steps[6:]
        )
        totals = {_run(script, seed, expected=True).result.total_damage for seed in (0, 1)}
        self.assertEqual(len(totals), 1)
        self.assertGreater(totals.pop(), 0)

    def test_channeling_is_true_only_while_the_skill_runs(self):
        """`("channeling", スキル)` はそのスキルを実行中（ラッシュの継続中）だけ真。"""
        from engine.actions import SkillAction, WaitUntil
        from engine.rotation.rotation import Rotation
        from engine.simulator import Simulator

        running = compile_condition(("channeling", "burning_rush"))
        other = compile_condition(("channeling", "burning_cross"))
        seen = []
        sim = Simulator(CRIMSON_SCENARIO.build(), seed=0)
        self.assertFalse(running(sim))
        probe = WaitUntil(lambda s: seen.append((running(s), other(s))) or True)
        sim.execute_action(Rotation([SkillAction("burning_rush"), probe]))
        sim.run(until=1)
        self.assertEqual(seen, [(True, False)])


class WaitSecondsTest(unittest.TestCase):
    """`("wait_seconds", 秒)`: 何も押さずに秒数だけ次の手を待つ。押しているラッシュは続く。"""

    def _press_times(self, seconds):
        from engine.actions import SkillAction, WaitUntil
        from engine.rotation.rotation import Rotation
        from engine.simulator import Simulator
        from scenarios.rotation_script import wait_seconds

        sim = Simulator(CRIMSON_SCENARIO.build(), seed=0)
        times, channeling = [], []
        rush = compile_condition(("channeling", "burning_rush"))

        actions = [SkillAction("burning_rush", on_accepted=lambda: times.append(sim.state.time)),
                   *wait_seconds(seconds),
                   WaitUntil(lambda s: channeling.append(rush(s)) or True),   # 待ち終わった時点でラッシュが続いているか
                   SkillAction("blaze_axe", on_accepted=lambda: times.append(sim.state.time), interrupt=True)]
        sim.execute_action(Rotation(actions))
        sim.run(until=seconds + 2)
        return times, channeling

    def test_waits_exactly_the_seconds_while_the_rush_continues(self):
        for seconds in (0.35, 1.3, 3.0):
            (rush_at, axe_at), _ = self._press_times(seconds)
            self.assertAlmostEqual(axe_at - rush_at, seconds, places=9)
        _, channeling = self._press_times(1.3)
        self.assertEqual(channeling, [True])

    def test_step_compiles_formats_and_is_tuned(self):
        script = crimson.ROTATION.replace_steps(
            crimson.ROTATION.steps[:6] + (("wait_seconds", 1.0),) + crimson.ROTATION.steps[6:])
        totals = {_run(script, seed, expected=True).result.total_damage for seed in (0, 1)}
        self.assertEqual(len(totals), 1)
        self.assertGreater(totals.pop(), 0)
        self.assertIn("1秒", format_step(("wait_seconds", 1.0)))
        self.assertEqual(list(step_params(("wait_seconds", 1.0))), [((1,), "wait_seconds", 1.0)])

        neighbors = labeled_rotation_neighbors(
            crimson.ROTATION.replace_steps((("press", "burning_rush"), ("wait_seconds", 0.25), ("press", "blaze_axe")), 0),
            TWIN_STRIKER_CRIMSON.rotation_moves, TWIN_STRIKER_CRIMSON.rotation_wait_targets,
            conditions=TWIN_STRIKER_CRIMSON.rotation_conditions)
        seconds = {step[1] for _, script in neighbors for step in script.steps if step[0] == "wait_seconds"}
        self.assertTrue({0.0, 0.5, 1.25} <= seconds, seconds)
        self.assertTrue(all(value >= 0 for value in seconds))
        guarded = [step for _, script in neighbors for step in script.steps
                   if step[0] == "if" and step[2][0] == "wait_seconds"]
        self.assertEqual(guarded, [])


class PressWaitsOnlyWhenItWillFireTest(unittest.TestCase):
    """「押す」は出るまで待つ。待っても出ない（コスト不足など）なら待たずに飛ばし、待っている間に
    そうなればそこで諦める（出ない手を待ちに使えない）。飛ばした手は記録係に理由つきで残る。"""

    def _run(self, steps, until, frame_energy=None):
        from engine.actions import SkillAction
        from engine.rotation.rotation import Rotation
        from engine.simulator import Simulator

        sim = Simulator(CRIMSON_SCENARIO.build(), seed=0, debug_log=True)
        if frame_energy is not None:
            energy = sim.state.resources.get("frame_energy")
            energy.current = frame_energy
        times = []
        actions = []
        for step in steps:
            for action in step:
                if isinstance(action, SkillAction):
                    name = action.skill
                    action.on_accepted = lambda name=name: times.append((name, sim.state.time))
                actions.append(action)
        sim.execute_action(Rotation(actions))
        sim.run(until=until)
        skipped = [(e.time, e.details["skill"], e.details["reason"], e.details["waited"])
                   for e in sim.debug_log.entries if e.title == "skipped"]
        return times, skipped

    def test_long_recast_is_waited_for(self):
        """リキャストは待てば明けるので、長くても待って出す。"""
        from engine.actions import SkillAction
        from scenarios.rotation_script import press

        times, skipped = self._run([press("ignition"), press("ignition"), [SkillAction("blaze_axe")]], until=60)
        self.assertEqual([name for name, _ in times][:3], ["ignition", "ignition", "blaze_axe"])
        self.assertGreater(times[1][1] - times[0][1], 10.0)
        self.assertEqual(skipped, [])

    def test_cost_shortage_is_skipped_without_waiting(self):
        from engine.actions import SkillAction
        from scenarios.rotation_script import SKIP_COST, press

        times, skipped = self._run([press("burning_cross"), [SkillAction("blaze_axe")]], until=3, frame_energy=0)
        self.assertEqual([name for name, _ in times], ["blaze_axe"])
        self.assertLess(times[0][1], 1e-9)
        self.assertEqual(skipped, [(0, "burning_cross", SKIP_COST, False)])

    def test_waits_for_the_previous_cast_before_judging(self):
        """発動中のヒットで入る霊火（ブレイズアクスはヒットの時点）を待ってから払えるかを決める。"""
        from engine.actions import SkillAction
        from scenarios.rotation_script import press

        times, skipped = self._run([[SkillAction("blaze_axe")], press("burning_cross")], until=3, frame_energy=30)
        self.assertEqual([name for name, _ in times], ["blaze_axe", "burning_cross"])
        self.assertEqual(skipped, [])

    def test_gives_up_when_it_becomes_hopeless_while_waiting(self):
        """クロスのチャージを待つ間にラッシュが霊火を払い、払えなくなったらそこで諦める。"""
        from engine.actions import SkillAction
        from scenarios.rotation_script import SKIP_COST, press

        times, skipped = self._run(
            [[SkillAction("burning_cross")], [SkillAction("burning_cross")], press("burning_rush"),
             press("burning_cross")],
            until=8, frame_energy=150,
        )
        self.assertEqual([name for name, _ in times], ["burning_cross", "burning_cross", "burning_rush"])
        self.assertEqual(len(skipped), 1)
        at, name, reason, waited = skipped[0]
        self.assertEqual((name, reason, waited), ("burning_cross", SKIP_COST, True))
        self.assertGreater(at, times[2][1])

    def test_waits_for_the_rush_lockout(self):
        """ラッシュを中止した後のロックは待てば明けるので、押せば待って出る。"""
        from engine.actions import SkillAction
        from scenarios.rotation_script import press

        times, _ = self._run([press("burning_rush"), [SkillAction("blaze_axe", delay=0.5, interrupt=True)],
                              press("burning_rush")], until=5)
        self.assertEqual([name for name, _ in times], ["burning_rush", "blaze_axe", "burning_rush"])
        self.assertGreater(times[2][1] - times[1][1], 0.5)


class ConditionLanguageTest(unittest.TestCase):

    def test_imagine_slots_resolve_to_the_equipped_imagines(self):
        compile_condition(("imagine_expired", "@imagine2"), imagines=("muku_boss", "emerald_horn"))
        with self.assertRaises(ValueError):
            compile_condition(("imagine_expired", "@imagine2"), imagines=("muku_boss",))

    def test_unknown_condition_is_rejected(self):
        with self.assertRaises(ValueError):
            compile_condition(("nope", "x", "<", 1))

    def test_thresholds_are_found_and_replaced_inside_combinations(self):
        condition = ("and", ("resource", "frame_energy", ">=", 50),
                     ("not", ("buff", "ignition", ">", 3.0)))
        params = list(numeric_params(condition))
        self.assertEqual([kind for _, kind, _ in params], ["resource", "buff"])
        path, _, _ = params[1]
        replaced = replace_at(condition, path, 4.0)
        self.assertEqual(replaced[2][1][3], 4.0)
        self.assertEqual(replaced[1], condition[1])

    def test_charge_thresholds_are_tuned_and_bounded(self):
        """チャージ数は整数、次のチャージまでの残りは秒として増減され、範囲の外に出ない。"""
        for condition, kind in ((("charges", "burning_cross", ">=", 2), "charges"),
                                (("charge_remaining", "burning_cross", "<=", 9.0), "charge_remaining")):
            self.assertEqual([k for _, k, _ in numeric_params(condition)], [kind])
            self.assertIn(kind, THRESHOLD_DELTAS)
            self.assertTrue(format_step(("if", condition, ("press", "burning_cross"))))

    def test_steps_format(self):
        text = format_step(("if", ("active", "ignition"), ("crimson",)), {"crimson": "クリムゾン"})
        self.assertIn("クリムゾン", text)
        self.assertTrue(format_step(("wait_until", ALWAYS)))


class ConditionNeighborTest(unittest.TestCase):

    def _neighbors(self, script=crimson.ROTATION):
        tpl = TWIN_STRIKER_CRIMSON
        return labeled_rotation_neighbors(
            script, tpl.rotation_moves, tpl.rotation_wait_targets,
            conditions=tpl.rotation_conditions,
        )

    def _assert_in_bounds(self, script):
        for step in script.steps:
            for _, kind, value in step_params(step):
                low, high = THRESHOLD_KINDS.get(kind, (0.0, None))
                self.assertGreaterEqual(value, low)
                if high is not None:
                    self.assertLessEqual(value, high)

    def test_guard_moves_use_the_template_conditions(self):
        labels = [key for key, _ in self._neighbors()]
        guarded = {key[3] for key in labels if key[0] == "guard"}
        self.assertEqual(guarded, set(TWIN_STRIKER_CRIMSON.rotation_conditions))

    def test_guarded_step_can_be_removed_negated_and_retuned(self):
        start = crimson.ROTATION.replace_steps(
            crimson.ROTATION.steps[:-1] + (("if", ("resource_pct", "crimson_gauge", ">=", 0.95), ("crimson",)),)
        )
        neighbors = dict(self._neighbors(start))
        kinds = {key[0] for key in neighbors}
        self.assertTrue({"unguard", "negate", "reguard", "threshold"} <= kinds)
        for key, script in neighbors.items():
            self._assert_in_bounds(script)
        # 上限1.0を超えない
        raised = [s for k, s in neighbors.items() if k[0] == "threshold" and k[3] == (1, 3)]
        self.assertTrue(raised)
        self.assertTrue(all(s.steps[-1][1][3] <= 1.0 for s in raised))

    def test_imagine_refresh_can_target_one_slot(self):
        """「切れたイマジンを入れ直す」は条件の中でも片方だけに替えられ、片方だけのものは戻せる。"""
        guard = ("resource", "frame_energy", ">=", 100)
        start = crimson.ROTATION.replace_steps(
            crimson.ROTATION.steps + (("if", guard, ("imagines",)),)
        )
        changed = {s.steps[-1] for k, s in self._neighbors(start) if k[0] == "imagine"}
        self.assertTrue({("if", guard, ("imagine", "@imagine1")),
                         ("if", guard, ("imagine", "@imagine2"))} <= changed)
        one = start.replace_steps(start.steps[:-1] + (("imagine", "@imagine2"),))
        back = {s.steps[-1] for k, s in self._neighbors(one) if k[0] == "imagine"}
        self.assertIn(("imagines",), back)
        self.assertIn(("imagine", "@imagine1"), back)
        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        for script in (one, *(s for k, s in self._neighbors(start) if k[0] == "imagine")):
            build_rotation(spec.with_(rotation=script))
        self.assertEqual(format_step(("imagine", "@imagine2")), "2つめのイマジン が切れていれば入れ直す")

    def test_every_condition_neighbor_compiles(self):
        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        for key, script in self._neighbors():
            if key[0] in ("guard", "threshold", "insert"):
                build_rotation(spec.with_(rotation=script))

    def test_without_conditions_no_guard_moves(self):
        tpl = TWIN_STRIKER_CRIMSON
        labels = [key[0] for key, _ in labeled_rotation_neighbors(
            crimson.ROTATION, tpl.rotation_moves, tpl.rotation_wait_targets)]
        self.assertNotIn("guard", labels)

    def test_waits_can_be_replaced_by_the_wait_conditions_of_the_moves(self):
        """「待つ」「条件で待つ」は、候補の手順に出てくる「条件で待つ」へその場で替えられる（待ちの数は増えない）。"""
        tpl = TWIN_STRIKER_CRIMSON
        conditions = wait_conditions(tpl.rotation_moves)
        self.assertIn(crimson.RUSH_UNTIL_CROSS_RUSH_ENDS, conditions)
        self.assertEqual(len(conditions), len(set(conditions)))
        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        for wait in (("wait", "lava_impact", 1.5), ("wait_until", ("charge_remaining", "burning_cross", "<=", 1.5)),
                     ("wait_until", crimson.RUSH_UNTIL_CROSS_RUSH_ENDS)):
            start = RotationScript((("press", "burning_rush"), wait), 0)
            changed = [s for k, s in self._neighbors(start) if k[0] == "rewait"]
            self.assertEqual({s.steps for s in changed},
                             {(start.steps[0], ("wait_until", c)) for c in conditions if ("wait_until", c) != wait})
            for script in changed:
                build_rotation(spec.with_(rotation=script))

    def test_cross_rush_conditions_need_the_ability(self):
        """クロスラッシュの残りを見る候補は、アビリティを取ったビルドでだけ試す。"""
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        optimizer = Optimizer(preset, evaluator=None, log=lambda m: None)
        script = preset.start.rotation_script

        def mentions(spec):
            return any(uses_any(step, {"cross_rush"})
                       for s in optimizer._rotation_neighbors(script, spec).values() for step in s.steps)
        self.assertIn("crimson_cross_rush", preset.start.abilities)
        self.assertTrue(mentions(preset.start))
        # 1つだけ抜くと、その先のアビリティへ届かず組めないので、すべて外したビルドで見る
        self.assertFalse(mentions(preset.start.with_(abilities=())))

    def test_threshold_grid_stays_in_bounds_and_is_distinct(self):
        script = crimson.ROTATION.replace_steps(
            crimson.ROTATION.steps + (("wait_until", ("resource_pct", "crimson_gauge", "<=", 0.9)),)
        )
        grid = list(threshold_grid(script, THRESHOLD_DELTAS, 6))
        candidates = [c for _, c in grid]
        self.assertEqual(len(candidates), len(set(candidates)))
        self.assertNotIn(script, candidates)
        for candidate in candidates:
            self._assert_in_bounds(candidate)


class _RacingStepValueEvaluator:
    """手ごとの効きを決め打ちにした評価器（`test_optimizer._StepValueEvaluator` にレースを足したもの）。"""

    simulations = 0

    def __init__(self, effects):
        self.effects = effects

    def ensure(self, specs, runs):
        pass

    def estimate(self, spec, runs):
        value = 1 + sum(self.effects.get(step, 0.0) for step in spec.rotation_script.steps)
        values = tuple(value * (1 + 0.03 * ((seed * 7) % 5 - 2)) for seed in range(runs))
        mean = sum(values) / runs
        stdev = (sum((v - mean) ** 2 for v in values) / (runs - 1)) ** 0.5
        return Estimate(mean=mean, stdev=stdev, runs=runs, values=values)

    def race(self, candidates, stages, keep=None, measured=None):
        estimates = {spec: self.estimate(spec, stages[-1]) for spec in candidates}
        if measured is not None:
            measured.update(estimates)
        return sorted(estimates.items(), key=lambda item: -item[1].mean)


class RotationMethodTest(unittest.TestCase):

    def test_race_stages(self):
        stages, keep = (4, 8, 32, 128), (None, 12, 4)
        self.assertEqual(METHODS["standard"].race_stages(stages, keep), (stages, keep))
        self.assertEqual(METHODS["fast"].race_stages(stages, keep), ((4, 8, 32), (None, 12)))
        self.assertEqual(
            METHODS["precise"].race_stages(stages, keep),
            ((4, 8, 32, 128, 256), (None, 12, 4, 2)),
        )
        # --quick の段でも形が崩れない
        for method in METHODS.values():
            s, k = method.race_stages((2, 4), (12,))
            self.assertEqual(len(k), len(s) - 1)

    def test_unknown_method_is_rejected(self):
        with self.assertRaises(ValueError):
            rotation_method("nope")
        with self.assertRaises(ValueError):
            Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                      log=lambda m: None, rotation_method="nope")

    def test_basic_method_has_no_condition_moves(self):
        optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                              log=lambda m: None, rotation_method="basic")
        labels = {key[0] for key in optimizer._rotation_neighbors(crimson.ROTATION)}
        self.assertNotIn("guard", labels)
        optimizer.rotation_method = METHODS["standard"]
        labels = {key[0] for key in optimizer._rotation_neighbors(crimson.ROTATION)}
        self.assertIn("guard", labels)

    def test_empty_imagine_slots_are_never_targeted(self):
        """イマジンを外した枠（`@imagine1`/`@imagine2`）を指す近傍は作らない（組めずに止まっていた）。
        出発点のローテーションが空いた枠を指していれば、その手順を除いて始める。"""
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        tpl_imagines = set(preset.start.imagines)
        for keep in (0, 1):
            skills = tuple(s for s in preset.start.skills if s not in tpl_imagines)
            skills += preset.start.imagines[:keep]
            steps = (("imagine", "@imagine2"), ("imagines",), ("press", "burning_rush"),
                     ("wait", "lava_impact", 1.5), ("press", "blaze_axe"))
            start = preset.start.with_(
                skills=skills, rotation=preset.start.rotation_script.replace_steps(steps, 1),
            )
            optimizer = Optimizer(replace(preset, start=start), evaluator=None, log=lambda m: None)
            self.assertNotIn(("imagine", "@imagine2"), optimizer.start.rotation_script.steps)
            empty = {"@imagine1", "@imagine2"} if keep == 0 else {"@imagine2"}
            spec = optimizer.start
            for script in optimizer._rotation_neighbors(spec.rotation_script, spec).values():
                build_rotation(spec.with_(rotation=script))   # 組める
                text = repr(script.steps)
                self.assertFalse(any(name in text for name in empty), script.steps)

    def test_line_search_reaches_a_threshold_that_single_steps_miss(self):
        """良い値が ±1秒の外（1.5 → 3.0）にあり途中に勾配が無いとき、山登りの近傍には無いが、
        精度用の格子探索は届く。"""
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        steps = (("press", "burning_rush"), ("wait", "lava_impact", 1.5), ("press", "blaze_axe"))
        spec = preset.start.with_(rotation=preset.start.rotation_script.replace_steps(steps, 0))
        target = ("wait", "lava_impact", 3.0)
        evaluator = _RacingStepValueEvaluator({target: 0.05})
        optimizer = Optimizer(preset, evaluator=evaluator, log=lambda m: None,
                              rotation_method="precise")

        neighbors = optimizer._rotation_neighbors(spec.rotation_script).values()
        self.assertFalse(any(target in script.steps for script in neighbors))

        found = optimizer.line_search_rotation(spec)
        self.assertIn(target, found.rotation_script.steps)


class CycleTest(unittest.TestCase):
    """周回は戦闘の終わりまで繰り返す（以前は30周で尽き、周の短いビルドは途中から何も押さなくなった）。"""

    def _rotation(self, *cycle, opening=()):
        return crimson.rotation(script=RotationScript(tuple(opening) + cycle, len(opening)))

    def _run(self, rotation, duration, first_hit=True):
        scenario = replace(CRIMSON_SCENARIO, rotation=lambda: rotation, duration=duration,
                           clock_from_first_hit=first_hit)
        return scenario.run(seed=0, expected_damage=True)

    def test_cycle_lasts_until_the_end_of_a_long_battle(self):
        """2秒ほどの周回を200秒: 並べて書いた長い周回と同じ経過で、終わりの方まで押している。"""
        lap = (("press", "blazing_swing"), ("wait_seconds", 2.0))
        short = self._run(self._rotation(*lap), 200)
        long = self._run(self._rotation(*lap * 10), 200)
        self.assertEqual(short.result.total_damage, long.result.total_damage)
        self.assertGreater(counter(short.state, uses_key("blazing_swing")).value, 60)

    def test_without_a_battle_time_the_rotation_ends(self):
        """戦闘時間が無い実行は、これまでどおり30周で終わる。一度もヒットしない実行も終わる。"""
        lap = (("press", "blazing_swing"), ("wait_seconds", 1.0))
        sim = self._run(self._rotation(*lap), None)
        self.assertEqual(counter(sim.state, uses_key("blazing_swing")).value, 30)
        idle = self._run(self._rotation(("wait_seconds", 1.0)), 10)
        self.assertIsNone(idle.result.first_hit_time)

    def test_laps_that_do_nothing_still_let_the_time_pass(self):
        """全部の手が空振りする周が続いても、同じ時刻で回り続けず、使えるようになればまた押す。"""
        sim = self._run(self._rotation(("use", "blaze_axe"), ("use", "ignition")), 60)
        self.assertGreater(counter(sim.state, uses_key("blaze_axe")).value, 4)

    def test_native_battle_agrees_on_a_long_battle(self):
        from native_sim import runner
        from optimizer.evaluator import run_seeds, run_seeds_python
        if runner.library() is None:
            self.skipTest("Rust の DLL が無い")
        start = PRESETS["s4_twin_striker_crimson_320_3min"].start
        for steps in ((("press", "blaze_axe"), ("press", "burning_rush"), ("wait_seconds", 1.0)),
                      (("use", "burning_cross"), ("use", "ignition"))):
            spec = start.with_(rotation=RotationScript(steps, 0), battle=(("duration", 240.0),))
            self.assertEqual(list(run_seeds(spec, (0,))), list(run_seeds_python(spec, (0,))))


class RotationStartsTest(unittest.TestCase):
    """今のローテーションとは別の出発点からも登る（`Optimizer.explore_rotation_starts`）。"""

    PRESET = PRESETS["s4_twin_striker_crimson_320_3min"]

    def _optimizer(self, effects=None, **kwargs):
        return Optimizer(self.PRESET, evaluator=_RacingStepValueEvaluator(effects or {}), log=lambda m: None,
                         blocks=("rotation",), rotation_method="standard", **kwargs)

    def test_doubled_cycle_is_the_same_battle(self):
        from optimizer.evaluator import run_seeds
        spec = self.PRESET.start
        starts = dict(self._optimizer().rotation_starts(spec))
        doubled = starts["2周ぶん"]
        self.assertEqual(doubled.cycle, spec.rotation_script.cycle * 2)
        self.assertEqual(run_seeds(spec, (0, 1)), run_seeds(spec.with_(rotation=doubled), (0, 1)))

    def test_long_cycles_are_not_doubled(self):
        from optimizer.optimizer import DOUBLED_CYCLE_LIMIT
        script = RotationScript((("press", "burning_rush"),) * (DOUBLED_CYCLE_LIMIT + 1), 0)
        starts = dict(self._optimizer().rotation_starts(self.PRESET.start.with_(rotation=script)))
        self.assertNotIn("2周ぶん", starts)

    def test_every_start_can_be_built_and_uses_only_equipped_skills(self):
        for preset in PRESETS.values():
            optimizer = Optimizer(preset, evaluator=None, log=lambda m: None, rotation_method="standard")
            for _, script in optimizer.rotation_starts(preset.start):
                build_rotation(preset.start.with_(rotation=script))
        skills = tuple("lava_impact" if s == "burning_gear" else s for s in self.PRESET.start.skills)
        spec = self.PRESET.start.with_(skills=skills)
        skeleton = dict(self._optimizer().rotation_starts(spec))["骨組み1"]
        self.assertNotIn("burning_gear", repr(skeleton.steps))
        self.assertEqual(skeleton.cycle[0], ("use", "ignition"))   # 開幕の手を抜いた分、周回の開始もずれる
        build_rotation(spec.with_(rotation=skeleton))

    def _start(self):
        script = RotationScript((("press", "burning_rush"), ("press", "blaze_axe")), 0)
        return replace(self.PRESET, start=self.PRESET.start.with_(rotation=script))

    def test_better_start_is_adopted_without_leaking_its_memory(self):
        """骨組みだけにある手が効くなら乗り換える。登る間の手の記憶・採用の履歴は残らず、手持ちには足される。"""
        only_skeleton = ("use", "burning_cross")
        optimizer = self._optimizer({only_skeleton: 0.05})
        spec = self._start().start
        optimizer.rotation_pool = [spec.rotation_script]
        found = optimizer.explore_rotation_starts(spec)
        self.assertIn(only_skeleton, found.rotation_script.steps)
        self.assertEqual(set(optimizer.memory), {"ローテーション（別の出発点）"})
        self.assertEqual([label for label, _, _ in optimizer.history], ["ローテーション（別の出発点）"])
        self.assertIn(spec.rotation_script, optimizer.rotation_pool)
        self.assertIn(found.rotation_script, optimizer.rotation_pool)

    def test_worse_starts_are_not_adopted(self):
        optimizer = self._optimizer({("use", "burning_cross"): -0.05, ("use", "burning_gear"): -0.05})
        spec = self._start().start
        self.assertEqual(optimizer.explore_rotation_starts(spec), spec)

    def test_quick_methods_do_not_explore(self):
        self.assertEqual({name for name, m in METHODS.items() if not m.starts}, {"basic", "fast"})


class ConciseMethodTest(unittest.TestCase):
    """手数の少ないローテーションに絞る手法 `concise`（`Objective.step_cost`・`rotation_search.complexity`）。"""

    PRESET = PRESETS["s4_twin_striker_crimson_320_3min"]
    LAP = (("press", "blaze_axe"), ("press", "burning_rush"), ("wait_seconds", 3.0))

    def _optimizer(self, evaluator=None, **kwargs):
        return Optimizer(self.PRESET, evaluator=evaluator, log=lambda m: None, blocks=("rotation",),
                         rotation_method="concise", **kwargs)

    def _spec(self, steps, loop_from=0):
        return self.PRESET.start.with_(rotation=RotationScript(tuple(steps), loop_from))

    def test_complexity_counts_buttons_waits_and_conditions(self):
        from optimizer.rotation_search import complexity, step_complexity
        a, b = ("active", "ignition"), ("resource", "frame_energy", ">=", 50)
        press = ("press", "blaze_axe")
        for step, expected in (
            (press, 1), (("wait_seconds", 1.0), 1), (("basic_cancel", "burning_cross"), 2),
            (("wait_until", a), 1), (("wait_until", ("not", ("or", a, b))), 2),
            (("if", a, press), 2), (("if", ("and", a, b), press), 3),
            (("if_steps", a, (press, press)), 3), (("wrath_axe",), 0),
        ):
            self.assertEqual(step_complexity(step), expected, step)
        self.assertEqual(complexity(RotationScript((press, press, ("if", a, press)), 1)), 4)

    def test_laps_take_one_lap_out_of_a_doubled_cycle(self):
        from optimizer.rotation_search import laps, one_lap
        opening = (("use", "ignition"),)
        doubled = RotationScript(opening + self.LAP * 2, 1)
        self.assertEqual(one_lap(doubled), RotationScript(opening + self.LAP, 1))
        # 2周目が1周目と違うなら、繰り返しではないが、どちらの1周も取り出せる
        other = self.LAP[:2] + (("press", "burning_cross"), ("wait_seconds", 1.0))
        uneven = RotationScript(opening + self.LAP + other, 1)
        self.assertEqual(one_lap(uneven), uneven)
        found = laps(uneven)
        for lap in (self.LAP, other):
            self.assertIn(RotationScript(opening + lap, 1), found)
        self.assertTrue(all(len(script.cycle) < len(uneven.cycle) for script in found))
        for script in found:
            build_rotation(self.PRESET.start.with_(rotation=script))

    def test_is_the_default_method(self):
        from optimizer.rotation_methods import DEFAULT_METHOD
        self.assertEqual(DEFAULT_METHOD, "concise")
        optimizer = Optimizer(self.PRESET, evaluator=None, log=lambda m: None)
        self.assertEqual(optimizer.rotation_method.name, "concise")

    def test_other_methods_compare_the_raw_damage(self):
        for name in set(METHODS) - {"concise"}:
            optimizer = Optimizer(self.PRESET, evaluator=None, log=lambda m: None, rotation_method=name)
            self.assertTrue(optimizer.objective.is_raw, name)
        self.assertFalse(self._optimizer().objective.is_raw)

    def _evaluator(self, values):
        from optimizer.evaluator import Evaluator
        evaluator = Evaluator(workers=1)
        for spec, mean in values.items():
            evaluator._cache[spec] = {seed: mean * (1 + 0.01 * (seed % 3 - 1)) for seed in range(256)}
        return evaluator

    def test_a_step_must_earn_its_cost(self):
        """1手足した伸びが差し引く割合に届かなければ採らず、超えれば採る。1手減らす損が小さければ減らす。"""
        from optimizer.rotation_methods import CONCISE_STEP_COST as cost
        short = self._spec(self.LAP)
        long = self._spec(self.LAP + (("press", "burning_cross"),))
        for gain, expected in ((cost * 0.7, short), (cost * 1.5, long)):
            for current, other in ((short, long), (long, short)):
                evaluator = self._evaluator({short: 1000.0, long: 1000.0 * (1 + gain)})
                optimizer = self._optimizer(evaluator)
                self.assertEqual(optimizer._choose("ローテーション", current, [other]), expected)
                self.assertEqual(evaluator.estimate(short, 128).mean, statistics.mean(
                    evaluator._cache[short][s] for s in range(128)))   # 推定そのものには差し引かない

    def test_tail_objective_can_be_combined(self):
        """下位の平均の目的と合わせても、平均が下がっていないかは同じ差し引きで見る。"""
        from optimizer.rotation_methods import CONCISE_STEP_COST as cost
        short = self._spec(self.LAP)
        long = self._spec(self.LAP + (("press", "burning_cross"),))
        optimizer = self._optimizer(self._evaluator({short: 1000.0, long: 1000.0 * (1 + cost * 0.7)}),
                                    objective="tail", stages=(8, 32), keep=(4,))
        self.assertEqual(optimizer._choose("ローテーション", long, [short]), short)

    def test_starts_are_single_laps(self):
        uneven = self._spec(self.LAP + self.LAP[:2] + (("press", "burning_cross"), ("wait_seconds", 1.0)))
        optimizer = self._optimizer(_RacingStepValueEvaluator({}))
        starts = dict(optimizer.rotation_starts(uneven))
        self.assertEqual(set(starts), {"1周ぶん", "骨組み1"})
        self.assertLess(len(starts["1周ぶん"].cycle), len(uneven.rotation_script.cycle))
        template_start = optimizer.template.rotation_starts[0]
        self.assertEqual(len(starts["骨組み1"].cycle) * 2, len(template_start.cycle))
        for script in starts.values():
            build_rotation(uneven.with_(rotation=script))


class ComposeMethodTest(unittest.TestCase):
    """条件を最適化が自分で組み立てる手法 `compose`（`optimizer/condition_compose.py`）。"""

    A = ("remaining", "ignition", "<=", 0.0)
    B = ("charges", "burning_cross", ">=", 1)
    C = ("resource", "frame_energy", ">=", 50)
    D = ("boiling",)

    def _optimizer(self, evaluator=None, preset="s4_twin_striker_crimson_320_3min", **kwargs):
        return Optimizer(PRESETS[preset], evaluator=evaluator, log=lambda m: None,
                         rotation_method="compose", **kwargs)

    def _spec(self, steps, loop_from=0):
        start = PRESETS["s4_twin_striker_crimson_320_3min"].start
        return start.with_(rotation=start.rotation_script.replace_steps(steps, loop_from))

    def test_normalize_keeps_the_meaning(self):
        from optimizer.condition_compose import normalize
        a, b, c = self.A, self.B, self.C
        self.assertEqual(normalize(("or", a, ("or", b, a))), ("or", a, b))
        self.assertEqual(normalize(("and", a, a)), a)
        self.assertEqual(normalize(("or", ("and", a, b), c)), ("or", ("and", a, b), c))

    def test_variants_are_one_change_within_the_limit(self):
        from optimizer.condition_compose import MAX_ATOMS, atom_count, variants
        a, b, c, d = self.A, self.B, self.C, self.D
        found = variants(("or", ("and", a, b), c), (a, b, c, d))
        self.assertEqual(len(found), len(set(found)))
        self.assertNotIn(("or", ("and", a, b), c), found)
        for expected in (("or", ("and", a, b, d), c), ("and", a, b), ("or", a, b, c), ("or", ("and", d, b), c),
                         ("and", a, b, c)):
            self.assertIn(expected, found)
        self.assertTrue(all(atom_count(v) <= MAX_ATOMS for v in found))
        full = ("or", ("and", a, b), c, d)
        self.assertTrue(all(atom_count(v) <= MAX_ATOMS for v in variants(full, (a, b, c, d))))

    def test_simplified_drops_one_atom_at_any_depth(self):
        from optimizer.condition_compose import simplified
        a, b, c = self.A, self.B, self.C
        self.assertEqual(set(simplified(("or", ("and", a, b), c))),
                         {("and", a, b), c, ("or", b, c), ("or", a, c)})
        self.assertEqual(simplified(("not", ("or", a, b))), [("not", b), ("not", a)])
        self.assertEqual(simplified(a), [])

    def test_atoms_follow_the_build(self):
        """部品は装備しているスキル・選んでいるアビリティのものだけ。イマジンの部品は作らない。"""
        optimizer = self._optimizer()
        spec = optimizer.start
        atoms = optimizer._condition_atoms(spec)
        names = repr(atoms)
        self.assertIn(("charges", "burning_cross", ">=", 1), atoms)
        for name in set(optimizer.template.mastery_skills) - set(spec.skills):
            self.assertNotIn(name, names)
        for name in spec.imagines:
            self.assertNotIn(name.split(":")[0], names)
        self.assertIn("cross_rush", names)
        without = spec.with_(abilities=())   # 1つだけ抜くと、その先へ届かず組めない
        self.assertNotIn("cross_rush", repr(optimizer._condition_atoms(without)))
        self.assertNotIn("charges", {a[0] for a in optimizer._condition_atoms(without)})

    def test_every_candidate_can_be_built(self):
        for preset in ("s4_twin_striker_crimson_320_3min", "s4_twin_striker_formless_320_3min"):
            optimizer = self._optimizer(preset=preset)
            spec = optimizer.start
            waiting = spec.rotation_script.steps + (("wait_until", ("remaining", "vortex_impact", "<=", 1.0)),)
            script = spec.rotation_script.replace_steps(waiting, spec.rotation_script.loop_from)
            neighbors = optimizer._rotation_neighbors(script, spec)
            self.assertIn("compose", {key[0] for key in neighbors})
            from optimizer.condition_compose import enumerated_waits
            forms = enumerated_waits(script, optimizer._condition_atoms(spec))
            self.assertEqual(len(forms), len(dict(forms)))
            for candidate in [*neighbors.values(), *(c for _, c in forms[::25])]:
                build_rotation(spec.with_(rotation=candidate))

    def test_other_methods_do_not_compose(self):
        for name in set(METHODS) - {"compose"}:
            optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                                  log=lambda m: None, rotation_method=name)
            spec = optimizer.start
            labels = {key[0] for key in optimizer._rotation_neighbors(spec.rotation_script, spec)}
            self.assertNotIn("compose", labels)

    def test_enumeration_reaches_a_condition_that_needs_two_atoms_at_once(self):
        """2つの部品がそろって初めて良くなる条件は、1つずつの組み立てでは届かず、総当たりは届く。
        軽い詰め直し（`prune=False`）では総当たりをしない。"""
        target = ("wait_until", ("or", ("and", ("remaining", "vortex_impact", "<=", 0.0), self.B), self.A))
        spec = self._spec((("press", "burning_rush"), ("wait_seconds", 1.0), ("press", "blaze_axe")))
        optimizer = self._optimizer(_RacingStepValueEvaluator({target: 0.05}))
        neighbors = optimizer._rotation_neighbors(spec.rotation_script, spec).values()
        self.assertFalse(any(target in script.steps for script in neighbors))
        self.assertIn(target, optimizer.search_wait_conditions(spec).rotation_script.steps)
        self.assertNotIn(
            target, optimizer.optimize_rotation(spec, max_iterations=3, prune=False).rotation_script.steps)

    def test_prune_drops_idle_atoms_from_the_condition(self):
        a, b, c = self.A, self.B, self.C
        steps = (("press", "burning_rush"), ("wait_until", ("or", ("and", a, b), c)), ("press", "blaze_axe"))
        # (a かつ b) だけが効く
        values = {step: 0.05 for step in steps[::2]}
        values[steps[1]] = values[("wait_until", ("and", a, b))] = 0.05
        optimizer = self._optimizer(_RacingStepValueEvaluator(values))
        optimizer._dead_steps = lambda spec, runs: []
        pruned = optimizer.prune_rotation(self._spec(steps))
        self.assertEqual(pruned.rotation_script.steps[1], ("wait_until", ("and", a, b)))
        optimizer.rotation_method = METHODS["standard"]
        self.assertEqual(optimizer.prune_rotation(self._spec(steps)).rotation_script.steps, steps)

    def test_native_runs_composed_conditions(self):
        """組んだ条件も Rust の戦闘が Python と同じ値で回す。"""
        from native_sim import runner
        from optimizer.condition_compose import enumerated_waits
        from optimizer.evaluator import run_seeds, run_seeds_python
        if runner.library() is None:
            self.skipTest("DLL が無い")
        optimizer = self._optimizer()
        spec = optimizer.start.with_(battle=(("duration", 30.0),))
        forms = enumerated_waits(spec.rotation_script, optimizer._condition_atoms(spec))
        for _, script in forms[::len(forms) // 6]:
            candidate = spec.with_(rotation=script)
            self.assertEqual(list(run_seeds(candidate, (0,))), list(run_seeds_python(candidate, (0,))))


class RotationPoolNestedTest(unittest.TestCase):

    def test_conditional_steps_round_trip(self):
        import tempfile
        from pathlib import Path
        from optimizer.rotation_pool import load_pool, save_pool

        script = crimson.ROTATION.replace_steps(crimson.ROTATION.steps + (
            ("if", ("and", ("active", "ignition"), ("resource", "frame_energy", ">=", 50)),
             ("press", "burning_cross")),
            ("wait_until", ("resource_pct", "crimson_gauge", "<=", 0.3)),
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pool.json"
            save_pool(path, [script])
            loaded = load_pool(path)
        self.assertEqual(loaded, [script])
        hash(loaded[0])


if __name__ == "__main__":
    unittest.main()


class StepBlockTest(unittest.TestCase):
    """`("if_steps", 条件, (手順, ...))`: 条件が真のときだけ一連の手順をまとめて行う（最適化は作らない）。"""

    # 周回の「特殊 → クロス → ラーヴァ」の3手（標準ローテーションの 7〜9 番目）
    WINDOW = slice(7, 10)

    def _block(self, condition):
        steps = crimson.ROTATION.steps
        block = ("if_steps", condition, steps[self.WINDOW])
        return crimson.ROTATION.replace_steps(steps[:self.WINDOW.start] + (block,) + steps[self.WINDOW.stop:])

    def test_true_block_is_the_same_as_the_plain_steps(self):
        for seed in (0, 1):
            self.assertEqual(_run(self._block(ALWAYS), seed).result.total_damage,
                             _run(crimson.ROTATION, seed).result.total_damage)

    def test_false_block_is_the_same_as_removing_the_steps(self):
        steps = crimson.ROTATION.steps
        removed = crimson.ROTATION.replace_steps(steps[:self.WINDOW.start] + steps[self.WINDOW.stop:])
        self.assertEqual(_run(self._block(NEVER), 0, expected=True).result.total_damage,
                         _run(removed, 0, expected=True).result.total_damage)

    def test_nested_block_is_rejected_and_format(self):
        nested = crimson.ROTATION.replace_steps(
            (("if_steps", ALWAYS, (("if_steps", ALWAYS, (("press", "blaze_axe"),)),)),) + crimson.ROTATION.steps[1:])
        with self.assertRaises(ValueError):
            crimson.rotation(script=nested)
        text = format_step(("if_steps", ("resource", "frame_energy", ">=", 50),
                            (("press", "blaze_axe"), ("press", "burning_cross"))))
        self.assertEqual(text, "もし frame_energy ≧ 50 なら: 押す blaze_axe → 押す burning_cross")

    def test_optimizer_neighbors_never_create_blocks(self):
        """近傍は if_steps を作らず、組んである if_steps を if で包みもしない（消す・しきい値を動かすだけ）。"""
        script = self._block(("resource", "frame_energy", ">=", 50))
        neighbors = labeled_rotation_neighbors(
            script, TWIN_STRIKER_CRIMSON.rotation_moves, TWIN_STRIKER_CRIMSON.rotation_wait_targets,
            TWIN_STRIKER_CRIMSON.rotation_conditions,
        )
        self.assertTrue(neighbors)
        for _, candidate in neighbors:
            blocks = [s for s in candidate.steps if s[0] == "if_steps"]
            self.assertLessEqual(len(blocks), 1)
            self.assertFalse(any(s[0] == "if" and s[2][0] == "if_steps" for s in candidate.steps))
        # しきい値は動かす
        self.assertTrue(any(
            s[0] == "if_steps" and s[1][-1] != 50 for _, c in neighbors for s in c.steps
        ))
        plain = labeled_rotation_neighbors(
            crimson.ROTATION, TWIN_STRIKER_CRIMSON.rotation_moves, TWIN_STRIKER_CRIMSON.rotation_wait_targets,
            TWIN_STRIKER_CRIMSON.rotation_conditions,
        )
        self.assertFalse(any(s[0] == "if_steps" for _, c in plain for s in c.steps))


class PsychoscopeConditionTest(unittest.TestCase):
    """心相晶の固有効果のリキャストの残り（`("psychoscope", 比較, 秒)`）。"""

    def _sampled(self, scenario, script=None):
        from engine.simulator import Simulator
        from scenarios.rotation_conditions import psychoscope_remaining

        character = scenario.build()
        simulator = Simulator(character, seed=0, target=scenario.target)
        if scenario.setup:
            scenario.setup(simulator)
        samples = []

        def sample(s):
            samples.append(psychoscope_remaining(s))
        simulator.schedule_periodic(0.1, sample)
        rotation = scenario.rotation() if script is None else scenario.rotation(script=script)
        simulator.execute_action(rotation)
        simulator.run(until=30)
        return samples

    def test_reads_the_dream_arrow_rain_cooldown(self):
        from game_data.factor_patterns.dream_arrow_rain import Volley
        from scenarios import twin_striker_crimson_oath as oath

        samples = self._sampled(oath.SCENARIO)
        self.assertTrue(any(v > 0 for v in samples))
        self.assertTrue(any(v == 0 for v in samples))
        self.assertTrue(all(0 <= v <= Volley.ICD + 1e-9 for v in samples))

    def test_without_a_timer_it_is_zero(self):
        from types import SimpleNamespace
        from scenarios.rotation_conditions import psychoscope_remaining

        fake = SimpleNamespace(character=SimpleNamespace(factor_modifiers=()), state=SimpleNamespace(time=3.0))
        self.assertEqual(psychoscope_remaining(fake), 0.0)

    def test_rush_until_the_arrow_is_nearly_ready(self):
        """Maxroll の S4 の炎舞の「Phantom Arrow Psychoscope が残り約1.25秒になるまでラッシュ」を書ける。"""
        from scenarios import twin_striker_crimson_oath as oath

        condition = ("psychoscope", "<=", 1.25)
        self.assertEqual(list(numeric_params(condition)), [((2,), "psychoscope", 1.25)])
        self.assertIn("1.25秒", format_step(("wait_until", condition)))
        base = crimson.ROTATION
        rush = ("press", "burning_rush")
        cycle = tuple(s for step in base.cycle for s in ((step, ("wait_until", condition)) if step == rush else (step,)))
        script = base.replace_steps(base.opening + cycle)
        self.assertNotEqual(script, crimson.ROTATION)
        scenario = replace(oath.SCENARIO, rotation=lambda script=script: oath.SCENARIO.rotation(script=script))
        self.assertGreater(scenario.run(seed=0).result.total_damage, 0)
        self.assertIn("psychoscope", THRESHOLD_DELTAS)


class EffectConditionTest(unittest.TestCase):
    """アビリティなどが付ける効果の条件（`effect`/`effect_remaining`/`effect_stacks`。`scenarios/rotation_effects.py`）。"""

    def _sample(self, conditions):
        from engine.simulator import Simulator

        scenario = CRIMSON_SCENARIO
        simulator = Simulator(scenario.build(), seed=0, target=scenario.target)
        if scenario.setup:
            scenario.setup(simulator)
        predicates = [compile_condition(c) for c in conditions]
        samples = []
        simulator.schedule_periodic(0.1, lambda s: samples.append(tuple(p(s) for p in predicates)))
        simulator.execute_action(scenario.rotation())
        simulator.run(until=30)
        return samples

    def test_cross_rush_and_raging_flame_edge_are_read(self):
        from game_data.abilities.twin_striker_crimson import RagingFlameEdge1

        samples = self._sample([
            ("effect", "cross_rush"),
            ("effect_remaining", "cross_rush", ">", 0.0),
            ("effect_stacks", "raging_flame_edge", ">", RagingFlameEdge1.CAP),
            ("effect_stacks", "raging_flame_edge", ">=", 1),
            # クロスは自分のバフを持たないので、スキルのバフの条件は常に偽
            ("active", "burning_cross"),
        ])
        on = [s[0] for s in samples]
        self.assertIn(True, on)
        self.assertIn(False, on)
        self.assertEqual(on, [s[1] for s in samples])   # 付いている ⇔ 残り>0
        self.assertNotIn(True, [s[2] for s in samples])
        self.assertIn(True, [s[3] for s in samples])
        self.assertNotIn(True, [s[4] for s in samples])

    def test_unknown_effect_is_rejected_and_thresholds_are_found(self):
        with self.assertRaises(ValueError):
            compile_condition(("effect", "no_such_effect"))
        condition = ("effect_stacks", "raging_flame_edge", ">=", 2)
        self.assertEqual(list(numeric_params(condition)), [((3,), "effect_stacks", 2)])
        self.assertIn("effect_stacks", THRESHOLD_DELTAS)
        self.assertIn("クロスラッシュ", format_step(("if", ("effect", "cross_rush"), ("press", "burning_rush"))))
