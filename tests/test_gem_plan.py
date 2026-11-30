"""ジェムの装着（`src/ResoSim/game_data/equipment/gem_attach.py`）と付け方の計画
（`src/ResoSim/optimizer/gem_plan.py`）の不変条件。

付け方の期待コストと等級の分布、ジェムの付け直しになる変更の判定、ステータス3の選択肢が
同じ装備のまま変えられるものだけであること、予算の計画がどの予算で切っても予算内に収まり、
コストあたりの伸びが単調に減り、最後には部位ごとの最良に届くこと、今のジェムが目標に
届いていれば付け方の候補に出ないこと、`--gems` の指定。
"""

import unittest
from dataclasses import replace

import _bootstrap  # noqa: F401  (sys.path 設定)

from game_data.equipment.gem_attach import (
    ATTACH_COSTS, UPPER_ODDS, attach_policies, needs_reattach, parse_cost_overrides,
)
from optimizer.gem_plan import (
    GemValue, SlotValues, budget_plan, parse_gems, plan_at, slot_choices, stat3_options,
    restrict_kinds, transition_spec, upper_hull,
)
from optimizer.presets import PRESETS, _piece as _preset_piece
from optimizer.spec import template
from scenarios import twin_striker_crimson as crimson


# 虚妄（レイド防具）・レイド武器を含む装備（炎舞のビルドの装備を270まで上げたもの）で確かめる
START = PRESETS["s4_twin_striker_crimson_320_3min"].start.with_(equipment=tuple(
    _preset_piece(p, {"kyomou": 270, "raid": 270, "kyoku": 260, "takumi": 260})
    for p in crimson.EQUIPMENT.pieces
))
JOB = template(START.template).job


def _piece(slot):
    return next(p for p in START.equipment if p.slot == slot)


class AttachPolicyTest(unittest.TestCase):
    def test_odds_sum_to_one(self):
        self.assertAlmostEqual(sum(UPPER_ODDS.values()), 1.0)

    def test_expected_costs_and_distributions(self):
        policies = {p.name: p for p in attach_policies(62, 70)}
        self.assertEqual(policies["normal"].expected_cost, 62)
        self.assertEqual(policies["upper_once"].expected_cost, 70)
        self.assertAlmostEqual(policies["upper_sei"].expected_cost, 200)
        self.assertAlmostEqual(policies["upper_kiwami"].expected_cost, 1400)
        for policy in policies.values():
            self.assertAlmostEqual(sum(p for _, p in policy.distribution), 1.0)
        # 精以上まで続けたときに極で終わるのは 5/35
        self.assertAlmostEqual(dict(policies["upper_sei"].distribution)["kiwami"], 1 / 7)
        self.assertEqual(policies["upper_sei"].tries_90, 6)
        self.assertEqual(policies["upper_kiwami"].tries_90, 45)

    def test_cost_overrides(self):
        self.assertEqual(parse_cost_overrides("red=80/90"), {"red": (80.0, 90.0)})
        self.assertEqual(ATTACH_COSTS["gold"], (62, 70))
        with self.assertRaises(ValueError):
            parse_cost_overrides("red=80")


class ReattachTest(unittest.TestCase):
    def test_stat3_is_free_and_others_are_not(self):
        ring = _piece("ring")     # 極: ステータス1・2・3
        stat3 = replace(ring, sub_stats=ring.sub_stats[:2] + ("luck",))
        stat1 = replace(ring, sub_stats=("luck",) + ring.sub_stats[1:])
        self.assertFalse(needs_reattach(ring, stat3))
        self.assertTrue(needs_reattach(ring, stat1))
        self.assertTrue(needs_reattach(ring, replace(ring, rare_stat=None)))

    def test_kyomou_only_has_stat3(self):
        head = _piece("head")
        self.assertEqual(head.kind, "kyomou")
        self.assertFalse(needs_reattach(head, replace(head, sub_stats=("luck",))))
        other = "kyoshoku" if head.series == "genmu" else "genmu"
        self.assertTrue(needs_reattach(head, replace(head, series=other)))

    def test_stat3_options_never_need_reattach(self):
        for piece in START.equipment:
            options = stat3_options(piece, JOB)
            self.assertIn(piece, options)
            for option in options:
                self.assertFalse(needs_reattach(piece, option), (piece, option))
        weapon = _piece("weapon")           # レイド武器はステータス3が無い
        self.assertEqual(stat3_options(weapon, JOB), [weapon])


def _slot(slot, gem=None, grade=None, current=0.0, rows=()):
    piece = replace(_piece(slot), gem=gem, gem_grade=grade)
    return SlotValues(piece, current, tuple(rows))


def _row(gem, rarity, n, s, k):
    return GemValue(gem, rarity, {"normal": n, "sei": s, "kiwami": k})


# 赤のコストを抜いた表（コストの分からないレアリティを計画から外すことを確かめる）
NO_RED = {r: c for r, c in ATTACH_COSTS.items() if r != "red"}


class BudgetPlanTest(unittest.TestCase):
    VALUES = [
        _slot("head", rows=(
            _row("clock_gazer", "gold", 0.013, 0.014, 0.015),
            _row("patrol_eye", "blue", 0.004, 0.005, 0.006),
        )),
        _slot("bracelet_left", "providence_eye", "normal", 0.009, rows=(
            _row("providence_eye", "purple", 0.009, 0.010, 0.011),
        )),
        _slot("ring", "fire_kanikumo", "normal", 0.005, rows=(
            _row("predator", "gold", 0.010, 0.011, 0.012),
            _row("hajime", "red", 0.022, 0.024, 0.026),     # コスト不明（計画に入らない）
            _row("fire_kanikumo", "blue", 0.005, 0.006, 0.007),
        )),
    ]

    def test_efficiency_decreases_and_reaches_the_best(self):
        steps = budget_plan(self.VALUES, NO_RED)
        rates = [s.efficiency for s in steps]
        self.assertEqual(rates, sorted(rates, reverse=True))
        self.assertTrue(all(r > 0 for r in rates))
        final = plan_at(steps, self.VALUES, float("inf"))
        self.assertEqual(final["head"].gem, "clock_gazer")
        self.assertEqual(final["head"].policy.name, "upper_kiwami")
        self.assertEqual(final["ring"].gem, "predator")      # 赤はコストが無いので選ばない
        with_red = plan_at(budget_plan(self.VALUES, ATTACH_COSTS), self.VALUES, float("inf"))
        self.assertEqual(with_red["ring"].gem, "hajime")

    def test_every_budget_stays_within_budget(self):
        steps = budget_plan(self.VALUES, ATTACH_COSTS)
        current = sum(v.current for v in self.VALUES)
        for budget in (0, 10, 70, 150, 500, 2000, 10000):
            chosen = plan_at(steps, self.VALUES, budget)
            self.assertLessEqual(sum(c.cost for c in chosen.values()), budget + 1e-9)
            gain = sum(c.value for c in chosen.values()) - current
            self.assertGreaterEqual(gain, -1e-12)

    def test_hull_is_concave(self):
        for values in self.VALUES:
            hull = upper_hull(slot_choices(values, ATTACH_COSTS))
            self.assertTrue(hull[0].keep)
            slopes = [
                (b.value - a.value) / (b.cost - a.cost) for a, b in zip(hull, hull[1:])
            ]
            self.assertEqual(slopes, sorted(slopes, reverse=True))

    def test_restricted_kinds_keep_the_target_and_cheaper_rarities(self):
        restricted = restrict_kinds(self.VALUES, {"head": "patrol_eye", "ring": "predator"}, ATTACH_COSTS)
        head = {row.gem for row in restricted[0].gems}
        ring = {row.gem for row in restricted[2].gems}
        self.assertEqual(head, {"patrol_eye"})              # 金のクロックゲイザーは目標より高い
        self.assertEqual(ring, {"predator", "fire_kanikumo"})   # 赤は金より高い、青は安い
        self.assertEqual(restricted[1], self.VALUES[1])     # 目標の無い部位はそのまま
        final = plan_at(budget_plan(restricted, ATTACH_COSTS), restricted, float("inf"))
        self.assertEqual(final["head"].gem, "patrol_eye")

    def test_reached_target_is_not_offered_again(self):
        values = _slot("bracelet_left", "providence_eye", "sei", 0.010, rows=(
            _row("providence_eye", "purple", 0.009, 0.010, 0.011),
        ))
        names = {c.policy.name for c in slot_choices(values, ATTACH_COSTS) if not c.keep}
        self.assertNotIn("upper_sei", names)
        self.assertIn("upper_kiwami", names)


class TransitionTest(unittest.TestCase):
    def test_reattached_pieces_lose_the_gem_and_others_keep_it(self):
        ring, necklace = _piece("ring"), _piece("necklace")
        target = START.with_(equipment=tuple(
            replace(p, sub_stats=("luck",) + p.sub_stats[1:], gem="hajime", gem_grade="kiwami")
            if p.slot == "ring" else
            replace(p, sub_stats=p.sub_stats[:2] + ("luck",), gem="hajime", gem_grade="kiwami")
            if p.slot == "necklace" else p
            for p in START.equipment
        ))
        result = {p.slot: p for p in transition_spec(START, target).equipment}
        self.assertEqual((result["ring"].gem, result["ring"].gem_grade), (None, None))
        self.assertEqual(
            (result["necklace"].gem, result["necklace"].gem_grade),
            (necklace.gem, necklace.gem_grade),
        )
        self.assertEqual(result["necklace"].sub_stats[-1], "luck")
        self.assertNotEqual(ring.gem, None)


class ParseGemsTest(unittest.TestCase):
    def test_grade_only_keeps_the_kind(self):
        spec = parse_gems("head=kiwami,body=clock_gazer:sei", START)
        head = next(p for p in spec.equipment if p.slot == "head")
        body = next(p for p in spec.equipment if p.slot == "body")
        self.assertEqual((head.gem, head.gem_grade), (_piece("head").gem, "kiwami"))
        self.assertEqual((body.gem, body.gem_grade), ("clock_gazer", "sei"))

    def test_unknown_grade_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_gems("head=clock_gazer:best", START)


if __name__ == "__main__":
    unittest.main()
