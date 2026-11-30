"""シーズン（`src/ResoSim/game_data/seasons/`）の不変条件。

シーズンごとの一覧の名前が一意なこと、シーズンで分けたもの（変換率・因子の一覧）がジョブのシーズンから引かれること、
過去のシーズンの装備・ジェムが使えて先のシーズンのものは弾かれること、心相儀の分岐が3択以上でも組めること。
S3 のジョブ・コンテンツは持たない。先のシーズンの確かめには、id だけ変えたシーズン（`S3_JOB`）を使う。
"""

import dataclasses
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.damage_calculator import DamageCalculator
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.factor_branch import FactorBranch
from game_data.factor_patterns.factor_node import FactorNode
from game_data.factor_patterns.factor_pattern import FactorPattern
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.factors.factor_build import FactorBuild
from game_data.factors.factor_capacity import FactorCapacity
from game_data.factors.factor_type import FactorType
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.seasons.s4 import SEASON_4
from game_data.stat_conversion import StatConversion
from scenarios import twin_striker_crimson_oath


ALL_SEASONS = (SEASON_4,)

# 先のシーズン（S4 の刻印）を使えないことを確かめるための、シーズンの id だけを s3 にしたジョブ
S3_JOB = dataclasses.replace(TWIN_STRIKER_CRIMSON, season=dataclasses.replace(SEASON_4, id="s3"))


class SeasonContentTest(unittest.TestCase):

    def test_names_are_unique_within_each_season(self):
        for season in ALL_SEASONS:
            for kind, items, key in (
                ("factor", season.factors, lambda f: f.name),
                ("factor_pattern", season.factor_patterns, lambda p: p.id),
                ("imagine", season.imagines, lambda i: i.name),
                ("module", season.modules, lambda m: m.name),
            ):
                with self.subTest(season=season.id, kind=kind):
                    names = [key(item) for item in items]
                    self.assertNotIn(None, names)
                    self.assertEqual(len(names), len(set(names)))

    def test_job_takes_the_imagines_of_its_season(self):
        self.assertIs(TWIN_STRIKER_CRIMSON.season, SEASON_4)
        imagine_slot = next(s for s in TWIN_STRIKER_CRIMSON.skill_slots if s.id == "imagine")
        self.assertEqual(imagine_slot.candidates, SEASON_4.imagines)


class SeasonRulesTest(unittest.TestCase):

    def test_character_takes_the_conversion_from_its_season(self):
        s4 = twin_striker_crimson_oath.SCENARIO.build()
        self.assertIs(s4.stat_conversion, SEASON_4.stat_conversion)
        # S4 は既定（S3 の分母）より変換率が下がる（同じ生ステータスで率が低い）
        self.assertLess(SEASON_4.stat_conversion.crit_rate(10_000),
                        StatConversion().crit_rate(10_000))

    def test_past_season_raid_set_effects_work_in_s4(self):
        """過去シーズンのレイド装備（幻夢2・虚蝕4）のセット効果は S4 でも付く（台湾版で確認）。"""
        from game_data.equipment.equipment_series import GenmuTwoPiece, KyoshokuFourPiece
        s4 = twin_striker_crimson_oath.SCENARIO.build()
        types = {type(m) for m in s4.equipment_modifiers}
        self.assertIn(GenmuTwoPiece, types)
        self.assertIn(KyoshokuFourPiece, types)

    def test_factors_are_looked_up_in_the_season(self):
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        )
        with self.assertRaises(ValueError):
            builder.equip_factor("polarity_x1_g10")

    def test_damage_uses_the_season_defense(self):
        calculator = DamageCalculator()
        class Stat:      # FinalStat の防御の項だけ
            defense_ignore = 0.0
            defense_ignore_crit = 0.0
            defense_down = 0.0

        for job in (TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON):
            with self.subTest(job=job.name):
                base = job.season.defense_physical
                self.assertAlmostEqual(
                    calculator._defense_multiplier(Stat(), job, False),
                    1 - base / (base + 6500),
                )


class MultiChoiceBranchTest(unittest.TestCase):
    """S4 の心相儀は分岐が2〜4択。3つめ以降は FactorBranch.extra に持つ。"""

    def _pattern(self):
        def node(i):
            return FactorNode(
                id=f"n{i}", display_name=f"n{i}",
                capacities=(FactorCapacity(FactorType.STASIS, i + 1),),
            )
        branch = FactorBranch(
            id="b", display_name="b", left=node(0), right=node(1), extra=(node(2), node(3)),
        )
        return FactorPattern(id="test", display_name="test", branches=(branch, branch))

    def test_selection_space_covers_every_option(self):
        pattern = self._pattern()
        self.assertEqual(len(list(pattern.selection_space())), 16)

    def test_selection_space_of_two_way_branches_is_unchanged(self):
        """2択だけのパターンは、以前の product((0, 1), repeat=n) と同じ順に並ぶ。"""
        from itertools import product

        def node(i):
            return FactorNode(id=f"n{i}", display_name=f"n{i}")
        branch = FactorBranch(id="b", display_name="b", left=node(0), right=node(1))
        pattern = FactorPattern(id="two", display_name="two", branches=(branch,) * 3)
        self.assertEqual(list(pattern.selection_space()), list(product((0, 1), repeat=3)))

    def test_builder_applies_the_chosen_option(self):
        pattern = self._pattern()
        for choice in range(4):
            with self.subTest(choice=choice):
                builder = CharacterBuilder(
                    job=TWIN_STRIKER_CRIMSON, pattern=pattern,
                    ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
                )
                builder.apply_factor_build(FactorBuild(pattern=pattern, selections=(choice, 0)))
                self.assertEqual(builder._factor_capacities[FactorType.STASIS], choice + 1 + 1)

    def test_out_of_range_choice_is_rejected(self):
        pattern = self._pattern()
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=pattern,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        )
        with self.assertRaises(ValueError):
            builder.apply_factor_build(FactorBuild(pattern=pattern, selections=(4, 0)))


if __name__ == "__main__":
    unittest.main()


class S4ConversionTest(unittest.TestCase):
    """台湾版のステータス画面（2組・10項目）と S4 の変換式が、表示の切り捨て（0.01%未満）まで一致すること。

    基礎値は S3 と同じ（会心5%・幸運5%・器用6%）。書き取った値のうち、1組目の会心・器用だけが基礎値込みで、
    1組目の幸運と2組目は基礎値を含めずに書き取ったもの（`with_base`）。
    """

    FIRST = (("crit", 33699, 19.41, True), ("fast", 15350, 7.12, True),
             ("luck", 15305, 7.10, False), ("mastery", 17490, 14.04, True),
             ("versatility", 10671, 8.69, True))
    SECOND = (("crit", 13628, 6.37), ("fast", 5269, 2.56), ("luck", 11363, 5.37),
              ("mastery", 9083, 4.34), ("versatility", 15878, 12.41))

    @staticmethod
    def _shown(rate):
        import math
        return math.floor(rate * 10000 + 1e-9) / 100

    def test_base_rates_are_the_same_as_s3(self):
        for name in ("crit_base", "luck_base", "mastery_base"):
            self.assertEqual(getattr(SEASON_4.stat_conversion, name),
                             getattr(StatConversion(), name))

    def test_first_set(self):
        conversion = SEASON_4.stat_conversion
        for stat, raw, shown, with_base in self.FIRST:
            base = 0.0 if with_base else getattr(conversion, f"{stat}_base", 0.0)
            with self.subTest(stat=stat):
                self.assertEqual(
                    self._shown(getattr(conversion, f"{stat}_rate")(raw) - base), shown,
                )

    def test_second_set_without_base_rates(self):
        conversion = SEASON_4.stat_conversion
        for stat, raw, shown in self.SECOND:
            base = getattr(conversion, f"{stat}_base", 0.0)
            with self.subTest(stat=stat):
                self.assertEqual(
                    self._shown(getattr(conversion, f"{stat}_rate")(raw) - base), shown,
                )


class S4EquipmentTest(unittest.TestCase):

    def _piece(self, level, kind="kyoku", slot="arms", subs=("crit", "fast", "mastery")):
        from game_data.equipment.equipment import make_equipment
        from game_data.equipment.equipment_set import equipment_set
        return equipment_set(make_equipment(slot, level, subs, kind=kind))

    def test_level_320_armor_matches_the_measurement(self):
        totals = self._piece(320).contributions(TWIN_STRIKER_CRIMSON)
        self.assertEqual(totals["strength"], 552)
        self.assertEqual(totals["endurance_gear"], 2486)
        self.assertEqual(totals["defense"], 1561)
        self.assertEqual(totals["season_strength"], 120)
        self.assertEqual((totals["crit_raw"], totals["fast_raw"], totals["mastery_raw"]),
                         (6000, 3000, 1800))

    def test_season_strength_counts_only_gear_of_the_same_season(self):
        s3_gear = self._piece(260)
        s4_gear = self._piece(320)
        self.assertGreater(s3_gear.contributions(S3_JOB).get("season_strength", 0), 0)
        self.assertEqual(s3_gear.contributions(TWIN_STRIKER_CRIMSON).get("season_strength", 0), 0)
        self.assertEqual(s4_gear.contributions(S3_JOB).get("season_strength", 0), 0)
        self.assertGreater(s4_gear.contributions(TWIN_STRIKER_CRIMSON).get("season_strength", 0), 0)

    def test_eien_weapon_values(self):
        # 暁光380（大陸版の実測）。ステータス1・2はジョブの型で固定（仮）。レアステータスは武器改造の4つ（test_weapon_mods）
        totals = self._piece(380, kind="eien", slot="weapon", subs=()).contributions(TWIN_STRIKER_CRIMSON)
        self.assertEqual((totals["atk"], totals["strength"], totals["season_strength"]), (475, 812, 525))
        self.assertEqual(sorted(v for k, v in totals.items() if k.endswith("_raw")), [17500, 17500])

    def test_raid_weapon_370_values(self):
        # S4 のレイド武器370（大陸版の実測。敏捷の装備で 攻撃力433・敏捷741・耐久力3334・強度375）。進化ステータスは
        # スタレゾふぁん！の表の 35000/35000（以前の 17500 は暁光380 の値）。ステータス1・2はジョブの型で固定（炎舞は会心・ファスト）
        totals = self._piece(370, kind="raid", slot="weapon", subs=()).contributions(TWIN_STRIKER_CRIMSON)
        self.assertEqual((totals["atk"], totals["strength"], totals["endurance_gear"], totals["season_strength"]),
                         (433, 741, 3334, 375))
        self.assertEqual({k: v for k, v in totals.items() if k.endswith("_raw")},
                         {"crit_raw": 35000, "fast_raw": 35000})

    def _gem(self, slot, gem, job):
        from game_data.equipment.equipment import make_equipment
        from game_data.equipment.equipment_set import equipment_set
        bare = equipment_set(make_equipment(slot, 260, ("crit", "fast", "mastery")))
        with_gem = equipment_set(make_equipment(slot, 260, ("crit", "fast", "mastery"), gem=gem))
        a, b = bare.contributions(job), with_gem.contributions(job)
        return {k: b.get(k, 0) - a.get(k, 0) for k in set(a) | set(b) if b.get(k, 0) != a.get(k, 0)}

    def test_s4_gems_have_the_measured_values(self):
        # 刻印（S4）の実測: Wandering Traveler 通常 幸運4040・万能3520、Dream Manifestor 92/101/112、
        # 耳の赤 通常 133/101、腕輪の紫 精 3260/2740（`gem.py` の S4 の値の表）
        cases = (
            ("head", "s4_blood_bowl", {"luck_raw": 4040, "versatility_raw": 3520}),
            ("head", "s4_clock_gazer:sei", {"mastery_raw": 4300, "versatility_raw": 3785}),
            ("weapon", "s4_predator:kiwami", {"atk_all_element": 112}),
            ("earring", "s4_owari", {"agility": 133, "atk_all_element": 101}),
            ("bracelet_left", "s4_providence_eye:sei", {"mastery_raw": 3260, "versatility_raw": 2740}),
        )
        for slot, gem, values in cases:
            with self.subTest(gem=gem):
                self.assertEqual(self._gem(slot, gem, TWIN_STRIKER_CRIMSON), values)

    def test_past_season_gems_keep_their_values(self):
        # 過去のシーズンのジェムは S4 でも着けられ、値は S3 のまま
        for job in (TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON):
            with self.subTest(job=job.id):
                self.assertEqual(self._gem("head", "blood_bowl", job),
                                 {"luck_raw": 1010, "versatility_raw": 880})

    def test_s4_gems_cannot_be_worn_by_an_s3_job(self):
        from game_data.equipment.equipment import make_equipment
        from game_data.equipment.gem import S4_GEMS
        from game_data.equipment import tables
        from game_data.equipment.equipment_slot import EquipmentSlot

        piece = make_equipment("head", 260, ("crit", "fast", "mastery"), gem="s4_blood_bowl")
        def builder(job):
            return CharacterBuilder(job=job, pattern=NO_PSYCHOSCOPE,
                                    ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE)

        with self.assertRaises(ValueError):
            builder(S3_JOB).equip(piece)
        builder(TWIN_STRIKER_CRIMSON).equip(piece)

        head = EquipmentSlot.HEAD
        self.assertFalse(set(S4_GEMS) & set(tables.allowed_gems(head, season="s3")))
        usable = set(tables.allowed_gems(head, season="s4"))
        self.assertTrue(usable >= set(tables.allowed_gems(head, season="s3")))
        self.assertEqual(set(tables.allowed_gems(head, season="s4", only_season=True)),
                         {g for g in S4_GEMS if g.allows(head)})

    def test_test_only_gems_are_not_offered_as_choices(self):
        """ゲームに無いテスト用のジェム（会心のジェム・主能力のジェムなど）は GUI・最適化の一覧に出ない。"""
        from game_data.equipment import tables
        from game_data.equipment.equipment_slot import EquipmentSlot
        from game_data.equipment.gem import GEMS, gem

        test_gems = {g for g in GEMS if g.test_only}
        self.assertIn(gem("main_stat_gem")[0], test_gems)   # 名前では引ける（テスト用のシナリオが使う）
        for slot in EquipmentSlot:
            for season in (None, "s3", "s4"):
                with self.subTest(slot=slot.value, season=season):
                    self.assertFalse(test_gems & set(tables.allowed_gems(slot, season=season)))
                    self.assertFalse(test_gems & set(tables.allowed_gems(slot, season=season, only_season=True)))

    def test_level_320_weapon_values(self):
        # 実測（攻撃力323・進化ステータス 12000/6000/3600）
        totals = self._piece(320, slot="weapon").contributions(TWIN_STRIKER_CRIMSON)
        self.assertEqual(totals["atk"], 323)
        self.assertEqual(totals["season_strength"], 120)
        self.assertEqual((totals["crit_raw"], totals["fast_raw"], totals["mastery_raw"]),
                         (12000, 6000, 3600))
