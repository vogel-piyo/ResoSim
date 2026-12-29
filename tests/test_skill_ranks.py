"""スキルのランク（G）・レベル（Lv）（`game_data/skills/skill_grades.py`）。

既定（G6・Lv30）が書かないときとまったく同じこと、変わるのがダメージとバフの値だけなこと、派生スキルが派生元に従うこと、
ビルドへの持ち方（以前の `"twin_rush:0"` の形も）、Rust と同じ値になること。
"""

import pickle
import unittest

import _bootstrap  # noqa: F401

from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.jobs.twin_striker_formless import TWIN_STRIKER_FORMLESS
from game_data.skills import twin_striker_crimson as crimson, twin_striker_formless as formless
from game_data.skills.skill_grades import GradedSkill, derived_class
from game_data.skills.skill_rank_tables import DISPLAY, VALUES
from native_sim import runner
from optimizer import presets
from optimizer.evaluator import run_seeds_python
from optimizer.spec import BuildSpec, build_character
from webapp import builds

CRIMSON = "s4_twin_striker_crimson_320_3min"
FORMLESS = "s4_twin_striker_formless_320_3min"
DERIVED = (crimson.CrimsonImpact, crimson.FlameArea, formless.CrimsonBlow, formless.CrimsonBlowStage2)


def ranked_classes():
    found = {c for job in (TWIN_STRIKER_CRIMSON, TWIN_STRIKER_FORMLESS) for c in job.available_skills
             if issubclass(c, GradedSkill)}
    return sorted(found, key=lambda c: c.name) + list(DERIVED)


def start(preset):
    return presets.PRESETS[preset].start


class RankValueTest(unittest.TestCase):
    def test_tables_only_grow(self):
        for key, (ratios, fixed) in VALUES.items():
            with self.subTest(key):
                self.assertEqual((len(ratios), len(fixed)), (7, 30))
                self.assertEqual(list(ratios), sorted(set(ratios)))
                self.assertEqual(list(fixed), sorted(set(fixed)))

    def test_default_values_match_the_tables(self):
        # 既定のランクのクラスの値（実測と合わせてある）と、表の G6・Lv30 が同じこと
        for cls in ranked_classes():
            for name, value in cls.rank_props(6, 30).items():
                with self.subTest(skill=cls.name, prop=name):
                    self._assert_close(value, getattr(cls, name))

    def _assert_close(self, a, b):
        if hasattr(a, "ratio"):
            self.assertEqual((a.delay, a.at, a.max_targets), (b.delay, b.at, b.max_targets))
            a, b = (a.ratio, a.fixed), (b.ratio, b.fixed)
        if isinstance(a, tuple):
            self.assertEqual(len(a), len(b))
            for x, y in zip(a, b):
                self._assert_close(x, y)
        else:
            self.assertAlmostEqual(a, b, places=9)

    def test_rank_changes_only_the_numbers(self):
        for cls in ranked_classes():
            low = cls(0, 1)
            with self.subTest(cls.name):
                self.assertIsInstance(low, cls)
                self.assertIs(cls.at_rank(6, 30), cls)
                self.assertIs(type(low).at_rank(6, 30), cls)
                self.assertIs(type(cls(0, 1)), type(low))
                for prop in ("name", "recast", "charge_time", "max_charges", "cast_time", "channel_interval"):
                    self.assertEqual(getattr(low, prop), getattr(cls, prop))

    def test_every_equippable_ranked_skill_has_a_display(self):
        names = {c.name for c in ranked_classes() if c not in DERIVED}
        self.assertEqual(names, set(DISPLAY))


class RankBuildTest(unittest.TestCase):
    def test_default_ranks_are_not_written(self):
        spec = start(CRIMSON)
        self.assertEqual(spec.skill_ranks, ())
        self.assertEqual(spec.with_(skill_ranks=(("burning_rush", 6, 30),)), spec)

    def test_old_grade_suffix_moves_to_the_ranks(self):
        spec = start(FORMLESS)
        skills = tuple("twin_rush:0" if s == "twin_rush" else s for s in spec.skills)
        old = spec.with_(skills=skills)
        self.assertEqual(old.skills, spec.skills)
        self.assertEqual(old.skill_ranks, (("twin_rush", 0, 30),))
        # イマジンの凸はそのまま
        self.assertIn("muku_boss:3", spec.with_(skills=("muku_boss:3",)).skills)

    def test_old_pickle_without_ranks(self):
        spec = start(FORMLESS)
        state = spec.__getstate__()
        del state["skill_ranks"]
        state["skills"] = tuple("twin_rush:0" if s == "twin_rush" else s for s in spec.skills)
        old = BuildSpec.__new__(BuildSpec)
        old.__setstate__(state)
        self.assertEqual(old.skill_ranks, (("twin_rush", 0, 30),))
        self.assertEqual(pickle.loads(pickle.dumps(old)), old)

    def test_ranks_reach_fixed_and_derived_skills(self):
        spec = start(CRIMSON).with_(skill_ranks=(("blaze_axe", 0, 1), ("lava_impact", 3, 10), ("burning_rush", 2, 5)))
        character = build_character(spec)
        self.assertEqual((character.skill("blaze_axe").grade, character.skill("blaze_axe").level), (0, 1))
        # 装備していないラーヴァは無いので、派生スキルは既定のまま
        self.assertIs(derived_class(character, crimson.CrimsonImpact), crimson.CrimsonImpact)
        mastery = [n for n in spec.skills if n not in spec.imagines]
        lava = spec.with_(skills=(*spec.imagines, "lava_impact", *mastery[1:]))
        impact = derived_class(build_character(lava), crimson.CrimsonImpact)
        self.assertEqual((impact.grade, impact.level), (3, 10))
        self.assertAlmostEqual(impact.attacks[0].ratio, 2 * 5.76)
        self.assertEqual(impact.attacks[0].fixed, 2 * 628)

    def test_unknown_or_out_of_range_ranks_are_errors(self):
        for ranks in ((("burning_rush", 7, 30),), (("burning_rush", 6, 31),)):
            with self.assertRaises(ValueError):
                start(CRIMSON).with_(skill_ranks=ranks)
        with self.assertRaises(ValueError):
            build_character(start(CRIMSON).with_(skill_ranks=(("spiral_blow", 0, 30),)))

    def test_lower_ranks_do_less_damage(self):
        spec = start(CRIMSON)
        ranks = tuple((c.name, 0, 1) for c in TWIN_STRIKER_CRIMSON.available_skills if issubclass(c, GradedSkill))
        low = run_seeds_python(spec.with_(skill_ranks=ranks), (0,))[0]
        self.assertLess(low, 0.9 * run_seeds_python(spec, (0,))[0])


class RankScreenTest(unittest.TestCase):
    def test_json_round_trip_and_diff(self):
        spec = start(CRIMSON).with_(skill_ranks=(("burning_rush", 3, 20),))
        data = builds.spec_to_json(spec)
        self.assertEqual(data["skill_ranks"], {"burning_rush": [3, 20]})
        self.assertEqual(builds.spec_from_json(data), spec)
        diff = builds.spec_diff(builds.spec_to_json(start(CRIMSON)), data)
        titles = {s["title"]: s["items"] for s in diff["sections"]}
        self.assertEqual([(i["before"], i["after"]) for i in titles["スキルのランク・レベル"]], [("G6・Lv30", "G3・Lv20")])

    def test_old_json_has_no_ranks(self):
        data = builds.spec_to_json(start(CRIMSON))
        del data["skill_ranks"]
        self.assertEqual(builds.spec_from_json(data).skill_ranks, ())

    def test_catalog_lists_the_values(self):
        cat = builds.catalog("s4_twin_striker_crimson_180")["skill_ranks"]
        rows = {s["name"]: s for s in cat["skills"]}
        self.assertTrue(rows["blaze_axe"]["auto"])
        self.assertEqual(rows["burning_rush"]["values"][0]["rates"][-1], "210%")
        self.assertEqual(rows["burning_rush"]["values"][0]["fixed"][-1], 600)

    def test_stats_follow_the_game_screen(self):
        groups = builds.evaluate(builds.spec_to_json(start(CRIMSON)))["stats"]
        self.assertEqual([[row["label"] for row in g] for g in groups], [
            ["最大HP", "物攻", "筋力", "耐久力"],
            ["祈り強度", "会心", "ファスト", "幸運", "器用さ", "万能"],
            ["知力", "敏捷", "精錬物攻", "物理増強", "攻撃速度", "詠唱速度", "会心ダメージ", "幸運の一撃のダメージ倍率"],
            ["全属性攻撃力", "火属性攻撃力", "全属性強度", "全属性ボーナス", "火属性強度", "火属性ボーナス"],
        ])

    def test_equipment_stage_values(self):
        data = builds.spec_to_json(start(CRIMSON))
        weapon = next(p for p in data["equipment"] if p["slot"] == "weapon")
        weapon.update(kind="raid", level=350, sub_stats=[], rare_stat=None, series=None)
        head = next(p for p in data["equipment"] if p["slot"] == "head")
        head["sub_stats"][2] = None
        values = builds.evaluate(data)["sub_stat_values"]
        self.assertEqual([v["stage"] for v in values["weapon"]], [0, 1])   # 型で決まるステータスも出る
        self.assertEqual([v["stage"] for v in values["head"]], [0, 1])     # 改鋳していなければ値は無い
        self.assertEqual(values["head"][0]["value"], 6000)


@unittest.skipUnless(runner.library() is not None, "Rust の DLL が無い")
class NativeRankTest(unittest.TestCase):
    def test_same_as_python(self):
        for preset, ranks in (
            (CRIMSON, (("burning_rush", 1, 7), ("burning_cross", 4, 12), ("ignition", 0, 3), ("burning_gear", 2, 9),
                       ("blaze_axe", 3, 1), ("lava_impact", 0, 5), ("vortex_impact", 5, 20), ("blazing_swing", 2, 2))),
            (FORMLESS, (("spiral_blow", 1, 3), ("twin_rush", 0, 30), ("wrath_axe", 2, 11), ("axe_spiral", 3, 30),
                        ("burning_gear", 0, 1), ("blazing_swing", 0, 1), ("vortex_impact", 0, 1))),
        ):
            spec = start(preset).with_(skill_ranks=ranks)
            with self.subTest(preset):
                self.assertEqual(runner.run_seeds_native(spec, (0, 1)), run_seeds_python(spec, (0, 1)))

    def test_same_as_python_with_lava(self):
        spec = start(CRIMSON)
        mastery = [n for n in spec.skills if n not in spec.imagines and n != "burning_gear"]
        spec = spec.with_(skills=(*spec.imagines, *mastery, "lava_impact"),
                          rotation=None, skill_ranks=(("lava_impact", 1, 8), ("ignition", 3, 4)))
        self.assertEqual(runner.run_seeds_native(spec, (0, 1)), run_seeds_python(spec, (0, 1)))


if __name__ == "__main__":
    unittest.main()
