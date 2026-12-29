"""味方から受けるバフ（`src/ResoSim/game_data/allies.py`）の不変条件。

数値の正しさではなく、データに依らず成り立つ性質を見る: 名前（と引数つきの名前）で組めること、
ずっと効く分が素のステータスにそのまま足されること、味方の行動の予定どおりに時限のバフが
付くこと、どの味方のバフも戦闘でエラーなく動き、期待値モードが seed に依存せず、
戦闘時間を決めなくても終わること、最適化の候補に条件として付いて回ること。
"""

import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.actions import SkillAction, WaitAction
from engine.rotation.rotation import Rotation
from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.allies import (
    ALLY_REGISTRY, BattleCondition, BeatPerformerFinale, BeatPerformerResonance, make_ally,
)
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from model.damage_context import NO_SKILL, DamageContext
from scenarios.base_stat import BASE_STAT


CRIMSON_MASTERY = ("burning_rush", "lava_impact", "burning_cross", "ignition")


def crimson_character(*allies):
    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    ).stat(BASE_STAT)
    for name in CRIMSON_MASTERY:
        builder.skill(name)
    for ally in allies:
        builder.ally(ally)
    return builder.build()


def crimson_rotation():
    actions = []
    for _ in range(4):
        actions += [
            SkillAction("ignition"), SkillAction("lava_impact"), SkillAction("burning_cross"),
            SkillAction("blaze_axe"), SkillAction("lava_impact"),
        ]
    return Rotation(actions)


def run(character, rotation, seed=0, expected_damage=True, until=30):
    simulator = Simulator(character, seed=seed, expected_damage=expected_damage)
    simulator.execute_action(rotation)
    simulator.run(until=until)
    return simulator


def active_types(simulator):
    return {type(a.modifier) for a in simulator.state.active_modifiers}


class AllyRegistryTest(unittest.TestCase):

    def test_every_ally_has_a_unique_name_and_display_name(self):
        names = [cls.name for cls in ALLY_REGISTRY]
        self.assertEqual(len(names), len(set(names)))
        for cls in ALLY_REGISTRY:
            self.assertTrue(cls.name)
            self.assertTrue(cls.display_name)

    def test_spec_string_round_trips(self):
        ally = make_ally("beat_performer_resonance:intellect=8000:encore_interval=45")
        self.assertEqual(ally.intellect, 8000)
        self.assertEqual(ally.encore_interval, 45)
        self.assertEqual(ally.passionate_interval, BeatPerformerResonance.PARAMS["passionate_interval"][0])
        again = make_ally(ally.spec)
        self.assertEqual(again.params, ally.params)

    def test_unknown_name_or_parameter_is_rejected(self):
        with self.assertRaises(ValueError):
            make_ally("no_such_ally")
        with self.assertRaises(ValueError):
            make_ally("verdant_oracle:intellect=1")
        with self.assertRaises(ValueError):
            make_ally("beat_performer_resonance:intellect")

    def test_the_same_ally_twice_is_rejected(self):
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        ).ally("verdant_oracle")
        with self.assertRaises(ValueError):
            builder.ally("verdant_oracle")


class ConstantAllyTest(unittest.TestCase):
    """ずっと効く分は、戦闘開始時のステータス（最大HPを含む）にそのまま入る。"""

    def stats(self, *allies):
        simulator = Simulator(crimson_character(*allies))
        return simulator.final_stat(), simulator.state.resources.get("hp").maximum

    def test_verdant_oracle_adds_its_rates_and_stats(self):
        base, base_hp = self.stats()
        for name, rate in (("verdant_oracle", 0.015), ("verdant_oracle_forest", 0.03)):
            with self.subTest(name=name):
                stat, hp = self.stats(name)
                self.assertAlmostEqual(stat.crit - base.crit, rate)
                self.assertAlmostEqual(stat.luck - base.luck, rate)
                self.assertAlmostEqual(stat.versatility - base.versatility, rate)
                self.assertAlmostEqual(stat.mastery - base.mastery, rate)
                # ファストは率へ直接入る分に加えて、敏捷→ファストの変換の分も増える
                self.assertGreater(stat.fast - base.fast, rate)
                self.assertGreater(stat.atk, base.atk)          # 筋力
                self.assertGreater(hp, base_hp)                 # 耐久力

    def test_forest_type_is_stronger(self):
        weak, _ = self.stats("verdant_oracle")
        strong, _ = self.stats("verdant_oracle_forest")
        self.assertGreater(strong.atk, weak.atk)

    def test_infinite_thought_raises_max_hp_and_mastery(self):
        base, base_hp = self.stats()
        stat, hp = self.stats("infinite_thought")
        self.assertAlmostEqual(stat.mastery - base.mastery, 0.04)
        self.assertGreater(hp, base_hp * 1.059)

    def test_beat_performer_adds_to_the_job_main_stat(self):
        base, _ = self.stats()
        stat, _ = self.stats("beat_performer_resonance:intellect=10000:encore_interval=0")
        self.assertGreater(stat.atk, base.atk)


class KiwamiLuckCritAllyTest(unittest.TestCase):
    """味方のモジュール「極・幸運会心」: 効果 Lv5/Lv6 でパーティへの会心・幸運の一撃ダメージ（自身の値の半分）。"""

    def stats(self, *allies):
        return Simulator(crimson_character(*allies)).final_stat()

    def test_adds_half_of_the_own_values(self):
        base = self.stats()
        for spec, crit, luck in (
            ("kiwami_luck_crit", 0.052, 0.034),
            ("kiwami_luck_crit:level=5", 0.031, 0.02),
            ("kiwami_luck_crit:level=4", 0.0, 0.0),
        ):
            with self.subTest(spec=spec):
                stat = self.stats(spec)
                self.assertAlmostEqual(stat.dmg_crit - base.dmg_crit, crit)
                self.assertAlmostEqual(stat.dmg_luck - base.dmg_luck, luck)

    def test_does_not_stack_with_own_module(self):
        """同時に複数は有効にならない: 自分のモジュールと項目ごとに強い方だけが効く。"""
        def stats(link_level, *allies):
            builder = CharacterBuilder(
                job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
                ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
            ).stat(BASE_STAT).module("kiwami_luck_crit", link_level)
            for name in CRIMSON_MASTERY:
                builder.skill(name)
            for ally in allies:
                builder.ally(ally)
            return Simulator(builder.build()).final_stat()

        # 自分が Lv5（自身 +6.2%/+4%）なら、味方の Lv6（+5.2%/+3.4%）は効かない
        own = stats(16)
        both = stats(16, "kiwami_luck_crit")
        self.assertAlmostEqual(both.dmg_crit, own.dmg_crit)
        self.assertAlmostEqual(both.dmg_luck, own.dmg_luck)
        # 自分が Lv4（パーティの効果なし）なら、味方の分がそのまま効く
        own = stats(12)
        both = stats(12, "kiwami_luck_crit")
        self.assertAlmostEqual(both.dmg_crit - own.dmg_crit, 0.052)
        self.assertAlmostEqual(both.dmg_luck - own.dmg_luck, 0.034)


class TimedAllyTest(unittest.TestCase):
    """味方の行動の予定どおりに時限のバフが付く。"""

    def at(self, ally, time):
        # 味方は自分の戦闘が続いている間だけ動くので、待つだけの長いローテーションで見る
        idle = Rotation([WaitAction(1.0) for _ in range(80)])
        return run(crimson_character(ally), idle, until=time)

    def test_rage_passionate_spreads_evenly(self):
        ally = make_ally("beat_performer_resonance")
        # 10秒ごとに使って1分間に5回 → 6回のうち5回
        self.assertEqual(sum(ally.is_rage(i) for i in range(6)), 5)
        self.assertEqual(sum(ally.is_rage(i) for i in range(60)), 50)
        never = make_ally("beat_performer_resonance:rage_per_minute=0")
        self.assertFalse(any(never.is_rage(i) for i in range(60)))

    def test_passionate_doubles_after_its_chant(self):
        spec = "beat_performer_resonance:rage_per_minute=0:encore_interval=0"
        double = BeatPerformerResonance.ResonanceDouble
        self.assertNotIn(double, active_types(self.at(spec, 2.0)))
        self.assertIn(double, active_types(self.at(spec, 2.2)))
        # 次の詠唱の完了（12.1秒）で付け直すので、間が空かない
        self.assertIn(double, active_types(self.at(spec, 12.05)))
        self.assertIn(double, active_types(self.at(spec, 13.0)))

    def test_rage_passionate_doubles_from_its_chant_and_extends(self):
        spec = "beat_performer_resonance:rage_per_minute=6:encore_interval=0:passionate_interval=30"
        double = BeatPerformerResonance.ResonanceDouble
        self.assertIn(double, active_types(self.at(spec, 0.5)))
        # 10秒 + 詠唱中の延長（0.2秒ごとに+0.4秒 × 10回）= 14秒
        self.assertIn(double, active_types(self.at(spec, 13.9)))
        self.assertNotIn(double, active_types(self.at(spec, 14.1)))

    def test_encore_overload_lasts_fifteen_seconds(self):
        spec = "beat_performer_resonance:encore_interval=40"
        overload = BeatPerformerResonance.ResonanceOverload
        self.assertIn(overload, active_types(self.at(spec, 14.9)))
        self.assertNotIn(overload, active_types(self.at(spec, 15.1)))
        self.assertIn(overload, active_types(self.at(spec, 40.1)))

    def test_late_chant_doubles_after_the_ultimate(self):
        ally = make_ally("infinite_thought_late_chant:ultimate_interval=20:ultimate_start=5")
        double = type(ally).LateChantDouble
        self.assertNotIn(double, active_types(self.at(ally, 4.9)))
        self.assertIn(double, active_types(self.at(ally, 14.9)))
        self.assertNotIn(double, active_types(self.at(ally, 15.1)))
        self.assertIn(double, active_types(self.at(ally, 25.1)))


class BeatPerformerFinaleTest(unittest.TestCase):
    """狂音型の終幕指令（S4）: アンコールの後10秒間、メインステータス+知力の10%。響奏型が優先。"""

    def s4_character(self, *allies):
        from game_data.ability_patterns.twin_striker_crimson import (
            TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        )
        from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
        from game_data.factors.factor_build import FactorBuild
        from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        ).stat(BASE_STAT)
        builder.apply_factor_build(FactorBuild(pattern=NO_PSYCHOSCOPE, selections=()))
        for name in CRIMSON_MASTERY:
            builder.skill(name)
        for ally in allies:
            builder.ally(ally)
        return builder.build()

    def at(self, character, time):
        idle = Rotation([WaitAction(1.0) for _ in range(80)])
        return run(character, idle, until=time)

    def finale(self, simulator):
        return [a.modifier for a in simulator.state.active_modifiers
                if isinstance(a.modifier, BeatPerformerFinale.FinaleBuff)]

    def test_lasts_ten_seconds_after_each_encore(self):
        character = self.s4_character("beat_performer_finale:intellect=8000:encore_interval=40")
        buffs = self.finale(self.at(character, 9.9))
        self.assertEqual([b.amount for b in buffs], [800.0])
        self.assertEqual(self.finale(self.at(character, 10.1)), [])
        self.assertEqual(len(self.finale(self.at(character, 40.1))), 1)

    def test_extension_is_half_strength(self):
        character = self.s4_character(
            "beat_performer_finale:intellect=8000:encore_interval=40:extension=3")
        self.assertEqual([b.amount for b in self.finale(self.at(character, 12.0))], [400.0])
        self.assertEqual(self.finale(self.at(character, 13.1)), [])

    def test_resonance_takes_priority(self):
        character = self.s4_character("beat_performer_finale", "beat_performer_resonance")
        self.assertEqual(self.finale(self.at(character, 5.0)), [])

    def test_adds_to_the_main_stat(self):
        from model.damage_context import NO_SKILL, DamageContext
        from engine.stat_calculator import StatCalculator

        def strength(simulator):
            context = DamageContext(battle_state=simulator.state, character=simulator.character,
                                    skill=NO_SKILL)
            StatCalculator().build(context)
            return context.working_stat.strength

        with_buff = strength(self.at(self.s4_character("beat_performer_finale:intellect=8000"), 5.0))
        without = strength(self.at(self.s4_character(), 5.0))
        self.assertAlmostEqual(with_buff - without, 800.0)


class AllyImagineTest(unittest.TestCase):
    """味方が使うイマジンは、そのイマジンのアクティブの効果を自分に付ける。"""

    def idle(self, character, until):
        rotation = Rotation([WaitAction(1.0) for _ in range(200)])
        return run(character, rotation, until=until)

    def test_buff_is_given_every_recast(self):
        from game_data.imagines.gold import Tina
        simulator = self.idle(crimson_character("imagine_tina"), 19.9)
        self.assertIn(Tina.Buff, active_types(simulator))
        self.assertNotIn(Tina.Buff, active_types(self.idle(crimson_character("imagine_tina"), 20.1)))
        # 5凸のリキャストは100秒
        self.assertIn(Tina.Buff, active_types(self.idle(crimson_character("imagine_tina"), 100.1)))
        # 0凸なら150秒
        self.assertNotIn(Tina.Buff, active_types(
            self.idle(crimson_character("imagine_tina:refine=0"), 100.1)))

    def test_ally_gets_half_of_venomine_nest(self):
        base = Simulator(crimson_character())
        with_ally = Simulator(crimson_character("imagine_venomine_nest"))
        diff = with_ally.final_stat().dmg_bonus - base.final_stat().dmg_bonus
        self.assertAlmostEqual(diff, 0.08 * 2 * 0.5)   # 5凸で8%×2、味方はその半分

    def test_ally_gets_a_third_of_foreign_bandit_chief(self):
        base = Simulator(crimson_character())
        with_ally = Simulator(crimson_character("imagine_foreign_bandit_chief"))
        # 5凸で自身30%・PT10%。物理のジョブなので攻撃力+%は atk_up
        def atk_up(simulator):
            context = DamageContext(
                battle_state=simulator.state, character=simulator.character, skill=NO_SKILL, attack=None,
            )
            StatCalculator().build_working(context)
            return context.working_stat.atk_up

        self.assertAlmostEqual(atk_up(with_ally) - atk_up(base), 0.10)

    def test_ally_gets_clock_gazer_divided_by_its_self_multiplier(self):
        base = Simulator(crimson_character())
        with_ally = Simulator(crimson_character("imagine_clock_gazer"))
        diff = with_ally.final_stat().general_attack_speed - base.final_stat().general_attack_speed
        self.assertAlmostEqual(diff, 0.06)   # 5凸で 3%×2×2.5（自身）、PTは 2.5 で割った 6%

    def test_weaker_party_share_does_not_replace_own_buff(self):
        from game_data.imagines.gold import ForeignBanditChief
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        ).stat(BASE_STAT)
        builder.skill("foreign_bandit_chief")
        builder.skill("burning_rush")
        builder.ally("imagine_foreign_bandit_chief:start=5")

        def buffs(until):
            rotation = Rotation([SkillAction("foreign_bandit_chief")] + [WaitAction(1.0) for _ in range(80)])
            simulator = run(builder.build(), rotation, until=until)
            own = simulator.character.skill("foreign_bandit_chief")
            found = [a.modifier for a in simulator.state.active_modifiers
                     if isinstance(a.modifier, ForeignBanditChief.Buff)]
            return found, own.effect_active(simulator.state)

        # 0秒に自分で使った効果（15秒）の間に味方が使っても、強い自分の効果のまま
        found, active = buffs(10)
        self.assertEqual([b.strength for b in found], [1.0])
        self.assertTrue(active)
        # 自分の効果が切れた15秒から、味方の分が残りの時間（5秒→20秒まで）だけ付く
        found, active = buffs(17)
        self.assertEqual([round(b.strength, 6) for b in found], [round(1 / 3, 6)])
        self.assertTrue(found[0].party_share)
        self.assertFalse(active)   # 味方の分は自分のイマジンの効果として数えない
        found, _ = buffs(20.5)
        self.assertEqual(found, [])

    def test_lockout_is_shared_with_own_use(self):
        from game_data.imagines.gold import Gatogriff
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        ).stat(BASE_STAT)
        builder.skill("gatogriff")
        builder.skill("burning_rush")
        builder.ally("imagine_gatogriff")
        # 味方が0秒に使ったので、20秒に自分で使っても60秒までは効果を受けない
        rotation = Rotation([WaitAction(20.0), SkillAction("gatogriff")]
                            + [WaitAction(1.0) for _ in range(80)])
        simulator = run(builder.build(), rotation, until=21)
        self.assertNotIn(Gatogriff.Buff, active_types(simulator))
        # 使用そのものは受理されている（リキャストに入っている）
        self.assertGreater(simulator.state.recasts.remaining(simulator.character.skill("gatogriff"), 21), 0)

    def test_raging_gold_strikes_with_own_attacks(self):
        simulator = run(crimson_character("imagine_raging_gold"), crimson_rotation())
        self.assertGreater(simulator.result.skill_damage.get("raging_gold_lightning", 0), 0)

    def test_raging_gold_does_not_strike_twice_when_also_equipped(self):
        def character(*allies):
            builder = CharacterBuilder(
                job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
                ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
            ).stat(BASE_STAT)
            builder.skill("raging_gold")
            for name in CRIMSON_MASTERY:
                builder.skill(name)
            for ally in allies:
                builder.ally(ally)
            return builder.build()

        def rotation():
            steps = crimson_rotation()
            return Rotation([SkillAction("raging_gold")] + steps.actions, steps.cycle)

        alone = run(character(), rotation()).result.skill_count["raging_gold_lightning"]
        both = run(character("imagine_raging_gold"), rotation()).result.skill_count["raging_gold_lightning"]
        self.assertEqual(alone, both)


class EveryAllyRunsTest(unittest.TestCase):

    def test_every_ally(self):
        for cls in ALLY_REGISTRY:
            with self.subTest(ally=cls.name):
                totals = {
                    run(crimson_character(cls.name), crimson_rotation(), seed=seed).result.total_damage
                    for seed in (0, 1)
                }
                self.assertEqual(len(totals), 1)
                base = run(crimson_character(), crimson_rotation()).result.total_damage
                # 戦闘の状況（被弾・回復。BattleCondition）はステータスを足さないので、効く効果が無ければ変わらない。
                # ティナ（リキャスト速度だけ）は、このローテーションがリキャストを待たない（霊火で止まる）ので変わらない
                if not issubclass(cls, BattleCondition) and cls.name != "imagine_tina":
                    self.assertGreater(totals.pop(), base)
                else:
                    self.assertGreaterEqual(totals.pop(), base)

    def test_battle_ends_without_a_time_limit(self):
        character = crimson_character(*(cls.name for cls in ALLY_REGISTRY if cls.name not in (
            "infinite_thought", "verdant_oracle")))
        simulator = run(character, crimson_rotation(), until=None)
        self.assertTrue(simulator.events.empty())


class AllyOptimizerTest(unittest.TestCase):

    def test_allies_are_a_condition_carried_by_every_candidate(self):
        from optimizer.presets import PRESETS
        from optimizer.spec import build_character

        start = PRESETS["s4_twin_striker_crimson_320_3min"].start.with_(
            allies=("verdant_oracle_forest", "beat_performer_resonance:intellect=8000"),
        )
        hash(start)
        candidate = start.with_(consumables=("fried_tsumire_g2", "blaze_lizard_spray_g3"))
        self.assertEqual(candidate.allies, start.allies)
        character = build_character(candidate)
        self.assertEqual(
            [a.name for a in character.allies],
            ["verdant_oracle_forest", "beat_performer_resonance"],
        )
        self.assertEqual(character.allies[1].intellect, 8000)


if __name__ == "__main__":
    unittest.main()
