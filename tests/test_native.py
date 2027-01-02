"""Rust の戦闘（`native/`）が Python とビット単位で同じ合計を返すこと。GUI のスキル別の内訳（`mean_result`）・
一度も出ない手（`fired_steps`）・影の評価（`run_shadow`）・期待値の1本道（`expected_total`）も同じであること。

DLL（`native/target/release/resosim_native.dll`。`cd native; cargo build --release`）が無ければ飛ばす。
候補をランダムに作って広く比べるのは `python -m native_sim.verify`（`src/ResoSim` で）。
"""

import itertools
import json
import unittest

import _bootstrap  # noqa: F401

from native_sim import runner
from native_sim.export import export_spec
from native_sim.verify import _with_imagines
from optimizer import battle, presets
from optimizer.evaluator import run_seeds_python

PRESET = "s4_twin_striker_crimson_320_3min"
SEEDS = (0, 1, 2)
FLAME_FLASH = "crimson_flame_flash"


def start_spec():
    return presets.PRESETS[PRESET].start


def flame_flash_spec(singularity="twin_striker_s4_singularity_x3_g3"):
    """出発点の特異点を替え、炎舞一閃を取ったビルド（ポイントの分は別のアビリティを外す）。"""
    from native_sim.verify import _optimizer
    spec = start_spec()
    opt, _ = _optimizer()
    named = frozenset(opt.tree.named(spec.abilities)) | {FLAME_FLASH}
    factors = tuple(singularity if "singularity" in name else name for name in spec.factors)
    # 外すアビリティは決め打ちにしない（出発点を最適化し直すと、外せば収まるものが変わる）
    for count in (1, 2):
        for dropped in itertools.combinations(sorted(named - {FLAME_FLASH}), count):
            built = opt._complete(spec, named - set(dropped))
            if built is not None:
                return built.with_(factors=factors)
    raise AssertionError("炎舞一閃を取れる組み合わせが無い")


class ExportTest(unittest.TestCase):
    def test_export_is_json_with_the_equipped_skills(self):
        data = json.loads(export_spec(start_spec()))
        self.assertEqual(data["job"]["id"], "twin_striker_crimson")
        names = {data["modifiers"][i]["props"].get("name") for i in data["skills"]}
        self.assertIn("burning_rush", names)


class StaleLibraryTest(unittest.TestCase):
    """ソースと合わない DLL（ソースを更新してビルドし直していない）は使わない。"""

    def _fake(self, built):
        class Getter:
            restype = None

            def __call__(self):
                return built.encode("ascii")

        class Lib:
            resosim_source_hash = Getter()

        return Lib()

    def _repo_dll(self):
        import os
        return os.path.join(runner._REPO_RELEASE, "resosim_native.dll")

    def test_dll_built_from_other_sources_is_stale(self):
        expected = runner.source_hash()
        self.assertIsNotNone(expected)
        self.assertIsNone(runner._stale(self._fake(expected), self._repo_dll()))
        self.assertIsNotNone(runner._stale(self._fake("0" * 16), self._repo_dll()))

    def test_dll_without_the_hash_is_stale(self):
        self.assertIsNotNone(runner._stale(object(), self._repo_dll()))

    def test_crlf_does_not_change_the_hash(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as lf, tempfile.TemporaryDirectory() as crlf:
            for root, text in ((lf, b"a\nb\n"), (crlf, b"a\r\nb\r\n")):
                os.makedirs(os.path.join(root, "content"))
                with open(os.path.join(root, "content", "x.rs"), "wb") as f:
                    f.write(text)
            self.assertEqual(runner.source_hash(lf), runner.source_hash(crlf))

    @unittest.skipIf(runner.library() is None, "Rust の DLL が無い")
    def test_the_built_dll_matches_the_sources(self):
        self.assertIsNone(runner.stale_reason)


@unittest.skipIf(runner.library() is None, "Rust の DLL が無い")
class NativeMatchesPythonTest(unittest.TestCase):
    def assert_same(self, spec):
        native = runner.run_seeds_native(spec, SEEDS)
        self.assertIsNotNone(native, f"Rust が扱えない: {runner.last_unsupported}")
        self.assertEqual(list(native), list(run_seeds_python(spec, SEEDS)))

    def test_preset_start(self):
        self.assert_same(start_spec())

    def test_singularity_x3_with_flame_flash(self):
        spec = flame_flash_spec()
        self.assertIn(FLAME_FLASH, spec.abilities)
        self.assert_same(spec)
        self.assert_same(spec.with_(battle=battle.normalize({"target": "dummies5"})))

    def test_derived_final_strike(self):
        """最後の一撃への派生: ラッシュ中に押し直す・派生を待って単独で押す・条件つきで押す。"""
        from scenarios.rotation_script import RotationScript

        base = (("use", "ignition"), ("press", "blaze_axe"), ("press", "burning_cross"), ("press", "burning_rush"))
        for factor in ("twin_striker_s4_singularity_x3_g3", "twin_striker_s4_singularity_x4_g3"):
            spec = flame_flash_spec(factor)
            for steps in (
                (("wait_seconds", 3.0), ("press", "burning_rush"), ("wait_seconds", 2.0)),
                (("wait_until", ("final_strike_ready",)), ("final_strike",)),
                (("wait_seconds", 4.0), ("if", ("final_strike_ready",), ("final_strike",))),
            ):
                with self.subTest(factor=factor, steps=steps):
                    self.assert_same(spec.with_(rotation=RotationScript(steps=base + steps, loop_from=0)))

    def test_five_targets(self):
        self.assert_same(start_spec().with_(battle=battle.normalize({"target": "dummies5"})))

    def test_axe_targets(self):
        for settings in ({"target": "dummies5", "axe_targets": 4}, {"target": "enemy", "count": 10, "axe_targets": 10}):
            with self.subTest(settings=settings):
                self.assert_same(start_spec().with_(battle=battle.normalize(settings)))

    def test_hp_declines_with_time(self):
        for count in (1, 5):
            with self.subTest(count=count):
                settings = {"target": "enemy", "count": count, "decline": 1, "duration": 60}
                self.assert_same(start_spec().with_(battle=battle.normalize(settings)))

    def test_timed_allies(self):
        spec = start_spec().with_(allies=(
            "beat_performer_resonance", "infinite_thought_late_chant", "imagine_tina", "imagine_venomine_nest",
        ))
        self.assert_same(spec)

    def test_wait_seconds_step(self):
        spec = start_spec()
        script = spec.rotation_script
        steps = script.steps[:script.loop_from + 1] + (("wait_seconds", 1.3),) + script.steps[script.loop_from + 1:]
        self.assert_same(spec.with_(rotation=script.replace_steps(steps)))

    def test_press_skips_a_skill_that_will_not_fire(self):
        """「押す」は出る見込みが無ければ待たずに飛ばす（ラッシュのロックは待つ）。"""
        spec = start_spec()
        script = spec.rotation_script
        extra = (("press", "ignition"), ("press", "burning_rush"), ("basic_cancel", "ignition"))
        steps = script.steps[:script.loop_from + 1] + extra + script.steps[script.loop_from + 1:]
        self.assert_same(spec.with_(rotation=script.replace_steps(steps)))

    def test_imagines_with_multi_target_effects(self):
        """複数の敵で変わるイマジンの効果（主対象だけのダメージ・ダミー・幸運効果の会心率）と味方のイマジン。"""
        spec = start_spec()
        for pair in (("eclipse_bloom_shade", "stream_shadow"), ("moon_and_haze", "goblin_archer")):
            with self.subTest(imagines=pair):
                self.assert_same(spec.with_(
                    skills=pair + spec.skills[2:], battle=(("target", "dummies5"),),
                    allies=("imagine_valley_vanguard", "imagine_dream_host", "imagine_goblin_guard")))

    def test_goblin_guard_defense_down_does_not_stack(self):
        spec = start_spec()
        spec = spec.with_(skills=("goblin_king:3", "goblin_guard:2") + spec.skills[2:])
        self.assert_same(spec)
        self.assert_same(spec.with_(allies=("imagine_goblin_guard:refine=1:interval=15",)))

    def test_hp_wave(self):
        for start in (start_spec(), formless_spec()):
            for pattern in (None, "element_symphony"):
                spec = start if pattern is None else presets.with_factor_pattern(start, pattern)
                spec = spec.with_(modules=(("kiwami_hp_wave", 20), ("kiwami_damage_amp", 16), ("crit_focus", 12)))
                for allies in ((), ("real_combat",), ("real_combat:hp_wave=0.4",)):
                    with self.subTest(template=spec.template, pattern=pattern, allies=allies):
                        self.assert_same(spec.with_(allies=allies))

    def test_ally_imagine_shares_state_with_own_imagine(self):
        spec = _with_imagines(start_spec(), ["raging_gold", "foreign_bandit_chief"])
        self.assert_same(spec.with_(allies=("imagine_raging_gold", "imagine_foreign_bandit_chief")))


FORMLESS_PRESET = "s4_twin_striker_formless_320_3min"


def formless_spec():
    return presets.PRESETS[FORMLESS_PRESET].start


def formless_with_steps(extra):
    """双炎型の出発点の周回の先頭に手順を足したビルド。"""
    spec = formless_spec()
    script = spec.rotation_script
    steps = script.steps[:script.loop_from] + tuple(extra) + script.steps[script.loop_from:]
    return spec.with_(rotation=script.replace_steps(steps))


@unittest.skipIf(runner.library() is None, "Rust の DLL が無い")
class NativeFormlessTest(unittest.TestCase):
    """双炎型（双炎ランク・クリムゾンブロウ・鬼火・オートアシスト・ジョブ固有の条件と手順）。"""

    def assert_same(self, spec):
        native = runner.run_seeds_native(spec, SEEDS)
        self.assertIsNotNone(native, f"Rust が扱えない: {runner.last_unsupported}")
        self.assertEqual(list(native), list(run_seeds_python(spec, SEEDS)))

    def test_preset_start(self):
        self.assert_same(formless_spec())

    def test_five_targets_and_enemies(self):
        for target in ({"target": "dummies5"}, {"target": "enemy", "rank": "elite", "count": 3}, {"target": "enemy", "count": 20}):
            with self.subTest(target=target):
                self.assert_same(formless_spec().with_(battle=battle.normalize(target)))

    def test_skill_reach(self):
        settings = {"target": "enemy", "count": 10, "swing_targets": 5, "twin_rush_targets": 7, "wrath_axe_targets": 10}
        self.assert_same(formless_spec().with_(battle=battle.normalize(settings)))

    def test_start_rank(self):
        """戦闘の条件の開始状態の双炎ランク（Rust は戦闘の開始で付ける）。"""
        for ratio in (1 / 6, 0.5, 1.0):
            with self.subTest(ratio=ratio):
                self.assert_same(formless_spec().with_(battle=battle.normalize({"start_formless_rank": ratio})))

    def test_singularity_x2(self):
        spec = formless_spec()
        factors = tuple("twin_striker_s4_singularity_x2_g3" if "singularity" in f else f for f in spec.factors)
        self.assert_same(spec.with_(factors=factors))

    def test_job_steps_and_conditions(self):
        for extra in (
            (("wait_until", ("formless_rank_s",)), ("if", ("crimson_blow_ready",), ("crimson_blow",))),
            (("crimson_blow",), ("wait", "wrath_axe", 1.0), ("crimson_blow",)),
            (("wait_until", ("resource", "stamina", ">=", 1000)), ("press", "axe_spiral")),
            (("if", ("effect", "blaze"), ("press", "twin_rush")),
             ("if", ("effect_stacks", "formless_combo", ">=", 2), ("press", "energy_reflux")),
             ("if", ("effect_remaining", "formless_ending_flame", "<=", 3.0), ("press", "burning_gear")),
             ("wait_until", ("effect_stacks", "formless_starfire", ">=", 1))),
            # ヒットの無いアクススパイラル・派生中のスパイラルブロウのボタン（クリムゾンブロウ）
            (("axe_tap",), ("press", "spiral_blow"), ("axe_tap",), ("use", "spiral_blow"),
             ("if", ("ready", "spiral_blow"), ("axe_tap",))),
            # アクススパイラルの回転を中止できない手（イマジン・通常攻撃など）は終わるまで待つ
            (("press", "axe_spiral"), ("press", "heaven_sky"), ("press", "axe_spiral"), ("imagines",),
             ("press", "axe_spiral"), ("basic_cancel", "twin_rush"), ("press", "axe_spiral"), ("press", "energy_reflux")),
        ):
            with self.subTest(extra=extra):
                self.assert_same(formless_with_steps(extra))

    def test_auto_assist(self):
        """オートアシスト（入れる・切る・有効なスキルの組・手で書いた手と一緒に。イグニッションを装備したビルドも）。"""
        from scenarios.formless_auto_assist import AUTO_SKILLS
        from scenarios.rotation_script import RotationScript
        some = ("crimson_blow", "twin_rush", "@imagine2", "wrath_axe", "blazing_swing")
        ignition = tuple("ignition" if s == "burning_gear" else s for s in formless_spec().skills)
        for skills in (formless_spec().skills, ignition):
            for steps, loop_from in (
                ((("auto_assist", AUTO_SKILLS),), 1),
                ((("auto_assist", tuple(s for s in AUTO_SKILLS if s != "axe_spiral")),), 1),
                ((("auto_assist", some), ("press", "axe_spiral")), 1),
                ((("auto_assist", AUTO_SKILLS), ("wait_seconds", 5.0), ("auto_assist", ()), ("press", "wrath_axe"),
                  ("wrath_axe",), ("auto_assist", AUTO_SKILLS), ("wait_seconds", 7.0)), 0),
                ((("auto_assist", AUTO_SKILLS), ("if", ("formless_rank_s",), ("auto_assist", ("burning_gear", "wrath_axe"))),
                  ("axe_tap",), ("wait_until", ("formless_rank_s",))), 1),
            ):
                with self.subTest(skills=skills, steps=steps):
                    self.assert_same(formless_spec().with_(skills=skills, rotation=RotationScript(steps, loop_from)))

    def test_breakdown_probe_shadow_expected(self):
        from optimizer.evaluator import fired_steps, mean_result
        from optimizer.module_values import expected_total_python
        from optimizer.spec import build_scenario
        from optimizer.stat_weights import run_shadow_python
        from scenarios.rotation_script import probe_steps

        spec = formless_spec()
        self.assertIsNotNone(runner.run_detail_native(spec, SEEDS, detail=True), runner.last_unsupported)
        self.assertEqual(_mean_fields(mean_result(spec, SEEDS)),
                         _mean_fields(build_scenario(spec).mean(seeds=SEEDS)))
        self.assertIsNotNone(runner.run_detail_native(spec, SEEDS, probe=True), runner.last_unsupported)
        with probe_steps() as fired:
            run_seeds_python(spec, SEEDS)
        self.assertEqual(fired_steps(spec, SEEDS), set(fired))
        deltas = (("crit_raw", 1000.0), ("mastery_raw", 1000.0), ("strength", 100.0))
        self.assertEqual(runner.run_shadow_native(spec, SEEDS, deltas), run_shadow_python(spec, SEEDS, deltas))
        self.assertEqual(runner.expected_total_native(spec), expected_total_python(spec))


def _mean_fields(result):
    return (result.runs, result.total_damage, result.attack_count, list(result.skill_damage.items()),
            list(result.skill_count.items()), result.stdev, result.totals,
            list(result.skill_lucky.items()), list(result.skill_luck_damage.items()))


@unittest.skipIf(runner.library() is None, "Rust の DLL が無い")
class NativeDetailTest(unittest.TestCase):
    def assert_same_mean(self, spec):
        from optimizer.evaluator import mean_result
        from optimizer.spec import build_scenario

        self.assertIsNotNone(runner.run_detail_native(spec, SEEDS, detail=True), runner.last_unsupported)
        self.assertEqual(_mean_fields(mean_result(spec, SEEDS)),
                         _mean_fields(build_scenario(spec).mean(seeds=SEEDS)))

    def test_skill_breakdown_matches_scenario_mean(self):
        self.assert_same_mean(start_spec())

    def test_skill_breakdown_with_five_targets(self):
        self.assert_same_mean(start_spec().with_(battle=battle.normalize({"target": "dummies5"})))

    def test_fired_steps_match_probe_steps(self):
        from optimizer.evaluator import fired_steps
        from scenarios.rotation_script import probe_steps

        steps = (("use", "ignition"), ("use", "ignition"), ("press", "burning_rush"),
                 ("if", ("active", "ignition"), ("press", "burning_cross")))
        spec = start_spec().with_(rotation=start_spec().rotation_script.replace_steps(steps, 2))
        self.assertIsNotNone(runner.run_detail_native(spec, SEEDS, probe=True), runner.last_unsupported)
        with probe_steps() as fired:
            run_seeds_python(spec, SEEDS)
        native = fired_steps(spec, SEEDS)
        self.assertEqual(native, set(fired))
        self.assertNotIn(1, native, "リキャスト中の2回目のイグニッションが出たことになっている")

    def test_shadow_matches_python(self):
        from game_data.equipment.tables import weapon_mod_choices
        from optimizer.equipment_search import mod_field
        from optimizer.stat_weights import run_shadow_python

        mods = [mod_field(m.name) for m in weapon_mod_choices(3, "twin_striker_crimson")]
        deltas = (("crit_raw", 1000.0), ("mastery_raw", 1000.0), ("strength", 100.0), ("atk_fire_element", 50.0),
                  *((name, 1.0) for name in mods))
        for spec in (start_spec(), start_spec().with_(battle=battle.normalize({"target": "dummies5"}))):
            native = runner.run_shadow_native(spec, SEEDS, deltas)
            self.assertIsNotNone(native, runner.last_unsupported)
            self.assertEqual(native, run_shadow_python(spec, SEEDS, deltas))


@unittest.skipIf(runner.library() is None, "Rust の DLL が無い")
class NativeExpectedTest(unittest.TestCase):
    """期待値の1本道（出来事も確率を積む）。抽選を確率で置き換えたイマジン・アビリティを含む組で比べる。"""

    def assert_same_expected(self, spec, character=None):
        from optimizer.module_values import expected_total_python

        native = runner.expected_total_native(spec, character)
        self.assertIsNotNone(native, runner.last_unsupported)
        self.assertEqual(native, expected_total_python(spec, character))

    def test_preset_start(self):
        self.assert_same_expected(start_spec())
        self.assert_same_expected(start_spec().with_(battle=battle.normalize({"target": "dummies5"})))

    def test_singularity_x3_with_flame_flash(self):
        self.assert_same_expected(flame_flash_spec())

    def test_imagines_that_roll(self):
        for pair in (["goblin_king", "cabbage_cruel"], ["igoleus", "muku_warrior"],
                     ["storm_goblin_king", "king_gilmy"], ["olvera", "muku_scout"]):
            with self.subTest(pair=pair):
                self.assert_same_expected(_with_imagines(start_spec(), pair))

    def test_character_without_an_ability(self):
        from dataclasses import replace
        from optimizer.spec import build_character

        character = build_character(start_spec())
        self.assert_same_expected(start_spec(), replace(character, abilities=list(character.abilities)[1:]))


if __name__ == "__main__":
    unittest.main()
