"""祈願心相晶のレベル（`src/ResoSim/game_data/factor_patterns/s4/oath.py`）の不変条件。

レベルが足す耐久力・祈り強度、段の解放（Lv5 から、分岐B→精錬だけ10刻み、Lv60 ですべて）、解放された分岐は
選ばずに先へ進めること、分岐E を選ばなければ最終ノードが効かないこと、レベルを指定しなければ従来と同じこと。
固有効果・精錬を外せること（精錬は親ノードで、外すとそれより後の段へ進めない）。
"""

import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.dream_arrow_rain import DREAM_ARROW_RAIN, Specialist
from game_data.factor_patterns.merit_marks import MERIT_MARKS
from game_data.factor_patterns.oath import RefinementNode, UNLOCK_LEVELS, oath_level_stats
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE, FACTOR_PATTERN_REGISTRY
from game_data.factors.factor_build import FactorBuild
from game_data.factors.factor_type import FactorType
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from scenarios.base_stat import BASE_STAT


PSYCHOSCOPES = tuple(p for p in FACTOR_PATTERN_REGISTRY if p is not NO_PSYCHOSCOPE)


def builder(pattern, level=None, job=TWIN_STRIKER_CRIMSON):
    b = CharacterBuilder(job=job, pattern=pattern, ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE)
    b.stat(BASE_STAT)
    if level is not None:
        b.oath_level(level)
    return b


def capacities(pattern, selections, level):
    caps = {}
    for node in pattern.active_nodes(selections, level):
        for c in node.capacities:
            caps[c.factor_type] = caps.get(c.factor_type, 0) + c.amount
    return caps


class LevelStatsTest(unittest.TestCase):

    def test_values(self):
        self.assertEqual(oath_level_stats(1), (100, 20))
        self.assertEqual(oath_level_stats(30), (3000, 600))
        self.assertEqual(oath_level_stats(31), (3100, 610))
        self.assertEqual(oath_level_stats(41), (4100, 710))
        self.assertEqual(oath_level_stats(100), (10000, 1300))

    def test_out_of_range(self):
        for level in (0, 101):
            with self.assertRaises(ValueError):
                oath_level_stats(level)

    def test_level_adds_to_the_character_stat(self):
        pattern = MERIT_MARKS
        base = builder(pattern).apply_factor_build(
            FactorBuild(pattern, (0,) * len(pattern.branches))).build()
        leveled = builder(pattern, 41).apply_factor_build(
            FactorBuild(pattern, next(iter(pattern.selection_space(41))))).build()
        self.assertEqual(leveled.stat.endurance - base.stat.endurance, 4100)
        self.assertEqual(leveled.stat.season_strength - base.stat.season_strength, 710)

    def test_old_saved_builds_keep_their_max_hp(self):
        """Lv31 からの耐久力を足す前に保存したビルド（印が無い）は、基礎の耐久力の上書きからその分を引いて読む。"""
        import pickle
        from optimizer.presets import PRESET, PRESETS, with_oath_level
        from optimizer.spec import OATH_ENDURANCE_KEY
        from webapp.builds import spec_from_json, spec_to_json

        def endurance(spec):
            return dict(spec.stat_overrides).get("endurance")

        start = PRESETS[PRESET].start
        for level, expected in ((64, 36600.0), (30, 40000.0), (None, 40000.0)):
            with self.subTest(level=level):
                spec = with_oath_level(start, level).with_(stat_overrides=(("endurance", 40000.0),))
                data = spec_to_json(spec)
                self.assertEqual(endurance(spec_from_json(data)), 40000.0)      # 今の形はそのまま
                self.assertEqual(pickle.loads(pickle.dumps(spec)), spec)
                del data[OATH_ENDURANCE_KEY]
                self.assertEqual(endurance(spec_from_json(data)), expected)
                old = object.__new__(type(spec))
                old.__setstate__(dict(spec.__dict__))                           # 印の無い pickle
                self.assertEqual(endurance(old), expected)
        # 上書きしていなければ何も変えない
        data = spec_to_json(with_oath_level(start, 64))
        del data[OATH_ENDURANCE_KEY]
        self.assertIsNone(endurance(spec_from_json(data)))

    def test_level_must_come_before_the_factor_build(self):
        b = builder(NO_PSYCHOSCOPE).apply_factor_build(FactorBuild(NO_PSYCHOSCOPE, ()))
        with self.assertRaises(ValueError):
            b.oath_level(10)


class UnlockTest(unittest.TestCase):

    def test_unlock_levels(self):
        self.assertEqual(
            [UNLOCK_LEVELS[s] for s in ("sixth_sense_1", "a", "stasis", "b", "refinement", "c",
                                        "job_stasis", "d", "sixth_sense_2", "e", "capstone")],
            [5, 10, 15, 20, 30, 35, 40, 45, 50, 55, 60],
        )

    def test_no_level_is_the_same_as_before(self):
        for pattern in PSYCHOSCOPES:
            with self.subTest(pattern=pattern.id):
                self.assertEqual(list(pattern.selection_space()), list(pattern.selection_space(None)))
                for selections in pattern.selection_space():
                    self.assertEqual(
                        len(pattern.active_nodes(selections)),
                        len(pattern.branches) + len(pattern.nodes),
                    )

    def test_level_60_unlocks_everything(self):
        for pattern in PSYCHOSCOPES:
            with self.subTest(pattern=pattern.id):
                self.assertEqual(list(pattern.selection_space(60)), list(pattern.selection_space()))
                for selections in pattern.selection_space(60):
                    self.assertEqual(
                        pattern.active_nodes(selections, 60), pattern.active_nodes(selections),
                    )

    def test_capacities_grow_with_the_level(self):
        pattern = MERIT_MARKS
        expected = {
            1: {},
            5: {FactorType.JOB: 1},
            15: {FactorType.JOB: 1, FactorType.STASIS: 1},
            35: {FactorType.JOB: 1, FactorType.STASIS: 1, FactorType.SINGULARITY: 1},
            50: {FactorType.JOB: 2, FactorType.STASIS: 1, FactorType.SINGULARITY: 1,
                 FactorType.JOB_STASIS: 1},
        }
        for level, caps in expected.items():
            selections = next(iter(pattern.selection_space(level)))
            with self.subTest(level=level):
                self.assertEqual(capacities(pattern, selections, level), caps)

    def test_locked_branches_must_be_unselected(self):
        pattern = DREAM_ARROW_RAIN
        space = list(pattern.selection_space(10))
        # 分岐A だけ解放
        self.assertEqual(len(space), 2)
        self.assertTrue(all(s[1:] == (None,) * (len(pattern.branches) - 1) for s in space))
        with self.assertRaises(ValueError):
            pattern.check_selections((0,) * len(pattern.branches), 10)
        with self.assertRaises(ValueError):
            builder(pattern, 10).apply_factor_build(FactorBuild(pattern, (0,) * len(pattern.branches)))

    def test_refinement_needs_level_30(self):
        pattern = MERIT_MARKS
        for level, active in ((29, False), (30, True)):
            selections = next(iter(pattern.selection_space(level)))
            nodes = pattern.active_nodes(selections, level)
            with self.subTest(level=level):
                self.assertEqual(
                    any(isinstance(m, RefinementNode) for n in nodes for m in n.modifiers), active,
                )

    def test_unlocked_branches_can_be_skipped(self):
        pattern = DREAM_ARROW_RAIN
        selections = (None,) * len(pattern.branches)
        nodes = pattern.active_nodes(selections, 45)
        self.assertEqual(len(nodes), 5)   # 固有効果・第六感・恒常性・精錬・クラス防御（Lv45 までの固定）
        character = builder(pattern, 45).apply_factor_build(FactorBuild(pattern, selections)).build()
        self.assertGreater(character.stat.endurance, 0)

    def test_capstone_needs_branch_e(self):
        pattern = DREAM_ARROW_RAIN
        e = [b.id for b in pattern.branches].index("dream_arrow_rain_branch_e")
        chosen = tuple(0 for _ in pattern.branches)
        skipped = tuple(None if i == e else 0 for i in range(len(pattern.branches)))

        def has_capstone(selections, level=None):
            return any(isinstance(m, Specialist)
                       for n in pattern.active_nodes(selections, level) for m in n.modifiers)

        self.assertTrue(has_capstone(chosen, 60))
        self.assertFalse(has_capstone(skipped, 60))
        self.assertFalse(has_capstone(tuple(None if i == e else 0 for i in range(len(pattern.branches))), 55))
        chosen_e_at_55 = tuple(0 if pattern.unlocked(b, 55) else None for b in pattern.branches)
        self.assertFalse(has_capstone(chosen_e_at_55, 55))
        # 分岐E を省いた投影は、Lv60 で最終ノードが効く
        self.assertTrue(any(
            n.requires is not None for n in MERIT_MARKS.nodes))
        merit = next(iter(MERIT_MARKS.selection_space(60)))
        self.assertIn(MERIT_MARKS.nodes[-1], MERIT_MARKS.active_nodes(merit, 60))


class SpecTest(unittest.TestCase):

    def test_with_oath_level_trims_factors_and_runs(self):
        from optimizer.presets import PRESETS, with_oath_level
        from optimizer.spec import build_character, build_scenario, factor_capacities

        start = PRESETS["s4_twin_striker_crimson_320_3min"].start
        for level in (1, 12, 37, 60):
            spec = with_oath_level(start, level)
            with self.subTest(level=level):
                caps = factor_capacities(spec)
                self.assertLessEqual(len(spec.factors), sum(caps.values()))
                character = build_character(spec)
                base = build_character(start)
                self.assertEqual(
                    character.stat.season_strength - base.stat.season_strength,
                    oath_level_stats(level)[1],
                )
        result = build_scenario(with_oath_level(start, 12)).mean(seeds=(0,))
        self.assertGreater(result.total_damage, 0)
        self.assertEqual(with_oath_level(with_oath_level(start, 12), None).oath_level, None)

    def test_gui_json_round_trip(self):
        from optimizer.presets import PRESETS
        from webapp.builds import change_oath_level, evaluate, spec_from_json, spec_to_json

        data = spec_to_json(PRESETS["s4_twin_striker_crimson_320_3min"].start)
        leveled = change_oath_level(data, 37)
        self.assertEqual(leveled["oath_level"], 37)
        self.assertIn(None, leveled["factor_selections"])
        # モジュールの個体（`module_items`）は画面の編集が付け直すだけで `BuildSpec` には無く、
        # テンプレートと同じ一式なら書き出しに出ないので、比べるのはそれ以外
        without_items = {k: v for k, v in leveled.items() if k != "module_items"}
        self.assertEqual(spec_to_json(spec_from_json(leveled)), without_items)
        self.assertTrue(evaluate(leveled)["ok"])


class RemovedNodesTest(unittest.TestCase):
    """固有効果（"core"）・精錬（"refinement"）を外す（`FactorPattern.active_nodes` の `removed`）。"""

    def test_every_psychoscope_can_remove_core_and_refinement(self):
        for pattern in PSYCHOSCOPES:
            with self.subTest(pattern=pattern.id):
                self.assertEqual(pattern.removable, ("core", "refinement"))

    def test_nothing_removed_is_the_same_as_before(self):
        for pattern in PSYCHOSCOPES:
            for level in (None, 41):
                for selections in pattern.selection_space(level):
                    self.assertEqual(pattern.active_nodes(selections, level, ()), pattern.active_nodes(selections, level))
                self.assertEqual(list(pattern.selection_space(level, ())), list(pattern.selection_space(level)))

    def test_removing_core_keeps_the_other_steps(self):
        pattern = DREAM_ARROW_RAIN
        selections = next(iter(pattern.selection_space()))
        full = pattern.active_nodes(selections)
        removed = pattern.active_nodes(selections, None, ("core",))
        self.assertEqual(removed, [n for n in full if n is not pattern.nodes[0]])
        core_types = {type(m) for m in pattern.nodes[0].modifiers}
        self.assertTrue(core_types)
        self.assertFalse(any(type(m) in core_types for n in removed for m in n.modifiers))

    def test_removing_refinement_closes_the_later_steps(self):
        pattern = DREAM_ARROW_RAIN
        removed = ("refinement",)
        # 精錬より後の分岐は選べず、選択の全組は精錬より前の分岐だけ
        for selections in pattern.selection_space(None, removed):
            for branch, choice in zip(pattern.branches, selections):
                self.assertEqual(choice is None, branch.unlock_level > UNLOCK_LEVELS["refinement"])
            nodes = pattern.active_nodes(selections, None, removed)
            self.assertFalse(any(isinstance(m, RefinementNode) for n in nodes for m in n.modifiers))
            self.assertTrue(all(n.unlock_level < UNLOCK_LEVELS["refinement"] for n in nodes))
            # 精錬より前の第六感1・恒常性の枠だけ
            self.assertEqual(capacities_removed(pattern, selections, removed), {FactorType.JOB: 1, FactorType.STASIS: 1})
        later = next(iter(pattern.selection_space()))
        with self.assertRaisesRegex(ValueError, "外したノードより先"):
            pattern.active_nodes(later, None, removed)
        with self.assertRaises(ValueError):
            pattern.active_nodes(later, None, ("unknown",))

    def test_builder_and_spec_remove_the_modifiers(self):
        from optimizer.presets import PRESETS, with_removed_nodes
        from optimizer.spec import build_character, factor_capacities

        start = PRESETS["s4_twin_striker_crimson_320_3min"].start
        before = build_character(start)
        self.assertTrue(any(isinstance(m, RefinementNode) for m in before.factor_modifiers))
        spec = with_removed_nodes(start, ("refinement", "core"))
        self.assertEqual(spec.removed_nodes, ("core", "refinement"))
        character = build_character(spec)
        # 残るのは精錬より前の分岐（A・B）の選択肢だけ
        pattern = DREAM_ARROW_RAIN
        core_types = {type(m) for m in pattern.nodes[0].modifiers}
        early = {type(m) for b in pattern.branches if b.unlock_level < UNLOCK_LEVELS["refinement"]
                 for o in b.options for m in o.modifiers}
        kinds = {type(m) for m in character.factor_modifiers}
        self.assertTrue(kinds <= early)
        self.assertFalse(kinds & core_types)
        self.assertNotIn(RefinementNode, kinds)
        caps = factor_capacities(spec)
        types = {f.name: f.factor_type for f in TWIN_STRIKER_CRIMSON.season.factors}
        for factor_type in set(types[f] for f in spec.factors):
            self.assertLessEqual(sum(types[f] is factor_type for f in spec.factors), caps.get(factor_type, 0))
        # 外すのをやめると分岐は1つめを選び直す（因子は戻らない）
        back = with_removed_nodes(spec, ())
        self.assertEqual(back.removed_nodes, ())
        self.assertNotIn(None, back.factor_selections)
        with self.assertRaises(ValueError):
            builder(DREAM_ARROW_RAIN).apply_factor_build(
                FactorBuild(DREAM_ARROW_RAIN, next(iter(DREAM_ARROW_RAIN.selection_space())))).remove_factor_nodes("core")

    def test_gui_json_round_trip(self):
        from optimizer.presets import PRESETS
        from webapp.builds import change_removed_nodes, evaluate, spec_diff, spec_from_json, spec_to_json

        data = spec_to_json(PRESETS["s4_twin_striker_crimson_320_3min"].start)
        self.assertEqual(data["removed_nodes"], [])
        removed = change_removed_nodes(data, ["core", "refinement"])
        self.assertEqual(removed["removed_nodes"], ["core", "refinement"])
        without_items = {k: v for k, v in removed.items() if k != "module_items"}
        self.assertEqual(spec_to_json(spec_from_json(removed)), without_items)
        self.assertTrue(evaluate(removed)["ok"])
        texts = [item["text"] for section in spec_diff(data, removed)["sections"] for item in section["items"]]
        self.assertIn("外したノード", texts)
        # 以前の JSON（キーが無い）は外さない
        old = {k: v for k, v in data.items() if k != "removed_nodes"}
        self.assertEqual(spec_from_json(old).removed_nodes, ())


def capacities_removed(pattern, selections, removed):
    caps = {}
    for node in pattern.active_nodes(selections, None, removed):
        for c in node.capacities:
            caps[c.factor_type] = caps.get(c.factor_type, 0) + c.amount
    return caps


if __name__ == "__main__":
    unittest.main()
