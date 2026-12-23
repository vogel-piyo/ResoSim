"""S4 の装備の完成度と紫品質（`game_data/equipment/tables.py` の「完成度」）。

最小値（完成度0）と100の間を直線で補って切り捨てる式が台湾版の実測（極320 の防具・匠の武器 320/340/360・
レイド防具340/350）を再現すること、ステータス3（改鋳）を未選択にできること、
完成度100・金は従来とビット単位で同じこと、紫品質の規則（S4 の極だけ・完成度80まで・レアステータス無し）。
"""

import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from game_data.equipment.equipment import make_equipment
from game_data.equipment.gem_attach import needs_reattach
from game_data.equipment.tables import LEVEL_VALUES, LOW_LEVEL_VALUES
from optimizer.spec import PieceSpec


def _values(slot, level, subs, kind="kyoku", **kwargs):
    e = make_equipment(slot, level, subs, kind=kind, **kwargs).validate("strength")
    return e.contributions("strength")


# 台湾版の極320の防具: 完成度 → (強度, 防御力, 筋力, 耐久力, ステータス1, 2, 3)
ARMOR_320 = {
    1: (45, 1432, 507, 2283, 4515, 2257, None),
    2: (46, 1433, 507, 2285, 4530, 2265, None),
    3: (47, 1434, 508, 2287, 4545, 2272, None),
    61: (90, 1510, 534, 2406, 5416, 2707, 1624),
    71: (98, 1523, 538, 2426, 5565, 2782, 1669),
}

# 台湾版の最小値（完成度0とみなす）と完成度100: (強度, 攻撃力, 筋力, 耐久力, ステータス1)
TAKUMI_WEAPON = {
    320: {0: (45, 296, 507, 2281, 12000), 100: (120, 323, 552, 2486, 16125)},
    340: {0: (93, 315, 539, 2427, 14250), 100: (201, 342, 585, 2632, 21750)},
    360: {0: (168, 326, 559, 2515, 16875), 100: (300, 380, 650, 2925, 36375)},
}
# レイド防具340: (強度, 防御力, 筋力, 耐久力, ステータス1・2)
RAID_ARMOR_340 = {0: (93, 1522, 539, 2427, 5250), 100: (201, 1652, 585, 2632, 8000)}


def _weapon_row(values):
    return (values.season_strength, values.attack, values.main_stat, values.endurance, values.weapon_sub_stat[0])


class CompletenessTest(unittest.TestCase):
    def test_armor_matches_the_measurements_within_one(self):
        for completeness, expected in ARMOR_320.items():
            got = _values("arms", 320, ("crit", "luck", "mastery"), completeness=completeness)
            actual = (got["season_strength"], got["defense"], got["main_stat"], got["endurance_gear"],
                      got["crit_raw"], got["luck_raw"], got["mastery_raw"])
            for name, a, e in zip(("強度", "防御力", "筋力", "耐久力", "ステ1", "ステ2", "ステ3"), actual, expected):
                if e is not None:
                    self.assertLessEqual(abs(a - e), 1, f"完成度{completeness} の{name}: {a} / 実測 {e}")

    def test_minimum_and_maximum_match_the_measurements(self):
        for level, rows in TAKUMI_WEAPON.items():
            self.assertEqual(_weapon_row(LOW_LEVEL_VALUES["takumi"][level]), rows[0])
            self.assertEqual(_weapon_row(LEVEL_VALUES["takumi"][level]), rows[100])
        for table, completeness in ((LOW_LEVEL_VALUES, 0), (LEVEL_VALUES, 100)):
            v = table["kyomou"][340]
            self.assertEqual((v.season_strength, v.defense["strength"], v.main_stat, v.endurance,
                              v.sub_stat[0], v.sub_stat[1]),
                             RAID_ARMOR_340[completeness][:4] + (RAID_ARMOR_340[completeness][4],) * 2)
        # 完成度1は最小値より少し高い
        got = _values("weapon", 320, ("crit", "luck"), kind="takumi", completeness=1)
        self.assertEqual((got["season_strength"], got["main_stat"], got["endurance_gear"], got["crit_raw"]),
                         (45, 507, 2283, 12041))

    def test_raid_armor_350_matches_the_measurement(self):
        got = _values("head", 350, ("crit",), kind="kyomou", completeness=37)
        self.assertEqual(got, {"season_strength": 132, "defense": 1628, "main_stat": 576, "endurance_gear": 2594,
                               "fixed_sub_stat_1": 7600, "fixed_sub_stat_2": 7600, "crit_raw": 1880})

    def test_minimums_of_the_upper_levels(self):
        # (強度, 防御力（筋/敏/知）, メインステータス, 耐久力, ステータス1, 2, 3)
        def row(kind, level):
            v = LOW_LEVEL_VALUES[kind][level]
            return (v.season_strength, *(v.defense[s] for s in ("strength", "agility", "intellect")),
                    v.main_stat, v.endurance, *(v.sub_stat.get(stage) for stage in range(3)))

        self.assertEqual(row("kyomou", 350), (93, 1561, 892, 446, 552, 2486, 5750, 5750, 1575))
        self.assertEqual(row("kyomou", 360), (168, 1578, 902, 451, 559, 2515, 6250, 6250, 1875))
        self.assertEqual(row("kyomou", 365), (168, 1669, 954, 477, 591, 2661, 6625, 6625, 1875))
        self.assertEqual(row("kyomou", 370), (168, 1743, 996, 498, 617, 2778, 6875, 6875, 1875))
        self.assertEqual(row("kyoku", 360), (168, 1578, 902, 451, 559, 2515, 6250, 3125, 1875))
        self.assertEqual(LOW_LEVEL_VALUES["kyoku"][360].weapon_sub_stat, {0: 12500, 1: 6250, 2: 3750})
        self.assertEqual(LOW_LEVEL_VALUES["takumi"][360].defense, LOW_LEVEL_VALUES["kyoku"][360].defense)

    def test_defense_ratio_is_the_same_in_every_season(self):
        # 筋 : 敏 : 知 = 3.5 : 2 : 1（防御力を持つ装備すべて）
        for kind, levels in LEVEL_VALUES.items():
            for level, v in levels.items():
                if v.defense and level in (220, 240, 250, 260, 265, 270):
                    with self.subTest(kind=kind, level=level):
                        self.assertEqual(v.defense["agility"], v.defense["intellect"] * 2)
                        self.assertEqual(v.defense["strength"] * 2, v.defense["agility"] * 3.5)

    def test_raid_weapon_350(self):
        v = LEVEL_VALUES["raid"][350]
        self.assertEqual(_weapon_row(v), (252, 361, 617, 2778, 21500))
        self.assertEqual(v.weapon_sub_stat[1], 21500)
        with self.assertRaises(ValueError):    # レイド武器の完成度は常に100
            make_equipment("weapon", 350, kind="raid", completeness=50).validate("strength")

    def test_stat3_can_be_left_unrecast(self):
        for kind, subs, slot in (("kyoku", ("crit", "luck"), "head"), ("takumi", ("crit",), "head"),
                                 ("kyomou", (), "head")):
            for level, completeness in ((320 if kind != "kyomou" else 340, 37), (260 if kind != "kyomou" else 270, 100)):
                with self.subTest(kind=kind, level=level):
                    full = _values(slot, level, subs + ("mastery",), kind=kind, completeness=completeness)
                    bare = _values(slot, level, subs + (None,), kind=kind, completeness=completeness)
                    stat3 = full.pop("mastery_raw") - bare.get("mastery_raw", 0)
                    self.assertGreater(stat3, 0)
                    bare.pop("mastery_raw", None)
                    self.assertEqual(full, bare)
        with self.assertRaises(ValueError):    # ステータス1・2 は未選択にできない
            _values("head", 320, (None, "luck", "crit"))
        piece = PieceSpec(slot="head", level=320, kind="kyoku", sub_stats=("crit", "luck", None))
        self.assertIsNone(piece.to_equipment().sub_stats[2])

    def test_values_increase_with_completeness(self):
        for kind, subs, levels in (("kyoku", ("crit", "luck", "fast"), (320, 340, 360)),
                                   ("takumi", ("crit", "fast"), (320, 340, 360)),
                                   ("kyomou", ("fast",), (340, 350, 360, 365, 370))):
            for level in levels:
                for slot in (("weapon", "head") if kind != "kyomou" else ("head",)):
                    previous = None
                    for completeness in range(1, 101):
                        got = _values(slot, level, subs, kind=kind, completeness=completeness)
                        if previous is not None:
                            for field, value in got.items():
                                self.assertGreaterEqual(value, previous[field], (kind, level, slot, completeness, field))
                        previous = got

    def test_full_completeness_is_unchanged(self):
        default = make_equipment("head", 340, ("crit", "luck", "fast"))
        explicit = make_equipment("head", 340, ("crit", "luck", "fast"), completeness=100, quality="gold")
        self.assertEqual(default, explicit)
        self.assertEqual(default.contributions("strength"), explicit.contributions("strength"))

    def test_purple_is_kyoku_without_rare_stat(self):
        gold = _values("arms", 320, ("crit", "luck", "mastery"), completeness=61)
        purple = _values("arms", 320, ("crit", "luck", "mastery"), completeness=61, quality="purple")
        self.assertEqual(gold, purple)
        self.assertEqual(make_equipment("arms", 320, ("crit", "luck", "mastery"), quality="purple").completeness, 80)

    def test_rules(self):
        cases = [
            dict(slot="arms", level=320, subs=("crit", "luck", "mastery"), completeness=81, quality="purple"),
            dict(slot="arms", level=320, subs=("crit", "luck", "mastery"), completeness=0),
            dict(slot="arms", level=320, subs=("crit", "luck", "mastery"), completeness=101),
            dict(slot="arms", level=260, subs=("crit", "luck", "mastery"), completeness=50),   # S3 は100だけ
            dict(slot="arms", level=320, subs=("crit", "mastery"), kind="takumi", quality="purple"),
            dict(slot="arms", level=270, subs=("crit",), kind="kyomou", completeness=50),  # S3 のレイド装備
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                _values(case.pop("slot"), case.pop("level"), case.pop("subs"), **case)
        with self.assertRaises(ValueError):
            make_equipment("head", 320, ("crit", "luck", "fast"), rare_stat="chant_speed_up",
                           quality="purple").validate("strength")

    def test_piece_spec_and_reattach(self):
        base = PieceSpec(slot="head", level=320, kind="kyoku", sub_stats=("crit", "luck", "fast"))
        lower = PieceSpec(slot="head", level=320, kind="kyoku", sub_stats=("crit", "luck", "fast"),
                          completeness=50, quality="purple")
        self.assertEqual(lower.to_equipment().completeness, 50)
        self.assertTrue(needs_reattach(base, lower))
        self.assertFalse(needs_reattach(base, base))


if __name__ == "__main__":
    unittest.main()
