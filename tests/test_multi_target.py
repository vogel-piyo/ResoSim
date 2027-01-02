"""複数の敵（`Target.count`）と撃破（`Target.mortal`）の不変条件。

数値ではなく振る舞いを見る: 1体・対象なしは従来と同じ値、体数が増えると合計は増えるが
1体あたりは式（範囲タグは3体まで100%・以降 (体数−2)^−0.3）どおりに下がる、撃破は mortal のときだけ起きる、
多重炎斬は体数で伸び、霊火刈奪は撃破で霊火が増える。
"""

import dataclasses
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.battle.target import MAX_TARGETS, Target, TargetState, area_falloff, extra_target_rate, single_falloff_rate
from scenarios.twin_striker_crimson_oath import SCENARIO

HP = 20_000_000.0


def total(count, **kwargs):
    target = Target(max_hp=HP, count=count, **kwargs)
    return SCENARIO.run(seed=3, expected_damage=True, target=target).result.total_damage


class TargetModelTest(unittest.TestCase):

    def test_count_range_is_validated(self):
        for bad in (0, MAX_TARGETS + 1):
            with self.assertRaises(ValueError):
                Target(max_hp=1, count=bad)

    def test_hit_reduces_every_alive_enemy(self):
        state = TargetState(Target(max_hp=100, count=3))
        state.hit([30] * 3)
        self.assertEqual(state.hps, [70, 70, 70])

    def test_mortal_enemies_are_defeated_once_and_stop_being_hit(self):
        state = TargetState(Target(max_hp=100, count=2, mortal=True))
        self.assertEqual(state.hit([100] * 2), 2)
        self.assertEqual(state.alive_count, 0)
        self.assertEqual(state.hit([100] * 2), 0)

    def test_not_mortal_never_defeats(self):
        state = TargetState(Target(max_hp=100, count=2))
        self.assertEqual(state.hit([1000] * 2), 0)
        self.assertEqual(state.alive_count, 2)

    def test_single_tag_main_target_full_others_38_percent(self):
        class Skill:
            max_targets = None
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(state.spread(10, Skill()), [10, 3.8, 3.8, 3.8, 3.8])

    def test_cross_table_is_chosen_by_the_targets_hit(self):
        # クロスは当たった体数の行（4体なら100%は1体だけ・残り47.5%）。基本は5体に当たるので、
        # かかし5体なら5体の行
        from game_data.skills.twin_striker_crimson import BurningCross
        cross = BurningCross()
        state = TargetState(Target(max_hp=100, count=4))
        self.assertEqual(state.single_falloff(cross, state.reach(cross)), (1, 1.9 / 4))
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(state.reach(cross), 5)
        self.assertEqual(state.single_falloff(cross, state.reach(cross)), (1, 1.9 / 5))

    def test_table_is_keyed_by_the_targets_hit(self):
        class Narrow:
            max_targets = 3
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(state.single_falloff(Narrow(), state.reach(Narrow())), (1, 1.9 / 3))

    def test_single_tag_is_1_9_over_the_targets_hit(self):
        # 実測: 2体 0.950・3体 0.633・4体 0.475・9体 0.211・10体以上 0.200
        class Skill:
            max_targets = None
        spread = lambda n: TargetState(Target(max_hp=100, count=n)).spread(1000, Skill())
        for n, rate in ((1, 1.0), (2, 0.95), (3, 0.6333), (4, 0.475), (9, 0.2111), (10, 0.2), (17, 0.2)):
            out = spread(n)
            self.assertEqual(len(out), n)
            self.assertEqual(out[0], 1000)
            for value in out[1:]:
                self.assertAlmostEqual(value, 1000 * rate, delta=0.1)

    def test_skill_can_override_the_single_tag_table(self):
        class Own:
            max_targets = None
            single_target_falloff = {2: (1, 0.5)}
        state = TargetState(Target(max_hp=100, count=2))
        self.assertEqual(state.spread(10, Own()), [10, 5])

    def test_reach_limits_the_targets_hit(self):
        class Narrow:
            max_targets = 3
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(len(state.spread(10, Narrow())), 3)

    def test_attack_limit_narrows_the_reach(self):
        # ヒットごとの上限（バーニングラッシュの1ヒット目は主対象だけ）
        from game_data.skills.skill import Attack

        class Wide:
            max_targets = None
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(state.spread(10, Wide(), Attack(ratio=1, fixed=0, max_targets=1)), [10])
        self.assertEqual(len(state.spread(10, Wide(), Attack(ratio=1, fixed=0))), 5)

    def test_area_tag_uses_the_reduction_table(self):
        class Area:
            target_tag = "area"
            max_targets = None
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(state.spread(100, Area()), [100 * 3 ** -0.3] * 5)

    def test_area_falloff_matches_the_measurements(self):
        # かかしの表（5体まで）と、同じ敵への続けてのヒットで体数が変わったときの比
        for n, rate in ((1, 1.0), (2, 1.0), (3, 1.0), (4, 0.812), (5, 0.718)):
            self.assertAlmostEqual(area_falloff(n), rate, delta=0.0015)
        for a, b, ratio in ((5, 6, 0.9173), (5, 7, 0.8579), (9, 10, 0.9607), (14, 15, 0.9763), (19, 20, 0.9830)):
            self.assertAlmostEqual(area_falloff(b) / area_falloff(a), ratio, delta=0.0002)

    def test_totals_never_drop_with_more_targets(self):
        for n in range(1, MAX_TARGETS):
            self.assertGreater((n + 1) * area_falloff(n + 1), n * area_falloff(n))
            self.assertGreaterEqual(1 + n * single_falloff_rate(n + 1) + 1e-9, 1 + (n - 1) * single_falloff_rate(n))
            self.assertAlmostEqual(extra_target_rate("area", n), area_falloff(n + 1) / area_falloff(n))


class MultiTargetDamageTest(unittest.TestCase):

    def test_single_target_is_unaffected_by_mortal_flag_until_death(self):
        # 倒れない大きなHPなら、mortal でも結果は同じ（1体の対象は従来と同じ値）
        huge = Target(max_hp=1e12, mortal=True)
        plain = Target(max_hp=1e12)
        run = lambda t: SCENARIO.run(seed=3, expected_damage=True, target=t).result.total_damage
        self.assertEqual(run(plain), run(huge))

    def test_mortal_target_dies_and_stops_taking_damage(self):
        # HP 2000万の敵は1分間で倒れ、倒れた後のダメージは入らない
        self.assertLess(total(1, mortal=True), total(1))
        self.assertLess(total(1, mortal=True), HP * 1.2)

    def test_total_scales_with_targets_and_reduction(self):
        base = total(1)
        # 単体タグは2体目以降が38%なので、体数が増えるほど合計は増えるが体数倍にはならない
        self.assertGreater(total(2), base * 1.2)
        self.assertGreater(total(5), total(2))
        # 5体は単体のスキルで1体100%・4体38%、範囲（ラッシュ・フレイムスピン）で全員71.9%なので、体数倍の8割にも届かない
        self.assertLess(total(5), base * 5 * 0.8)


class MultiTargetAbilityTest(unittest.TestCase):

    def _multi_flame_bonus(self, count, skill_type="mastery", max_targets=None):
        from types import SimpleNamespace
        from game_data.abilities.twin_striker_crimson import MultiFlameSlash
        target = None if count is None else TargetState(Target(max_hp=100, count=count))
        context = SimpleNamespace(
            battle_state=SimpleNamespace(target=target),
            skill=SimpleNamespace(skill_type=skill_type, max_targets=max_targets),
            attack=None,
            final_stat=SimpleNamespace(skill_dmg_bonus=0.0),
        )
        MultiFlameSlash().modify_final(context)
        return context.final_stat.skill_dmg_bonus

    def test_multi_flame_slash_is_ten_percent_per_target_hit(self):
        # 単体でも+10%（クロスの実測）
        self.assertAlmostEqual(self._multi_flame_bonus(None), 0.10)
        self.assertAlmostEqual(self._multi_flame_bonus(1), 0.10)
        self.assertAlmostEqual(self._multi_flame_bonus(4), 0.40)
        self.assertAlmostEqual(self._multi_flame_bonus(5), 0.50)
        # 数えるのは当たった体数（届く範囲まで）
        self.assertAlmostEqual(self._multi_flame_bonus(5, max_targets=4), 0.40)
        self.assertEqual(self._multi_flame_bonus(5, skill_type="special"), 0.0)

    def _x7_bonus(self, count, name="flame_spin"):
        from types import SimpleNamespace
        from game_data.factors.twin_striker import SixthSenseX7
        target = None if count is None else TargetState(Target(max_hp=100, count=count))
        context = SimpleNamespace(
            battle_state=SimpleNamespace(target=target),
            skill=SimpleNamespace(name=name, max_targets=None),
            attack=None,
            final_stat=SimpleNamespace(skill_dmg_bonus=0.0),
        )
        SixthSenseX7().modify_final(context)
        return context.final_stat.skill_dmg_bonus

    def test_sixth_sense_x7_adds_five_percent_per_extra_flame_spin_target(self):
        # 追加で命中した対象1体につき+5%（S4炎舞3分5体の実測）。1体・対象なしは0
        self.assertEqual(self._x7_bonus(None), 0.0)
        self.assertEqual(self._x7_bonus(1), 0.0)
        self.assertAlmostEqual(self._x7_bonus(2), 0.05)
        self.assertAlmostEqual(self._x7_bonus(5), 0.20)
        self.assertEqual(self._x7_bonus(5, name="burning_rush"), 0.0)


class DamageAmpPerTargetTest(unittest.TestCase):
    """極・ダメージ増強のスタックは、当たった敵ごとに抽選してその敵に付くデバフ（かかし5体の実測）。"""

    class _Result:
        def __init__(self, indices):
            self.target_indices = indices
            self.target_damages = None if indices is None else [1.0] * len(indices)

    def _simulator(self, **target):
        from engine.simulator import Simulator
        return Simulator(SCENARIO.build(), seed=1, target=Target(max_hp=HP, **target))

    def _stacks(self, simulator):
        from game_data.modules.power_cores import DamageAmpStack
        return {a.modifier.target: a.modifier.stacks for a in simulator.state.active_modifiers
                if isinstance(a.modifier, DamageAmpStack)}

    def _hit(self, simulator, indices, times):
        from model.damage_context import DamageContext
        module = next(m for m in simulator.character.modules if m.name == "kiwami_damage_amp")
        context = DamageContext(battle_state=simulator.state, character=simulator.character,
                                skill=simulator.character.skill("blaze_axe"), attack=None)
        for _ in range(times):
            module.on_hit(context, self._Result(indices), simulator)
        return module, context

    def test_each_enemy_rolls_on_its_own(self):
        simulator = self._simulator(count=5)
        self._hit(simulator, [0, 1, 2], 8)
        stacks = self._stacks(simulator)
        self.assertLessEqual(set(stacks), {0, 1, 2})        # 当たっていない敵には付かない
        self.assertGreater(len(set(stacks.values())), 1)    # 敵ごとに数が違う
        self._hit(simulator, [0, 1, 2], 100)
        self.assertEqual(self._stacks(simulator), {0: 4, 1: 4, 2: 4})

    def test_only_the_enemies_with_stacks_take_more(self):
        simulator = self._simulator(count=3)
        module, context = self._hit(simulator, [1], 100)
        bonuses = [0.0] * 3
        module.adjust_target_bonuses(context, bonuses, [0, 1, 2])
        self.assertEqual(bonuses[0], 0.0)
        self.assertAlmostEqual(bonuses[1], 4 * module.value("_stack_dmg"))
        self.assertEqual(bonuses[2], 0.0)

    def test_a_defeated_enemy_does_not_pass_its_stacks_on(self):
        simulator = self._simulator(count=2, mortal=True)
        rush = simulator.character.skill("burning_rush")
        base = simulator.final_stat(rush).dmg_bonus
        module, _ = self._hit(simulator, [0], 100)
        self.assertAlmostEqual(simulator.final_stat(rush).dmg_bonus - base, 4 * module.value("_stack_dmg"))
        simulator.state.target.hit([HP], [0])
        self.assertAlmostEqual(simulator.final_stat(rush).dmg_bonus, base)

    def test_one_dummy_keeps_a_single_stack(self):
        simulator = self._simulator()
        self._hit(simulator, None, 100)
        self.assertEqual(self._stacks(simulator), {None: 4})


class LuckyStrikeSpreadTest(unittest.TestCase):
    """幸運の一撃は当たった敵のすべてに減衰せずに入り、それ以外の部分だけが減衰する。"""

    def _hits(self, count):
        from engine import attack_resolver
        from game_data.jobs.twin_striker_formless import TWIN_STRIKER_FORMLESS  # noqa: F401
        from scenarios.twin_striker_formless import SCENARIO as FORMLESS
        hits = []
        original = attack_resolver.AttackResolver.resolve

        def resolve(resolver, simulator, skill, attack):
            result = original(resolver, simulator, skill, attack)
            if skill.name == "axe_spiral" and len(result.target_damages or ()) == count:
                hits.append(result)
            return result

        attack_resolver.AttackResolver.resolve = resolve
        try:
            FORMLESS.run(seed=1, target=Target(max_hp=HP, count=count, invulnerable_ratio=0.99))
        finally:
            attack_resolver.AttackResolver.resolve = original
        return hits

    def test_luck_damage_is_not_reduced_on_the_other_targets(self):
        hits = self._hits(5)
        lucky = [h for h in hits if h.lucky]
        self.assertTrue(lucky)
        self.assertTrue([h for h in hits if not h.lucky])
        for hit in hits:
            main, *others = hit.target_damages
            self.assertEqual(hit.luck_damage > 0, hit.lucky)
            # 内訳で分けて出す幸運の一撃は、当たった5体ぶんの合計（敵ごとの補正で少しずれる）
            self.assertAlmostEqual(hit.luck_total, 5 * hit.luck_damage, delta=0.12 * 5 * hit.luck_damage)
            for other in others:
                # 敵ごとのスタックの差（特殊攻撃など）で少しずれるので、幅を持たせる
                self.assertAlmostEqual(
                    other / ((main - hit.luck_damage) * 0.38 + hit.luck_damage), 1, delta=0.12)


if __name__ == "__main__":
    unittest.main()
