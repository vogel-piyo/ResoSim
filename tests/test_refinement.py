"""精錬（部位ごとのレベル。`game_data/equipment/refinement.py`）。

部位の系統ごとの量（1レベルごと・節目の追加）、精錬攻撃力の行き先（物理/魔法）、
`CharacterBuilder`・`BuildSpec`・画面の JSON で持てること、レベル0（既定）なら従来と同じこと。
"""

import pickle
import unittest
from dataclasses import replace

import _bootstrap  # noqa: F401  (sys.path 設定)

from game_data.equipment.refinement import (
    MAX_REFINEMENT_LEVEL, REFINEMENT_ATTACK_FLOOR, normalize_refinement, refinement_contributions, refinement_values,
)
from optimizer.presets import PRESET, PRESETS
from optimizer.spec import BuildSpec, build_character, refinement_of
from scenarios.twin_striker_crimson import REFINEMENT
from test_invariants import MAGIC_JOB
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from webapp import builds


def _expected(level, per_first, per_second, milestone_first, milestone_second):
    total = 0
    for lv in range(1, level + 1):
        total += per_first if lv <= 20 else per_second
        if lv in (5, 10, 15, 20):
            total += milestone_first
        if lv in (25, 30):
            total += milestone_second
    return total


class RefinementValueTest(unittest.TestCase):
    def test_values_follow_the_rules_at_every_level(self):
        for level in range(MAX_REFINEMENT_LEVEL + 1):
            self.assertEqual(refinement_values("weapon", level).get("refinement_attack", 0),
                             _expected(level, 4, 6, 12, 18))
            for slot in ("earring", "necklace", "ring", "charm"):
                self.assertEqual(refinement_values(slot, level).get("refinement_attack", 0),
                                 _expected(level, 2, 3, 6, 9))
            for slot in ("head", "body", "arms", "legs", "bracelet_left", "bracelet_right"):
                values = refinement_values(slot, level)
                self.assertEqual(values.get("refinement_defense", 0), _expected(level, 10, 15, 30, 45))
                self.assertEqual(values.get("endurance_gear", 0), _expected(level, 20, 30, 60, 90))

    def test_level_30_totals(self):
        self.assertEqual(refinement_values("weapon", 30), {"refinement_attack": 224})
        self.assertEqual(refinement_values("ring", 30), {"refinement_attack": 112})
        self.assertEqual(refinement_values("head", 30), {"refinement_defense": 560, "endurance_gear": 1120})

    def test_magic_jobs_use_their_own_attack_values(self):
        for level in range(1, MAX_REFINEMENT_LEVEL + 1):
            self.assertEqual(refinement_values("weapon", level, "magic"),
                             {"refinement_attack": _expected(level, 5, 7, 15, 21)})
            self.assertEqual(refinement_values("ring", level, "magic"),
                             {"refinement_attack": _expected(level, 3, 4, 9, 12)})
            self.assertEqual(refinement_values("head", level, "magic"), refinement_values("head", level))
        self.assertEqual(refinement_values("weapon", 30, "magic"), {"refinement_attack": 272})
        self.assertEqual(refinement_values("ring", 30, "magic"), {"refinement_attack": 160})

    def test_levels_out_of_range_are_rejected(self):
        for level in (-1, 31, 1.5, "3"):
            with self.assertRaises(ValueError):
                refinement_values("weapon", level)

    def test_attack_goes_to_the_job_damage_type(self):
        levels = {"weapon": 30, "ring": 30}
        self.assertEqual(refinement_contributions(levels, TWIN_STRIKER_CRIMSON), {"atk_refinement": 336})
        self.assertEqual(refinement_contributions(levels, MAGIC_JOB), {"matk_refinement": 432})

    def test_normalize_orders_slots_and_drops_zero(self):
        self.assertEqual(
            normalize_refinement({"ring": 3, "weapon": "30", "head": 0}),
            (("weapon", 30), ("ring", 3)),
        )


class RefinementBuildTest(unittest.TestCase):
    def setUp(self):
        self.spec = PRESETS[PRESET].start

    def test_template_default_matches_the_old_base_value(self):
        # テンプレートの既定（武器・アクセサリー4部位が Lv30）は、以前の基礎値 672 と同じ精錬攻撃力
        self.assertIsNone(self.spec.refinement)
        self.assertEqual(refinement_of(self.spec), REFINEMENT)
        self.assertEqual(build_character(self.spec).stat.atk_refinement, 672)
        self.assertEqual(build_character(replace(self.spec, refinement=())).stat.atk_refinement, REFINEMENT_ATTACK_FLOOR)

    def test_spec_adds_to_the_character_stat(self):
        base = build_character(replace(self.spec, refinement=())).stat
        refined = build_character(replace(self.spec, refinement=(("weapon", 30), ("ring", 30), ("head", 10)))).stat
        self.assertEqual(refined.atk_refinement, 336)
        self.assertEqual(refined.refinement_defense - base.refinement_defense, 160)
        self.assertEqual(refined.endurance_gear - base.endurance_gear, 320)
        self.assertEqual(refined.endurance, base.endurance)

    def test_attack_has_a_floor(self):
        """精錬物攻・精錬魔攻の下限 290: 合計が満たなければ 290、超えていれば合計のまま。"""
        def stat(refinement, **overrides):
            return build_character(replace(
                self.spec, refinement=refinement, stat_overrides=tuple(overrides.items()))).stat

        self.assertEqual(REFINEMENT_ATTACK_FLOOR, 290)
        self.assertEqual(stat((("weapon", 30),)).atk_refinement, 290)                   # 224
        self.assertEqual(stat((("weapon", 30), ("ring", 30))).atk_refinement, 336)
        self.assertEqual(stat((("weapon", 30),), atk_refinement=100).atk_refinement, 324)   # 基礎値も合計に入る
        self.assertEqual(stat((), atk_refinement=289).atk_refinement, 290)
        self.assertEqual(stat((), matk_refinement=100).matk_refinement, 290)
        self.assertEqual(stat((), matk_refinement=300).matk_refinement, 300)

    def test_base_value_can_be_fitted_below_the_floor(self):
        """精錬の合計が下限に満たないビルドでも、表示値から基礎値を逆算できる。"""
        data = builds.spec_to_json(replace(self.spec, refinement=()))
        fitted = builds.fit_base_stat(data, "atk_refinement", 690)
        self.assertAlmostEqual(fitted["display"], 690, delta=1)

    def test_empty_slot_keeps_its_level_but_has_no_effect(self):
        # 装備の無い部位の精錬は効かない（S4双炎型の護符あり・なしの測定）
        without_charm = replace(self.spec, equipment=tuple(
            p for p in self.spec.equipment if str(getattr(p.slot, "value", p.slot)) != "charm"))
        self.assertEqual(len(without_charm.equipment), len(self.spec.equipment) - 1)
        self.assertEqual(build_character(without_charm).stat.atk_refinement, 672 - 112)

    def test_explicit_default_is_the_same_build(self):
        self.assertEqual(build_character(replace(self.spec, refinement=REFINEMENT)).stat,
                         build_character(self.spec).stat)

    def test_refinement_survives_the_json_round_trip(self):
        data = builds.spec_to_json(self.spec)
        self.assertEqual(data["refinement"], dict(REFINEMENT))
        self.assertEqual(builds.spec_from_json(data), self.spec)   # 既定と同じなら None のまま
        spec = replace(self.spec, refinement=(("weapon", 30), ("charm", 25)))
        self.assertEqual(builds.spec_from_json(builds.spec_to_json(spec)), spec)
        spec = replace(self.spec, refinement=())
        self.assertEqual(builds.spec_from_json(builds.spec_to_json(spec)), spec)

    def test_old_json_keeps_its_refinement_attack(self):
        # 精錬を持つ前の形: 基礎値の上書きが無ければ既定、あれば（精錬込みの値なので）精錬なし
        data = builds.spec_to_json(self.spec)
        del data["refinement"]
        self.assertIsNone(builds.spec_from_json(data).refinement)
        data["stat_overrides"] = [["atk_refinement", 671]]
        spec = builds.spec_from_json(data)
        self.assertEqual(spec.refinement, ())
        self.assertEqual(build_character(spec).stat.atk_refinement, 671)

    def test_old_pickle_keeps_its_refinement_attack(self):
        for overrides, expected in (((), None), ((("atk_refinement", 671.0),), ())):
            state = dict(replace(self.spec, stat_overrides=overrides).__dict__)
            del state["refinement"]
            restored = pickle.loads(pickle.dumps(_Pickled(state)))
            self.assertEqual(restored.refinement, expected)
            self.assertEqual(restored.stat_overrides, overrides)

    def test_diff_lists_refinement(self):
        before = builds.spec_to_json(self.spec)
        after = builds.spec_to_json(replace(self.spec, refinement=(("weapon", 20),)))
        sections = {s["title"]: s["items"] for s in builds.spec_diff(before, after)["sections"]}
        self.assertEqual(sections["精錬"][0], {"op": "changed", "text": "武器", "before": "Lv30", "after": "Lv20"})
        self.assertEqual(len(sections["精錬"]), 5)


class _Pickled:
    """`__dict__` に精錬の無い `BuildSpec` を pickle する（精錬を持つ前に保存したものの代わり）。"""

    def __init__(self, state):
        self.state = state

    def __reduce__(self):
        return (_new_spec, (), self.state)


def _new_spec():
    return BuildSpec.__new__(BuildSpec)


if __name__ == "__main__":
    unittest.main()
