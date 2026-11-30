"""複数の敵（`Target.count`）と撃破（`Target.mortal`）の不変条件。

数値ではなく振る舞いを見る: 1体・対象なしは従来と同じ値、体数が増えると合計は増えるが
1体あたりは表（1〜3体100%・4体81.2%・5体71.8%）どおりに下がる、撃破は mortal のときだけ起きる、
多重炎斬は体数で伸び、霊火刈奪は撃破で霊火が増える。
"""

import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.battle.target import MULTI_TARGET_DAMAGE, Target, TargetState
from scenarios.twin_striker_crimson_oath import SCENARIO

HP = 20_000_000.0


def total(count, **kwargs):
    target = Target(max_hp=HP, count=count, **kwargs)
    return SCENARIO.run(seed=3, expected_damage=True, target=target).result.total_damage


class TargetModelTest(unittest.TestCase):

    def test_count_range_is_validated(self):
        for bad in (0, 6):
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
        self.assertEqual(state.single_falloff(cross, state.reach(cross)), (1, 0.475))
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(state.reach(cross), 5)
        self.assertEqual(state.single_falloff(cross, state.reach(cross)), (1, 0.38))

    def test_table_is_keyed_by_the_targets_hit(self):
        class Narrow:
            max_targets = 3
        state = TargetState(Target(max_hp=100, count=5))
        self.assertEqual(state.single_falloff(Narrow(), state.reach(Narrow())), (1, 0.633))

    def test_single_tag_follows_the_cross_table(self):
        # クロスの実測: 2体は両方100%、3体は1体100%・残り63.3%、4体は1体100%・残り47.5%
        class Skill:
            max_targets = None
        spread = lambda n: TargetState(Target(max_hp=100, count=n)).spread(1000, Skill())
        self.assertEqual(spread(2), [1000, 1000])
        self.assertEqual(spread(3), [1000, 633, 633])
        self.assertEqual(spread(4), [1000, 475, 475, 475])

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
        self.assertEqual(state.spread(100, Area()), [71.8] * 5)

    def test_table_matches_reference(self):
        self.assertEqual([MULTI_TARGET_DAMAGE[n] for n in (1, 2, 3, 4, 5)],
                         [1.0, 1.0, 1.0, 0.812, 0.718])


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
        # 5体は単体のスキルで1体100%・4体38%、範囲（ラッシュ・フレイムスピン）で全員71.8%なので、体数倍の8割にも届かない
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


if __name__ == "__main__":
    unittest.main()


class EruptionPerTargetTest(unittest.TestCase):
    """イラプションは発動元のヒットが当たった敵ごとに段数を抽選し、同じ段数の敵をまとめて発動する。"""

    def _eruptions(self, target, **kwargs):
        reaches = []
        original = TargetState.spread

        def spread(self, damage, skill, attack=None, tag=None):
            out = original(self, damage, skill, attack, tag)
            if skill.name == "eruption":
                reaches.append((len(skill.attacks), len(out)))
            return out

        TargetState.spread = spread
        try:
            SCENARIO.run(target=target, **kwargs)
        finally:
            TargetState.spread = original
        return reaches

    def test_sampled_rolls_each_target_separately(self):
        from scenarios.targets import FIVE_TARGETS_IDEAL
        reaches = self._eruptions(FIVE_TARGETS_IDEAL, seed=0)
        hit_counts = {hit for _, hit in reaches}
        # 5体まとめてではなく、同じ段数になった体数ずつ当たる
        self.assertTrue(hit_counts & {1, 2, 3, 4})
        # 段ごとの割合は敵1体あたり 20/10/5%（1回の戦闘でおおよそ）
        per_stage = {}
        for stages, hit in reaches:
            per_stage[stages] = per_stage.get(stages, 0) + hit / stages   # 1回の発動は段数ぶんのヒット
        self.assertGreater(per_stage.get(1, 0), per_stage.get(2, 0))
        self.assertGreater(per_stage.get(2, 0), per_stage.get(3, 0))

    def test_sampled_eruptions_hit_the_targets_that_rolled_them(self):
        # 抽選した敵に当たる（生きている先頭からではない）。1体だけのイラプションも先頭以外の敵に当たる
        from scenarios.targets import FIVE_TARGETS_IDEAL
        struck = []
        original = TargetState.spread

        def spread(self, damage, skill, attack=None, tag=None):
            out = original(self, damage, skill, attack, tag)
            if skill.name == "eruption":
                struck.append(tuple(self.struck_indices(skill, attack)))
            return out

        TargetState.spread = spread
        try:
            SCENARIO.run(target=FIVE_TARGETS_IDEAL, seed=0)
        finally:
            TargetState.spread = original
        singles = {indices[0] for indices in struck if len(indices) == 1}
        self.assertEqual(singles, {0, 1, 2, 3, 4})
        self.assertTrue(all(len(set(indices)) == len(indices) for indices in struck))

    def test_expected_mode_hits_the_targets_the_source_hit(self):
        # ラッシュの発動の1ヒット目は主対象だけなので、そこから出るイラプションも1体
        from scenarios.targets import FIVE_TARGETS_IDEAL
        reaches = self._eruptions(FIVE_TARGETS_IDEAL, seed=0, expected_damage=True)
        self.assertEqual({hit for _, hit in reaches}, {1, 5})


class CrimsonGaugeFromPrimaryTest(unittest.TestCase):
    """炎舞ゲージになるのは各ヒットの主対象へのダメージだけ（イラプションは敵ごとのヒットなので全員分）。"""

    def _gained(self, skill_name, separate, target_damages):
        from engine.events.event import AttackResult
        from game_data.job_passives.twin_striker_crimson import CrimsonGaugeConversion

        class Stat:
            def crimson_gauge_conversion(self):
                return 0.2

        class Skill:
            name = skill_name
            separate_target_hits = separate

        class Context:
            skill = Skill()
            final_stat = Stat()

        gained = []

        class Simulator:
            # 熱き戦意でない・ゲージのリソースがまだ無い（満タンとはみなさない）
            state = type("State", (), {"resources": {}})()

            def gain_resource(self, name, amount, source=None):
                gained.append(amount)

        result = AttackResult(time=0, skill=Skill(), attack=None, damage=sum(target_damages),
                              critical=False, lucky=False, target_damages=target_damages)
        CrimsonGaugeConversion().on_hit(Context(), result, Simulator())
        return gained[0]

    def test_area_hit_converts_only_the_main_target(self):
        self.assertAlmostEqual(self._gained("lava_impact", False, [1000, 380, 380, 380, 380]), 200)

    def test_eruption_converts_every_target(self):
        self.assertAlmostEqual(self._gained("eruption", True, [500, 500, 500]), 300)


class SpecialHitStackPerTargetTest(unittest.TestCase):
    """特殊攻撃のスタックは当たった敵にだけ付くデバフ。付いていない敵のダメージはその分だけ低い。"""

    def test_only_targets_hit_by_the_special_get_the_bonus(self):
        from engine.results.simulation_result import SimulationResult
        from scenarios.targets import FIVE_TARGETS_IDEAL

        seen = []
        original = SimulationResult.record

        def record(self, combat):
            if combat.skill.name == "lava_impact" and combat.target_damages:
                seen.append(list(combat.target_damages))
            return original(self, combat)

        SimulationResult.record = record
        try:
            SCENARIO.run(seed=0, expected_damage=True, target=FIVE_TARGETS_IDEAL)
        finally:
            SimulationResult.record = original
        # ブレイズアクスは3体まで: 主対象と2体目・3体目に付き、4体目・5体目には付かない回がある
        uneven = [d for d in seen if len(d) == 5 and abs(d[1] - d[3]) > 1e-6]
        self.assertTrue(uneven)
        for d in uneven:
            self.assertAlmostEqual(d[1], d[2])
            self.assertAlmostEqual(d[3], d[4])
            self.assertGreater(d[1], d[3])
            self.assertLess(d[1] / d[3], 1.10)   # 上限3スタック×5%（HP10%の強化込み）を汎用の区分 約2 に足した比まで
