"""防具のレアステータスと、S4 の金品質の極の武器のステータス1・2の組。

防具のレアステータスはゲーム内で確認したもの（S4 の極・匠の筋力の装備）。武器の組の出典はスタレゾふぁん！「武器･装備入手方法と強化まとめ」:
「金品質武器の進化ステータスには、クラスが持つ2種類の型の推奨ステータスの組み合わせのみ出現」（紫はランダム、クラフトは自由）。
"""

import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from game_data.equipment.equipment import make_equipment
from game_data.equipment.equipment_kind import KYOKU, TAKUMI
from game_data.equipment.equipment_set import equipment_set
from game_data.equipment.equipment_slot import EquipmentSlot
from game_data.equipment.sub_stat import SubStat
from game_data.equipment.tables import class_weapon_sub_stat_pairs, weapon_sub_stat_pairs
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from optimizer.equipment_search import piece_options


JOB = TWIN_STRIKER_CRIMSON


class ArmorRareStatTest(unittest.TestCase):
    """防具のレアステータス。筋力の320の装備でゲーム内で確認した一覧（HP上限は4000で幅が無い・物理防御力は付かない）。"""

    def test_options_per_armor_slot(self):
        from game_data.equipment.tables import allowed_rare_stats

        expected = {
            "head": {"chant_speed_up", "max_hp_up"},
            "body": {"max_hp_up"},
            "arms": {"armor_attack_speed_up", "max_hp_up"},
            "legs": {"max_hp_up"},
            "bracelet_left": {"max_hp_up"},
            "bracelet_right": {"max_hp_up"},
        }
        for slot, names in expected.items():
            with self.subTest(slot=slot):
                got = {r.name for r in allowed_rare_stats(EquipmentSlot(slot), "strength", 320, KYOKU)}
                self.assertEqual(got, names)

    def test_max_hp_depends_on_the_level(self):
        for kind in ("kyoku", "takumi"):
            subs = ("crit", "luck", "fast") if kind == "kyoku" else ("crit", "fast")
            for level, value in ((220, 4000), (240, 5000), (260, 6000), (320, 4000), (340, 5000), (360, 6000)):
                with self.subTest(kind=kind, level=level):
                    head = make_equipment("head", level, subs, rare_stat="max_hp_up", kind=kind)
                    head.validate(JOB.main_stat, JOB.id)
                    self.assertEqual(equipment_set(head).contributions(JOB)["hp_bonus"], value)

    def test_old_defense_rare_stat_is_dropped_from_saved_builds(self):
        from webapp.builds import spec_from_json, spec_to_json
        from optimizer.presets import PRESETS

        data = spec_to_json(PRESETS["s4_twin_striker_crimson_320_3min"].start)
        head = next(p for p in data["equipment"] if p["slot"] == "head")
        head["rare_stat"] = "armor_defense_up"
        head["rare_stat_value"] = 300
        loaded = spec_from_json(data)
        self.assertIsNone(next(p for p in loaded.equipment if p.slot == "head").rare_stat)


class S4GoldWeaponPairTest(unittest.TestCase):

    def test_pairs_are_the_two_types_of_the_class(self):
        pairs = class_weapon_sub_stat_pairs("twin_striker_crimson")
        self.assertEqual(set(pairs), {
            (SubStat.CRIT, SubStat.FAST), (SubStat.FAST, SubStat.CRIT),          # 炎舞型
            (SubStat.LUCK, SubStat.MASTERY), (SubStat.MASTERY, SubStat.LUCK),    # 双炎型
        })
        self.assertEqual(class_weapon_sub_stat_pairs("twin_striker_formless"), pairs)

    def test_only_s4_gold_kyoku_weapons_are_restricted(self):
        w = EquipmentSlot.WEAPON
        self.assertIsNotNone(weapon_sub_stat_pairs(KYOKU, w, 320, "gold", JOB.id))
        self.assertIsNone(weapon_sub_stat_pairs(KYOKU, w, 260, "gold", JOB.id))        # S3
        self.assertIsNone(weapon_sub_stat_pairs(KYOKU, w, 320, "purple", JOB.id))      # 紫はランダム
        self.assertIsNone(weapon_sub_stat_pairs(TAKUMI, w, 320, "gold", JOB.id))       # クラフトは自由
        self.assertIsNone(weapon_sub_stat_pairs(KYOKU, EquipmentSlot.HEAD, 320, "gold", JOB.id))

    def test_validation(self):
        make_equipment("weapon", 340, ("fast", "crit", "mastery")).validate(JOB.main_stat, JOB.id)
        make_equipment("weapon", 340, ("luck", "mastery", "crit")).validate(JOB.main_stat, JOB.id)
        with self.assertRaises(ValueError):
            make_equipment("weapon", 340, ("crit", "luck", "fast")).validate(JOB.main_stat, JOB.id)
        # 紫品質・S3 の極・匠は自由
        make_equipment("weapon", 340, ("crit", "luck", "fast"), quality="purple").validate(JOB.main_stat, JOB.id)
        make_equipment("weapon", 260, ("crit", "luck", "fast")).validate(
            TWIN_STRIKER_CRIMSON.main_stat, TWIN_STRIKER_CRIMSON.id)
        make_equipment("weapon", 340, ("crit", "luck"), kind="takumi").validate(JOB.main_stat, JOB.id)

    def test_optimizer_candidates_follow_the_pairs(self):
        options = [o for o in piece_options(EquipmentSlot.WEAPON, JOB, {"kyoku": 360}) if o.kind == "kyoku"]
        self.assertTrue(options)
        self.assertEqual({o.sub_stats[:2] for o in options},
                         {("crit", "fast"), ("fast", "crit"), ("luck", "mastery"), ("mastery", "luck")})
        for option in options[:20]:
            option.to_equipment().validate(JOB.main_stat, JOB.id)


if __name__ == "__main__":
    unittest.main()
