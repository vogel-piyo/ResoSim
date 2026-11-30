"""蒼海・暁光の武器（種別 `soukai`/`eien`）と武器改造の効果（`Equipment.mods`。`game_data/equipment/weapon_mods.py`）。

数値はスタレゾふぁん！の装備ステータスの表（S3「シーズン3の武器･装備入手方法と強化まとめ」・
S4「武器･装備入手方法と強化まとめ」）。効果は①②が率、③がレイド武器と同じ型ごとの5種、④が型ごとの増強。
"""

import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.character_builder import CharacterBuilder
from game_data.equipment.equipment import make_equipment
from game_data.equipment.equipment_kind import EIEN, SOUKAI
from game_data.equipment.equipment_set import equipment_set
from game_data.equipment.tables import LEVEL_VALUES, allowed_rare_stats, weapon_mod_choices
from game_data.equipment.equipment_slot import EquipmentSlot
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from model.damage_context import NO_SKILL, DamageContext
from scenarios.base_stat import BASE_STAT


CRIMSON_MODS = ("mod_crit", "mod_fast", "raid_crit_damage_up", "mod_crimson_ignition_amp")


def weapon(level, kind="eien", mods=()):
    return make_equipment("weapon", level, kind=kind, mods=mods)


def character(job, piece, skills=("ignition",)):
    builder = CharacterBuilder(
        job=job, pattern=NO_PSYCHOSCOPE, ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    ).stat(BASE_STAT).equip(piece)
    for skill in skills:
        builder.skill(skill)
    return builder.build()


def final(char, skill=NO_SKILL, buffs=()):
    simulator = Simulator(char)
    for buff in buffs:
        simulator.buff_manager.add(buff, 10)
    context = DamageContext(battle_state=simulator.state, character=char, skill=skill, attack=None)
    return StatCalculator().build(context)


class WeaponValuesTest(unittest.TestCase):

    # (強度, 攻撃力, メインステータス, 耐久力, ステータス1・2)
    SOUKAI_TABLE = {
        # S2 の蒼海（ゲームウィズの表。100 はステータス1・2の値が無い）
        100: (80, 128, 231, 925, 0), 140: (134, 151, 268, 1209, 702),
        160: (250, 205, 364, 1641, 983), 180: (300, 225, 400, 1800, 1240),
        220: (180, 225, 400, 1800, 1710), 240: (252, 256, 456, 2052, 2370),
        260: (375, 307, 547, 2462, 2700), 280: (525, 337, 600, 2700, 3900),
    }
    EIEN_TABLE = {
        320: (180, 337, 600, 2700, 6000), 340: (252, 361, 617, 2778, 8000),
        360: (375, 433, 741, 3334, 10750), 380: (525, 475, 812, 3656, 17500),
    }

    def test_every_level_matches_the_table(self):
        for kind, table, job in (("soukai", self.SOUKAI_TABLE, TWIN_STRIKER_CRIMSON),
                                 ("eien", self.EIEN_TABLE, TWIN_STRIKER_CRIMSON)):
            self.assertEqual(sorted(LEVEL_VALUES[kind]), sorted(table))
            for level, (strength_season, attack, main, endurance, sub) in table.items():
                with self.subTest(kind=kind, level=level):
                    totals = equipment_set(weapon(level, kind)).contributions(job)
                    # 蒼海は S3 の装備なので、シーズン強度は S4 のジョブでは数えない
                    self.assertEqual(
                        (totals.get("season_strength", 0), totals["atk"], totals["strength"], totals["endurance_gear"]),
                        (0 if kind == "soukai" else strength_season, attack, main, endurance))
                    # ステータス1・2は等しく、ジョブの型で固定（炎舞は会心・ファスト。仮）
                    self.assertEqual({k: v for k, v in totals.items() if k.endswith("_raw") and v},
                                     {"crit_raw": sub, "fast_raw": sub} if sub else {})

    def test_soukai_is_s3_and_eien_is_s4(self):
        self.assertEqual({lv: v.season for lv, v in LEVEL_VALUES["soukai"].items()},
                         {100: "s2", 140: "s2", 160: "s2", 180: "s2", 220: "s3", 240: "s3", 260: "s3", 280: "s3"})
        self.assertTrue(all(v.season == "s4" for v in LEVEL_VALUES["eien"].values()))
        # シーズン強度はジョブのシーズンと同じ装備のものだけ
        self.assertNotIn("season_strength", equipment_set(weapon(280, "soukai")).contributions(TWIN_STRIKER_CRIMSON))

    def test_raid_weapon_attack_follows_s3_formula_for_soukai(self):
        # S2 の 100〜180 は式に合わない（100 と 140 が ±1 ずれる）ので S3 の燼空・蒼海だけ
        for level, values in LEVEL_VALUES["soukai"].items():
            if values.season != "s3":
                continue
            self.assertEqual(values.attack, values.main_stat * 9 // 16, level)


class WeaponModRulesTest(unittest.TestCase):

    def test_mods_have_four_positions_with_per_class_choices(self):
        job = TWIN_STRIKER_CRIMSON.id
        self.assertEqual([m.name for m in weapon_mod_choices(0, job)],
                         ["mod_crit", "mod_fast", "mod_luck", "mod_mastery", "mod_versatility"])
        self.assertEqual(weapon_mod_choices(1, job), weapon_mod_choices(0, job))
        self.assertIn("raid_crit_damage_up", [m.name for m in weapon_mod_choices(2, job)])
        self.assertEqual([m.name for m in weapon_mod_choices(3, job)],
                         ["mod_physical_amp", "mod_crimson_mastery_amp", "mod_crimson_ignition_amp"])
        self.assertEqual([m.name for m in weapon_mod_choices(3, "twin_striker_formless")],
                         ["mod_physical_amp", "mod_formless_lucky_amp", "mod_formless_gear_amp"])

    def test_validation(self):
        job = TWIN_STRIKER_CRIMSON
        weapon(380, mods=CRIMSON_MODS).validate(job.main_stat, job.id)
        # 足りない枠は空き
        self.assertEqual(weapon(380, mods=("mod_crit",)).mods[1:], (None, None, None))
        bad = (
            ("mod_crit", "mod_crit"),                               # ①②が同じ（仮）
            ("raid_crit_damage_up",),                               # ①に③の効果
            (None, None, "mod_crit"),                               # ③に①の効果
            (None, None, None, "mod_formless_gear_amp"),            # ほかの型の④
        )
        for mods in bad:
            with self.subTest(mods=mods), self.assertRaises(ValueError):
                weapon(380, mods=mods).validate(job.main_stat, job.id)
        # 蒼海・暁光以外には付かず、蒼海・暁光には rare_stat が付かない
        with self.assertRaises(ValueError):
            make_equipment("weapon", 370, kind="raid", mods=("mod_crit",)).validate(job.main_stat, job.id)
        with self.assertRaises(ValueError):
            make_equipment("weapon", 380, kind="eien", rare_stat="raid_crit_damage_up").validate(job.main_stat, job.id)
        for kind in (SOUKAI, EIEN):
            self.assertEqual(allowed_rare_stats(EquipmentSlot.WEAPON, "strength", 280, kind, job.id), ())


class WeaponModEffectTest(unittest.TestCase):

    def test_rates_and_third_mod(self):
        job = TWIN_STRIKER_CRIMSON
        plain = final(character(job, weapon(380)))
        modded = final(character(job, weapon(380, mods=("mod_crit", "mod_versatility", "raid_crit_damage_up"))))
        self.assertAlmostEqual(modded.crit - plain.crit, 0.06)
        self.assertAlmostEqual(modded.versatility - plain.versatility, 0.08)
        self.assertAlmostEqual(modded.dmg_crit - plain.dmg_crit, 0.15)
        # ファストは換算より前に足すので攻撃速度まで届く
        fast = final(character(job, weapon(380, mods=("mod_fast",))))
        self.assertAlmostEqual(fast.fast - plain.fast, 0.06)
        self.assertGreater(fast.general_attack_speed, plain.general_attack_speed)
        luck = final(character(job, weapon(380, mods=("mod_luck",))))
        self.assertAlmostEqual(luck.luck - plain.luck, 0.06)

    def test_amp_conditions(self):
        job = TWIN_STRIKER_CRIMSON
        always = character(job, weapon(380, mods=(None, None, None, "mod_physical_amp")))
        self.assertAlmostEqual(final(always).physical_amp, 0.04)
        self.assertEqual(final(always).magic_amp, 0)

        mastery = character(job, weapon(380, mods=(None, None, None, "mod_crimson_mastery_amp")))
        self.assertAlmostEqual(final(mastery, skill=mastery.skill("ignition")).physical_amp, 0.05)
        self.assertEqual(final(mastery).physical_amp, 0)

        ignition = character(job, weapon(380, mods=(None, None, None, "mod_crimson_ignition_amp")))
        buff = type(ignition.skill("ignition")).Buff()
        self.assertEqual(final(ignition).physical_amp, 0)
        self.assertAlmostEqual(final(ignition, buffs=(buff,)).physical_amp, 0.05)

    def test_lucky_amp_reaches_only_the_luck_damage(self):
        from engine.damage_calculator import DamageCalculator
        import dataclasses
        from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE

        # 双炎型の武器改造④（幸運の一撃の物理増強）を選べる型として、炎舞の id だけを双炎型にしたジョブ
        formless = dataclasses.replace(TWIN_STRIKER_CRIMSON, id="twin_striker_formless")

        def build(mods):
            return CharacterBuilder(
                job=formless, pattern=NO_PSYCHOSCOPE,
                ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
            ).stat(BASE_STAT).equip(make_equipment("weapon", 280, kind="soukai", mods=mods)).build()

        plain = build(())
        lucky = build((None, None, None, "mod_formless_lucky_amp"))
        self.assertAlmostEqual(final(lucky).lucky_amp, 0.05)
        self.assertEqual(final(lucky).physical_amp, 0)

        def luck_damage(char):
            simulator = Simulator(char)
            context = DamageContext(battle_state=simulator.state, character=char, skill=NO_SKILL, attack=None)
            StatCalculator().build(context)
            return DamageCalculator()._luck_damage(context, False)

        self.assertAlmostEqual(luck_damage(lucky) / luck_damage(plain),
                               (1 + 0.05 + final(plain).physical_amp) / (1 + final(plain).physical_amp))

    def test_mods_reach_gather_modifiers_through_the_builder(self):
        char = character(TWIN_STRIKER_CRIMSON, weapon(380, mods=CRIMSON_MODS))
        self.assertEqual(len(char.equipment_modifiers), 3)    # ①②④（③は生ステータスの足し算）

    def test_spec_round_trip(self):
        from optimizer.presets import _piece
        from webapp.builds import _mods_from_json

        piece = weapon(380, mods=CRIMSON_MODS)
        spec = _piece(piece, {"eien": 380})
        self.assertEqual(spec.mods, CRIMSON_MODS)
        self.assertEqual(spec.to_equipment(), piece)
        self.assertEqual(_mods_from_json([None, None, "", None]), ())
        self.assertEqual(_mods_from_json(list(CRIMSON_MODS)), CRIMSON_MODS)


class S2SoukaiModsTest(unittest.TestCase):
    """S2 の蒼海（Lv100〜180）の4つの効果は選ぶ形ではなく型で決まっている（炎舞は 会心+6%・ファスト+6%・
    会心ダメージ+15%・物理増強+4%）。"""

    S2_MODS = ("mod_crit", "mod_fast", "raid_crit_damage_up", "mod_physical_amp")

    def test_mods_are_fixed_by_class(self):
        job = TWIN_STRIKER_CRIMSON
        for level in (100, 140, 160, 180):
            with self.subTest(level=level):
                self.assertEqual([weapon_mod_choices(i, job.id, SOUKAI, level)[0].name for i in range(4)],
                                 list(self.S2_MODS))
                self.assertTrue(all(len(weapon_mod_choices(i, job.id, SOUKAI, level)) == 1 for i in range(4)))
                weapon(level, "soukai", self.S2_MODS).validate(job.main_stat, job.id)
                with self.assertRaises(ValueError):
                    weapon(level, "soukai", CRIMSON_MODS).validate(job.main_stat, job.id)
        # S3 の燼空・蒼海からは選ぶ形
        weapon(220, "soukai", CRIMSON_MODS).validate(job.main_stat, job.id)
        self.assertGreater(len(weapon_mod_choices(0, job.id, SOUKAI, 220)), 1)

    def test_effects_reach_the_final_stat(self):
        job = TWIN_STRIKER_CRIMSON
        bare = final(character(job, weapon(180, "soukai")))
        fixed = final(character(job, weapon(180, "soukai", self.S2_MODS)))
        self.assertAlmostEqual(fixed.crit - bare.crit, 0.06)
        self.assertAlmostEqual(fixed.dmg_crit - bare.dmg_crit, 0.15)
        self.assertAlmostEqual(fixed.physical_amp - bare.physical_amp, 0.04)

    def test_search_and_catalog_offer_the_one_choice(self):
        from optimizer.equipment_search import piece_options
        from webapp.builds import _weapon_mod_catalog
        job = TWIN_STRIKER_CRIMSON
        options = [o for o in piece_options(EquipmentSlot.WEAPON, job, {"soukai": 180}) if o.kind == "soukai"]
        self.assertEqual({(o.level, o.mods) for o in options}, {(180, self.S2_MODS)})
        catalog = _weapon_mod_catalog(SOUKAI, 180, job)
        self.assertEqual([(c["fixed"], [x["name"] for x in c["choices"]]) for c in catalog],
                         [(True, [m]) for m in self.S2_MODS])
        self.assertFalse(any(c["fixed"] for c in _weapon_mod_catalog(SOUKAI, 280, job)))


class WeaponModSearchTest(unittest.TestCase):
    """最適化が暁光の武器の武器改造の4枠を候補にし、重みで点数を付けられること。"""

    LEVELS = {"kyoku": 320, "eien": 380}

    def eien_options(self, keep=None):
        from optimizer.equipment_search import piece_options
        return [o for o in piece_options(EquipmentSlot.WEAPON, TWIN_STRIKER_CRIMSON, self.LEVELS, keep=keep)
                if o.kind == "eien"]

    def test_options_cover_every_mod_choice_and_are_valid(self):
        from itertools import combinations
        job = TWIN_STRIKER_CRIMSON
        options = self.eien_options()
        mods = {o.mods for o in options}
        # ①②は順番を区別しない組み合わせ（5種から2つ）× ③5種 × ④3種
        self.assertEqual(len(mods), len(list(combinations(weapon_mod_choices(0), 2)))
                         * len(weapon_mod_choices(2, job.id)) * len(weapon_mod_choices(3, job.id)))
        self.assertTrue(all(o.level == 380 and o.rare_stat is None and len(o.mods) == 4 for o in options))
        for option in options[::97]:
            option.to_equipment().validate(job.main_stat, job.id)

    def test_keep_gear_fixes_the_kind_but_searches_the_mods(self):
        current = self.eien_options()[0]
        options = self.eien_options(keep=current)
        self.assertEqual({o.kind for o in options}, {"eien"})
        self.assertGreater(len({o.mods for o in options}), 1)

    def test_contributions_carry_the_modifier_mods_as_pseudo_fields(self):
        from optimizer.equipment_search import contributions, mod_rate
        piece = next(o for o in self.eien_options() if o.mods == ("mod_crit", "mod_fast", "raid_crit_damage_up",
                                                                  "mod_crimson_ignition_amp"))
        c = contributions(piece, TWIN_STRIKER_CRIMSON)
        self.assertEqual({k for k in c if k.startswith("mod:")},
                         {"mod:mod_crit", "mod:mod_fast", "mod:mod_crimson_ignition_amp"})   # ③は生ステータス
        self.assertEqual(mod_rate("mod:mod_fast"), ("fast", 0.06))
        self.assertEqual(mod_rate("mod:mod_versatility"), ("versatility", 0.08))
        self.assertIsNone(mod_rate("mod:mod_physical_amp"))
        self.assertIsNone(mod_rate("crit_raw"))

    def test_shadow_character_gets_the_modifier(self):
        from optimizer.stat_weights import perturbed
        char = character(TWIN_STRIKER_CRIMSON, weapon(380))
        amp = perturbed(char, "mod:mod_physical_amp", 1.0)
        self.assertAlmostEqual(final(amp).physical_amp - final(char).physical_amp, 0.04)
        self.assertEqual(char.equipment_modifiers, ())

    def test_neighbors_treat_the_first_two_mods_as_a_set(self):
        from dataclasses import replace
        from optimizer.equipment_search import _is_neighbor
        current = self.eien_options()[0]
        a, b, c, d = current.mods
        self.assertFalse(_is_neighbor(current, replace(current, mods=(b, a, c, d))))   # 同じもの
        self.assertTrue(_is_neighbor(current, replace(current, mods=("mod_luck", a, c, d))))
        self.assertFalse(_is_neighbor(current, replace(current, mods=("mod_luck", "mod_versatility", c, d))))
        self.assertTrue(_is_neighbor(current, replace(current, mods=(a, b, c, "mod_crimson_mastery_amp"))))


if __name__ == "__main__":
    unittest.main()
