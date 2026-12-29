"""シーズン4の祈願心相晶・幻影因子・映痕・祈り強度（`src/ResoSim/game_data/factor_patterns/` ほか）の不変条件。

数値はどれも先行版の情報による仮なので、数値の転記ではなく性質を見る: 一覧の名前とノードの id が一意なこと、
心相晶の骨格どおりの枠（全5枠）、**全投影・全分岐の組み合わせが S4 の炎舞で組めて戦闘でエラーなく動き、
戦闘時間を決めなくても終わり、期待値モードが seed に依存しない**こと、それぞれの仕組みの振る舞い。
"""

import dataclasses
import unittest
from types import SimpleNamespace

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.actions import SkillAction, WaitAction
from engine.battle.target import Target
from engine.damage_calculator import DamageCalculator
from engine.rotation.rotation import Rotation
from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from game_data.abilities.twin_striker_crimson import (
    ERUPTION_STAGE_CHANCES, FlameFlash, RagingFlameEdge1Stack, eruption_stage_chances,
)
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.battle_helpers import factor_product
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns import battle_will, dream_arrow_rain, illusion_collapse, merit_marks
from game_data.factor_patterns.illusion_collapse import ILLUSION_COLLAPSE
from game_data.factor_patterns.merit_marks import MERIT_MARKS, mark_stacks
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE, FACTOR_PATTERN_REGISTRY
from game_data.factors.factor_build import FactorBuild
from game_data.factors.factor_type import FactorType
from game_data.imprints.imprint import IMPRINT_EFFECTS, Imprint
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.modules.power_cores import HpWaveStack
from game_data.seasons.s4 import SEASON_4
from game_data.skills.twin_striker_common import AxeSpiral, BurningGear
from game_data.skills.twin_striker_crimson import Eruption, FinalStrike, Ignition
from model.damage_context import DamageContext
from scenarios.base_stat import BASE_STAT


PSYCHOSCOPES = tuple(p for p in FACTOR_PATTERN_REGISTRY if p is not NO_PSYCHOSCOPE)
MASTERY = ("burning_rush", "lava_impact", "burning_cross", "ignition")
# 祈り強度・防御力・最大HPに比例する固定ダメージが0にならないように
STAT = dataclasses.replace(BASE_STAT, season_strength=1000, defense=5000)
# 会心の数で発動する効果（炎舞一閃の最後の一撃）まで短い戦闘で出るように、会心を高くしたもの
HIGH_CRIT_STAT = dataclasses.replace(STAT, crit_raw=1_000_000)


def crimson(pattern=None, selections=None, factors=(), imprints=(), stat=STAT,
            skills=MASTERY):
    """S4 の炎舞。`pattern` を省くと、因子を着けるときは累功の刻傷（全部0の選択で
    第六感2・特異点1・恒常性1・クラス防御1）、着けないときは心相儀なし。"""
    if pattern is None:
        pattern = MERIT_MARKS if factors else NO_PSYCHOSCOPE
    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON, pattern=pattern,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    ).stat(stat)
    if selections is None:
        selections = (0,) * len(pattern.branches)
    builder.apply_factor_build(FactorBuild(pattern=pattern, selections=tuple(selections)))
    for name in skills:
        builder.skill(name)
    for name in factors:
        builder.equip_factor(name)
    for spec in imprints:
        builder.imprint(spec)
    return builder.build()


def rotation(cycles=3):
    actions = []
    for _ in range(cycles):
        actions += [
            SkillAction("ignition"), SkillAction("lava_impact"), SkillAction("burning_cross"),
            SkillAction("blaze_axe"), SkillAction("blazing_swing", delay=1.2),
            SkillAction("blazing_swing", delay=1.2), SkillAction("blaze_axe", delay=1.2),
            SkillAction("vortex_impact"), SkillAction("burning_rush"), WaitAction(2.0),
        ]
    return Rotation(actions)


def run(character, seed=0, expected_damage=True, until=None, target=None):
    simulator = Simulator(character, seed=seed, expected_damage=expected_damage, target=target)
    simulator.execute_action(rotation())
    simulator.run(until=until)
    return simulator


def capacities(pattern, selections):
    totals = {}
    nodes = [b.option(c) for b, c in zip(pattern.branches, selections)] + list(pattern.nodes)
    for node in nodes:
        for capacity in node.capacities:
            totals[capacity.factor_type] = totals.get(capacity.factor_type, 0) + capacity.amount
    return totals


class RegistryTest(unittest.TestCase):

    def test_eight_psychoscopes_with_unique_ids(self):
        ids = [p.id for p in FACTOR_PATTERN_REGISTRY]
        self.assertEqual(len(PSYCHOSCOPES), 8)
        self.assertEqual(len(ids), len(set(ids)))
        for pattern in FACTOR_PATTERN_REGISTRY:
            self.assertIs(SEASON_4.factor_pattern(pattern.id), pattern)

    def test_node_ids_are_unique_within_a_psychoscope(self):
        for pattern in PSYCHOSCOPES:
            ids = [n.id for b in pattern.branches for n in b.options]
            ids += [n.id for n in pattern.nodes]
            with self.subTest(pattern=pattern.id):
                self.assertEqual(len(ids), len(set(ids)))

    def test_branches_have_two_to_four_options(self):
        for pattern in PSYCHOSCOPES:
            for branch in pattern.branches:
                with self.subTest(pattern=pattern.id, branch=branch.id):
                    self.assertIn(len(branch.options), (2, 3, 4))


class CapacityTest(unittest.TestCase):
    """全5枠（第六感2〜3・特異点0〜1・恒常性1・クラス防御1）。"""

    def test_every_selection_gives_the_spec_skeleton(self):
        for pattern in PSYCHOSCOPES:
            for selections in pattern.selection_space():
                caps = capacities(pattern, selections)
                with self.subTest(pattern=pattern.id, selections=selections):
                    self.assertEqual(sum(caps.values()), 5)
                    self.assertEqual(caps.get(FactorType.STASIS), 1)
                    self.assertEqual(caps.get(FactorType.JOB_STASIS), 1)
                    self.assertIn(caps.get(FactorType.JOB), (2, 3))
                    self.assertEqual(
                        caps.get(FactorType.JOB) + caps.get(FactorType.SINGULARITY, 0), 3,
                    )


class EveryCombinationRunsTest(unittest.TestCase):

    def test_every_selection_builds_and_finishes(self):
        for pattern in PSYCHOSCOPES:
            for selections in pattern.selection_space():
                with self.subTest(pattern=pattern.id, selections=selections):
                    sim = run(crimson(pattern, selections))
                    self.assertGreater(sim.result.total_damage, 0)

    def test_expected_mode_is_seed_independent(self):
        for pattern in PSYCHOSCOPES:
            space = list(pattern.selection_space())
            for selections in (space[0], space[-1]):
                with self.subTest(pattern=pattern.id, selections=selections):
                    character = crimson(pattern, selections)
                    values = {run(character, seed=s).result.total_damage for s in range(3)}
                    self.assertEqual(len(values), 1)

    def test_sampled_mode_runs(self):
        for pattern in PSYCHOSCOPES:
            with self.subTest(pattern=pattern.id):
                sim = run(crimson(pattern), seed=1, expected_damage=False)
                self.assertGreater(sim.result.total_damage, 0)


class SeasonStrengthTest(unittest.TestCase):

    def _impact_damage(self, stat):
        sim = run(crimson(ILLUSION_COLLAPSE, stat=stat))
        return sim.result.skill_damage.get("illusion_impact", 0.0)

    def test_illusion_impact_scales_with_season_strength(self):
        low = self._impact_damage(dataclasses.replace(STAT, season_strength=1000))
        high = self._impact_damage(dataclasses.replace(STAT, season_strength=2000))
        self.assertGreater(low, 0)
        self.assertAlmostEqual(high / low, 2.0, places=6)

    def _multiplier(self, enemy, own=1000, ignore=0.0, past_season=False):
        """対象との祈り強度の差による倍率（ダメージは炎舞ゲージを通して経過を変えるので、合計の比ではなく直接見る）。"""
        target = Target(max_hp=1e12, season_strength=enemy, past_season=past_season)
        sim = Simulator(crimson(), target=target)

        class Stat:
            season_strength = own
            season_defense_ignore = ignore

        class Context:
            battle_state = sim.state

        return DamageCalculator()._season_strength_multiplier(Stat(), Context())

    def test_strength_difference(self):
        """上回ると 1 + 超過÷3000（上限1.2）、不足1〜75 で −0.3%/1、76〜150 で −0.4%/1、151以上で 0.1。"""
        cases = (
            (None, 1.0),       # 対象が祈り強度を持たない（測定用のかかし）
            (1000, 1.0),
            (850, 1.05),       # 150上回る
            (700, 1.10),
            (0, 1.20),         # 上限
            (1075, 0.775),     # 75不足
            (1100, 0.60),      # 100不足
            (1150, 0.40),
            (1151, 0.10),      # 151以上は0.1
        )
        for enemy, expected in cases:
            with self.subTest(enemy=enemy):
                self.assertAlmostEqual(self._multiplier(enemy), expected)

    def test_season_defense_coefficient(self):
        """祈願防御係数 1 − D÷(D+5000)、D = 2142 − 祈願防御無視。"""
        from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON

        class Stat:
            season_defense_ignore = 0.0

        calculator = DamageCalculator()
        self.assertAlmostEqual(
            calculator._season_defense_multiplier(Stat(), TWIN_STRIKER_CRIMSON),
            1 - 2142 / 7142,
        )
        Stat.season_defense_ignore = 100
        self.assertAlmostEqual(
            calculator._season_defense_multiplier(Stat(), TWIN_STRIKER_CRIMSON),
            1 - 2042 / 7042,
        )

    def test_measurement_dummy_has_no_season_defense(self):
        """測定用のかかし（`Target.season_defense=False`）には祈願防御係数を掛けない。敵・対象なしには掛ける。"""
        from engine.battle.target import TargetState
        from scenarios.targets import FIVE_DUMMIES
        from scenarios.targets import MEASURED_TARGET

        class Stat:
            season_defense_ignore = 0.0

        def context(target):
            battle_state = type("State", (), {"target": None if target is None else TargetState(target)})()
            return type("Context", (), {"battle_state": battle_state})()

        calculator = DamageCalculator()
        coefficient = 1 - 2142 / 7142
        for target, expected in (
            (MEASURED_TARGET, 1.0), (FIVE_DUMMIES, 1.0),
            (Target(max_hp=1e9, season_strength=1000), coefficient), (None, coefficient),
        ):
            with self.subTest(target=target):
                self.assertAlmostEqual(
                    calculator._season_defense_multiplier(Stat(), TWIN_STRIKER_CRIMSON, context(target)), expected)

    def test_past_season_enemy_doubles_damage(self):
        self.assertAlmostEqual(self._multiplier(None, past_season=True), 2.0)
        self.assertAlmostEqual(self._multiplier(0, past_season=True), 2.0 * 1.2)

    def test_s4_conversion_formulas(self):
        conversion = SEASON_4.stat_conversion
        self.assertEqual(conversion.agility_to_fast, 2.3)
        self.assertAlmostEqual(conversion.element_rate(18000), 0.5)
        self.assertAlmostEqual(conversion.amp_rate(18000), 0.5)

    def test_no_target_means_no_change(self):
        sim = Simulator(crimson())

        class Context:
            battle_state = sim.state

        self.assertEqual(DamageCalculator()._season_strength_multiplier(None, Context()), 1.0)


class RefinementNodeTest(unittest.TestCase):

    def test_every_psychoscope_raises_refinement_by_15_percent(self):
        stat = dataclasses.replace(STAT, atk_refinement=1000)
        from engine.stat_calculator import StatCalculator
        from engine.battle.battle_state import BattleState
        from model.damage_context import NO_SKILL, DamageContext

        def refinement(character):
            state = BattleState.from_character(character)
            context = DamageContext(character=character, battle_state=state, skill=NO_SKILL,
                                    attack=None)
            StatCalculator().build(context)
            return context.final_stat.atk_refinement

        self.assertAlmostEqual(refinement(crimson(MERIT_MARKS, stat=stat)), 1150)
        self.assertAlmostEqual(refinement(crimson(stat=stat)), 1000)


class MeritMarksTest(unittest.TestCase):

    def test_stacks_follow_time_and_vanish_at_360_seconds(self):
        # 分岐の並びは A・B・D・C。B は 配置(0)・力溜め(1)・疾風(2)
        deploy = crimson(MERIT_MARKS, (0, 0, 0, 0))
        accumulate = crimson(MERIT_MARKS, (0, 1, 0, 0))
        gust = crimson(MERIT_MARKS, (0, 2, 0, 0))
        self.assertEqual(mark_stacks(deploy, 0), merit_marks.Deploy.INITIAL)
        self.assertEqual(mark_stacks(deploy, 25), merit_marks.Deploy.INITIAL + 2)
        self.assertEqual(mark_stacks(accumulate, 25), 1)
        self.assertEqual(mark_stacks(gust, 25), 3)
        self.assertEqual(mark_stacks(gust, 359), 44)
        self.assertEqual(mark_stacks(gust, 360), 0)

    def test_stacks_count_from_the_first_hit(self):
        # 戦闘開始は最初のヒット（ゲーム内で確認）。戦闘時間も最初のヒットから数えるので、
        # 最初のヒットの前に待っても刻傷が貯まってはいけない（最適化が開幕に待ちを並べていた）
        def total(wait, selections):
            simulator = Simulator(crimson(MERIT_MARKS, selections), seed=0, expected_damage=True)
            steps = rotation()
            simulator.execute_action(Rotation([WaitAction(wait)] + steps.actions, steps.cycle))
            simulator.run(until=40, from_first_hit=True)
            return simulator.result.total_damage

        # 配置・漸進の力 と、疾風・黄金の時・終末精算
        for selections in ((0, 0, 0, 0), (2, 2, 1, 0)):
            self.assertEqual(total(0, selections), total(320, selections))


class ImprintTest(unittest.TestCase):
    G3 = ("twin_striker_s4_sixth_x6_g3",)     # 属性2・クラス2
    G1 = ("twin_striker_s4_sixth_x6_g1",)     # 属性1・クラス1

    def test_effect_names_are_unique(self):
        names = [e.name for e in IMPRINT_EFFECTS]
        self.assertEqual(len(names), len(set(names)))

    def test_imprints_must_fit_the_circuits(self):
        crimson(factors=self.G3, imprints=("atk_up:0.02", "atk_up:0.02",
                                           "ts_burning_rush:0.05", "ts_eruption:0.05"))
        with self.assertRaises(ValueError):
            crimson(factors=self.G1, imprints=("atk_up:0.02", "atk_up:0.02"))
        with self.assertRaises(ValueError):
            crimson(MERIT_MARKS, imprints=("atk_up:0.02",))

    def test_extra_circuits_fit_one_more_imprint_of_either_kind(self):
        # 映痕の価値表が1つ足して測るための入口（`optimizer/imprint_values.py`）
        def build(*imprints):
            builder = CharacterBuilder(
                job=TWIN_STRIKER_CRIMSON, pattern=MERIT_MARKS,
                ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
            ).stat(STAT)
            builder.apply_factor_build(
                FactorBuild(pattern=MERIT_MARKS, selections=(0,) * len(MERIT_MARKS.branches))
            )
            for name in self.G1:
                builder.equip_factor(name)
            for spec in imprints:
                builder.imprint(spec)
            return builder

        full = ("atk_up:0.02", "ts_burning_rush:0.05")
        with self.assertRaises(ValueError):
            build(*full, "atk_up:0.02").build()
        build(*full, "atk_up:0.02").extra_imprint_circuits(1).build()
        build(*full, "ts_eruption:0.05").extra_imprint_circuits(1).build()
        with self.assertRaises(ValueError):
            build(*full, "atk_up:0.02", "atk_up:0.02").extra_imprint_circuits(1).build()

    def test_imprint_value_table_removes_and_adds_one(self):
        from optimizer.imprint_values import imprint_spec, without_one
        self.assertEqual(imprint_spec("atk_up"), "atk_up:0.03")
        self.assertEqual(imprint_spec("ts_burning_rush", 0.07), "ts_burning_rush:0.07")
        self.assertEqual(without_one(("a", "b", "a"), "a"), ("b", "a"))

    def test_value_above_the_immortal_quality_is_rejected(self):
        with self.assertRaises(ValueError):
            Imprint("atk_up", 0.031)

    def test_same_conversion_imprint_counts_once(self):
        # 同じ効果は値の一番大きい1つだけ（着けた順によらない）
        character = crimson(factors=self.G3, imprints=(
            "crit_up_mastery_down:0.05", "crit_up_mastery_down:0.1",
        ))
        self.assertEqual([i.inactive for i in character.imprints], [True, False])

    def test_conversion_imprint_lowers_a_fixed_amount(self):
        # 上げる側だけが値で変わり、下げる側は値によらず6%
        for value in (0.03, 0.10):
            stat = SimpleNamespace(crit_conversion_multiplier=1.0, mastery_conversion_multiplier=1.0)
            Imprint("crit_up_mastery_down", value).modify_raw(SimpleNamespace(working_stat=stat))
            self.assertAlmostEqual(stat.crit_conversion_multiplier, 1 + value)
            self.assertAlmostEqual(stat.mastery_conversion_multiplier, 0.94)

    def test_class_imprint_only_raises_its_skill(self):
        # 1ヒットのステータスで見る（合計はゲージを通して経過が変わる）
        def genmou(character, skill_name):
            from engine.battle.battle_state import BattleState
            from engine.stat_calculator import StatCalculator
            from model.damage_context import DamageContext
            state = BattleState.from_character(character)
            context = DamageContext(battle_state=state, character=character,
                                    skill=character.skill(skill_name))
            StatCalculator().build(context)
            return context.final_stat.dmg_genmou

        base = crimson(factors=self.G3)
        boosted = crimson(factors=self.G3, imprints=("ts_burning_cross:0.2",))
        self.assertAlmostEqual(genmou(boosted, "burning_cross") - genmou(base, "burning_cross"), 0.2)
        self.assertAlmostEqual(genmou(boosted, "lava_impact"), genmou(base, "lava_impact"))


class TwinStrikerFactorTest(unittest.TestCase):

    def test_singularity_hooks(self):
        x2 = crimson(factors=("twin_striker_s4_singularity_x2_g1",))
        x4 = crimson(factors=("twin_striker_s4_singularity_x4_g1",))
        self.assertEqual(factor_product(x2, "AXE_SPIRAL_STAMINA_RATE"), 0.5)
        self.assertEqual(factor_product(x4, "BLOODLINE_GAIN_MULTIPLIER"), 2)
        self.assertEqual(factor_product(crimson(), "BLOODLINE_GAIN_MULTIPLIER"), 1)
        self.assertEqual(AxeSpiral.STAMINA_COST, 260)

    def test_sixth_sense_x4_raises_eruption_chances_only_during_burning_gear(self):
        character = crimson(factors=("twin_striker_s4_sixth_x4_g1",))
        sim = Simulator(character, expected_damage=True)
        self.assertIs(eruption_stage_chances(sim), ERUPTION_STAGE_CHANCES)
        sim.buff_manager.add(BurningGear.Buff(), 15)
        self.assertEqual(
            eruption_stage_chances(sim), tuple(c + 0.20 for c in ERUPTION_STAGE_CHANCES),
        )

    def test_sixth_sense_x4_penalty_multiplies_separately_from_the_final_damage(self):
        """ギア中のイラプションの最終ダメージ-40%は、熱き戦意の+20%と足し合わず別に掛かる（×0.6）。"""
        from types import SimpleNamespace
        from game_data.skills.twin_striker_crimson import Eruption
        from model.final_stat import FinalStat
        character = crimson(factors=("twin_striker_s4_sixth_x4_g1",))
        x4 = next(f for f in character.factors if hasattr(f, "eruption_stage_bonus"))
        sim = Simulator(character, expected_damage=True)

        def final():
            stat = FinalStat(*([0.0] * 10))
            x4.modify_final(SimpleNamespace(skill=Eruption(), battle_state=sim.state, final_stat=stat))
            return stat

        self.assertEqual((final().final_dmg_bonus, final().damage_multiplier), (0.0, 1.0))
        sim.buff_manager.add(BurningGear.Buff(), 15)
        self.assertEqual(final().final_dmg_bonus, 0.0)
        self.assertAlmostEqual(final().damage_multiplier, 0.6)

    def test_sixth_sense_x7_casts_flame_spin_with_burning_cross(self):
        without = run(crimson()).result.skill_damage.get("flame_spin", 0.0)
        with_x7 = run(crimson(factors=("twin_striker_s4_sixth_x7_g1",))).result.skill_damage
        self.assertGreater(with_x7.get("flame_spin", 0.0), without)

    @staticmethod
    def _final_strike_stat(character, crits, buffs=()):
        """会心 `crits` 回ぶん溜めた「最後の一撃」の FinalStat。"""
        sim = Simulator(character, expected_damage=True)
        for buff in buffs:
            sim.buff_manager.add(buff, 15)
        skill = FinalStrike(crits)
        context = DamageContext(
            battle_state=sim.state, character=character, skill=skill, attack=skill.attacks[0],
        )
        return StatCalculator().build(context)

    def test_singularity_x3_removes_the_cap_of_the_final_strike(self):
        plain = crimson()
        x3 = crimson(factors=("twin_striker_s4_singularity_x3_g1",))
        per, cap = FinalStrike.FINAL_DMG_PER_CRIT, FinalStrike.FINAL_DMG_CAP
        below, above = 10, 50
        self.assertLess(per * below, cap)
        self.assertGreater(per * above, cap)
        for crits in (below, above):
            gain = (self._final_strike_stat(x3, crits).final_dmg_bonus
                    - self._final_strike_stat(plain, crits).final_dmg_bonus)
            self.assertAlmostEqual(gain, max(0.0, per * crits - cap))

    def test_sixth_sense_x5_multiplies_the_bonus_of_the_final_strike(self):
        x5 = crimson(factors=("twin_striker_s4_sixth_x5_g1",))
        plain = self._final_strike_stat(crimson(), 5).final_dmg_bonus
        self.assertAlmostEqual(self._final_strike_stat(x5, 5).final_dmg_bonus, 6 * plain)
        # 1回ごとにたまる量が6倍で、上限はそのまま。特異点X3 も着ければ上限が無くなる
        self.assertAlmostEqual(self._final_strike_stat(x5, 10).final_dmg_bonus, FinalStrike.FINAL_DMG_CAP)
        both = crimson(factors=("twin_striker_s4_sixth_x5_g1", "twin_striker_s4_singularity_x3_g1"))
        self.assertAlmostEqual(
            self._final_strike_stat(both, 10).final_dmg_bonus, 10 * 6 * FinalStrike.FINAL_DMG_PER_CRIT)

    def test_singularity_x3_crit_damage_follows_the_final_crit_rate(self):
        """会心1%につき+3%。会心率は、後から積まれるバフと会心率に掛かる割合まで入れた値。"""
        plain = crimson()
        x3 = crimson(factors=("twin_striker_s4_singularity_x3_g1",))
        rates = []
        for buffs in ((), (Ignition.Buff(),), (Ignition.Buff(), RagingFlameEdge1Stack(4))):
            with self.subTest(buffs=len(buffs)):
                stat = self._final_strike_stat(x3, 10, buffs)
                base = self._final_strike_stat(plain, 10, buffs)
                self.assertAlmostEqual(stat.dmg_crit - base.dmg_crit, 3.0 * stat.crit)
                rates.append(stat.crit)
        self.assertEqual(rates, sorted(set(rates)), "バフで会心率が上がっていない")

    def test_singularity_x3_only_matters_with_flame_flash(self):
        flash = [FlameFlash()]
        x3 = crimson(factors=("twin_striker_s4_singularity_x3_g1",), stat=HIGH_CRIT_STAT)
        # 比べる相手は、この組では何も変えない特異点（装備していないラースアクスだけに効く X1）
        x1 = crimson(factors=("twin_striker_s4_singularity_x1_g1",), stat=HIGH_CRIT_STAT)
        self.assertEqual(run(x3).result.skill_damage, run(x1).result.skill_damage)
        with_x3 = run(dataclasses.replace(x3, abilities=flash)).result.skill_damage
        with_x1 = run(dataclasses.replace(x1, abilities=flash)).result.skill_damage
        self.assertGreater(with_x3["final_strike"], with_x1["final_strike"])

    def test_every_factor_runs_with_every_ability(self):
        """どの因子も、全部のアビリティを取っていて、どちらのマスタリースキルの組でもエラーなく動く
        （特定のアビリティの発動効果にだけ反応する因子は、そのアビリティが無いと一度も動かない）。"""
        abilities = [node.ability for node in TWIN_STRIKER_CRIMSON_ABILITY_TREE.nodes()]
        factors = {f.name.rsplit("_g", 1)[0]: f for f in SEASON_4.factors}
        for skills in (MASTERY, ("burning_rush", "wrath_axe", "axe_spiral", "burning_gear")):
            base = dataclasses.replace(crimson(skills=skills, stat=HIGH_CRIT_STAT), abilities=abilities)
            for name, factor in factors.items():
                character = dataclasses.replace(base, factors=[factor()])
                for expected in (True, False):
                    with self.subTest(factor=name, skills=skills, expected=expected):
                        sim = Simulator(character, seed=0, expected_damage=expected)
                        sim.execute_action(Rotation(
                            [a for _ in range(8) for a in (
                                *(SkillAction(s) for s in skills if s != "burning_rush"),
                                SkillAction("blaze_axe"), SkillAction("burning_rush"), WaitAction(4.0),
                            )]
                        ))
                        sim.run()
                        self.assertIn("final_strike", sim.result.skill_damage)

    def test_s3_factors_are_not_available_in_s4(self):
        with self.assertRaises(ValueError):
            crimson(MERIT_MARKS, factors=("polarity_x1_g10",))


class NodeEffectTest(unittest.TestCase):
    """心相投影のノードの効果の行き先（日本版のゲーム内の説明）。"""

    @staticmethod
    def _pattern(pattern_id):
        return next(p for p in FACTOR_PATTERN_REGISTRY if p.id == pattern_id)

    def test_chain_raises_the_season_damage_of_imagines(self):
        from engine.battle.battle_state import BattleState
        from game_data.battle_helpers import state_of
        from game_data.factor_patterns import imagine_manifest
        from game_data.imagines.gold import MukuBoss

        pattern = self._pattern("imagine_manifest")
        index = next(i for i, b in enumerate(pattern.branches) if b.id.endswith("_branch_b"))
        selections = [0] * len(pattern.branches)
        selections[index] = next(i for i, node in enumerate(pattern.branches[index].options)
                                 if node.display_name == "連鎖")
        character = crimson(pattern=pattern, selections=tuple(selections))
        imagine = MukuBoss()

        def final(stacks):
            state = BattleState.from_character(character)
            state_of(state, "_imagine_manifest_chain", imagine_manifest._ChainStacks).__dict__.update(count=stacks, until=9.0)
            context = DamageContext(battle_state=state, character=character, skill=imagine)
            StatCalculator().build(context)
            return context.final_stat

        base, chained = final(0), final(4)
        self.assertAlmostEqual(chained.dmg_genmou - base.dmg_genmou, 4 * 0.005)
        self.assertEqual(chained.skill_element_bonus, base.skill_element_bonus)

    def test_standing_still_gives_will_stacks_with_the_first_option(self):
        """「不動蓄力」が静止中の戦意、「傷痛奮起」が被弾の間隔短縮（被弾のモデルが無いので効かない）。"""
        pattern = self._pattern("battle_will")
        self.assertEqual([node.display_name for node in pattern.branches[0].options], ["不動蓄力", "傷痛奮起"])

        def stacks(option):
            selections = (option,) + (0,) * (len(pattern.branches) - 1)
            sim = Simulator(crimson(pattern=pattern, selections=selections), seed=0, expected_damage=True)
            sim.execute_action(Rotation([WaitAction(16.0), SkillAction("blazing_swing")]))
            sim.run(until=15.5)
            return battle_will.will_stacks(sim.state)

        self.assertEqual((stacks(0), stacks(1)), (1, 0))

    def test_strong_beat_also_multiplies_the_attack_of_the_basic_stack(self):
        """強拍重奏の1.6倍は、力奏の章の攻撃力の分にも掛かる（実測の終了時の攻撃力+%が 1.12%×4.6）。"""
        from game_data.factor_patterns.element_symphony import Power, StrongBeat, _state
        from game_data.factor_patterns.oath import has_node_modifier

        pattern = self._pattern("element_symphony")
        selections = tuple(
            next((i for i, option in enumerate(b.options)
                  if any(isinstance(m, (Power, StrongBeat)) for m in option.modifiers)), 0)
            for b in pattern.branches)
        character = crimson(pattern=pattern, selections=selections)
        self.assertTrue(has_node_modifier(character, Power) and has_node_modifier(character, StrongBeat))

        def atk(*kinds):
            sim = Simulator(character, expected_damage=True)
            _state(sim.state).until.update({kind: 100.0 for kind in kinds})
            return sim.final_stat().atk

        special = atk("special") - atk()
        self.assertGreater(special, 0)
        self.assertAlmostEqual((atk("basic") - atk()) / special, StrongBeat.MULTIPLIER)

    def _with_option(self, pattern_id, name):
        """名前のノードを選んだ炎舞（ほかの分岐は0番目）。"""
        pattern = self._pattern(pattern_id)
        return crimson(pattern=pattern, selections=tuple(
            next((i for i, option in enumerate(b.options) if option.display_name == name), 0) for b in pattern.branches))

    def test_modulation_looks_at_the_skill_not_its_type(self):
        """転調共鳴: 前回と違うスキル（種別が同じでも）で付き、同じスキルを続けると消える。通常攻撃は数えない。"""
        from game_data.factor_patterns.element_symphony import MODULATION, _state

        character = self._with_option("element_symphony", "転調共鳴")
        sim = Simulator(character, expected_damage=True)
        core = next(m for m in character.factor_modifiers if type(m).__name__ == "ElementSymphonyCore")
        found = []
        for name in ("burning_cross", "burning_rush", "blazing_swing", "burning_rush", "burning_cross"):
            core.on_cast(character.skill(name), sim)
            found.append(MODULATION in _state(sim.state).active(0.0))
        self.assertEqual(found, [False, True, True, False, True])

    def test_burst_marks_do_not_gather_during_the_effect(self):
        """思念爆発: 効果中は印がたまらず、もう一度共鳴スキルを使うと消える。"""
        from game_data.battle_helpers import count_active, counter
        from game_data.factor_patterns.imagine_manifest import _MARKS, BurstBuff
        from game_data.imagines.gold import MukuBoss

        character = self._with_option("imagine_manifest", "思念爆発")
        sim = Simulator(character, expected_damage=True)
        core = next(m for m in character.factor_modifiers if type(m).__name__ == "ImagineManifestCore")
        rush, boss = character.skill("burning_rush"), MukuBoss()
        seen = []
        for skill in (rush, rush, boss, rush, boss, rush):
            core.on_cast(skill, sim)
            seen.append((counter(sim.state, _MARKS).value, count_active(sim.state, BurstBuff)))
        self.assertEqual(seen, [(1, 0), (2, 0), (0, 1), (0, 1), (0, 0), (1, 0)])

    def test_weaken_ends_after_six_seconds(self):
        character = self._with_option("illusion_collapse", "弱体化")
        sim = Simulator(character, expected_damage=True)
        before = sim.final_stat().dmg_genmou
        core = next(m for m in character.factor_modifiers if type(m).__name__ == "IllusionCollapseCore")
        core.on_hit(SimpleNamespace(skill=character.skill("burning_rush")), None, sim)
        self.assertAlmostEqual(sim.final_stat().dmg_genmou - before, 0.02)
        sim.state.time = 6.0
        self.assertAlmostEqual(sim.final_stat().dmg_genmou, before)

    def test_shrimpshroom_paralyze_ratio(self):
        from game_data.imagines.new_s4 import ShrimpshroomParalyze
        self.assertEqual(ShrimpshroomParalyze(0).attacks[0].ratio, 7.51)


if __name__ == "__main__":
    unittest.main()


class SettledRateTest(unittest.TestCase):
    """「会心1%につき〜」「器用さ1%につき〜」のように率を読む効果は、バフと「最も高い率に+X」まで入った後の率を読む。"""

    @staticmethod
    def _final(character, skill, buffs=(), souls=0):
        sim = Simulator(character, expected_damage=True)
        sim.spend_resource("frame_soul", 99)
        if souls:
            sim.gain_resource("frame_soul", souls)
        for buff in buffs:
            sim.buff_manager.add(buff, 15)
        context = DamageContext(
            battle_state=sim.state, character=character, skill=skill, attack=skill.attacks[0],
        )
        return StatCalculator().build(context)

    @staticmethod
    def _highest(**raw):
        """指定した生ステータスが一番高くなる CharacterStat。"""
        return dataclasses.replace(STAT, **raw)

    @staticmethod
    def _with_node(node):
        character = crimson()
        return dataclasses.replace(character, factor_modifiers=[*character.factor_modifiers, node])

    def test_singularity_x2(self):
        for field in ("luck_raw", "mastery_raw"):
            stat = self._highest(**{field: 500_000})
            x2 = crimson(factors=("twin_striker_s4_singularity_x2_g1",), stat=stat)
            buffs = (HpWaveStack(0.10),)
            final = self._final(x2, AxeSpiral(), buffs)
            base = self._final(crimson(stat=stat), AxeSpiral(), buffs)
            with self.subTest(highest=field):
                # アクススパイラルも鬼火と同じ×2（実測に合わせた）
                self.assertAlmostEqual(final.dmg_genmou - base.dmg_genmou, 2 * (final.luck + final.mastery))

    def test_crit_arrows(self):
        plain = crimson()
        lucky = self._with_node(dream_arrow_rain.LuckyArrows())
        for buffs in ((), (Ignition.Buff(), RagingFlameEdge1Stack(4))):
            final = self._final(lucky, dream_arrow_rain.DreamArrowS4(1), buffs)
            base = self._final(plain, dream_arrow_rain.DreamArrowS4(1), buffs)
            self.assertAlmostEqual(final.crit, 2 * base.crit)
            self.assertAlmostEqual(final.dmg_crit - base.dmg_crit, final.crit)   # 2倍にした後の会心率

    def test_illusion_impact(self):
        impact = illusion_collapse.IllusionImpact
        for node, name, field in (
            (illusion_collapse.Precise, "mastery", "mastery_raw"),
            (illusion_collapse.Swift, "fast", "fast_raw"),
        ):
            character = dataclasses.replace(
                self._with_node(node()), stat=self._highest(**{field: 30_000}))
            final = self._final(character, impact(), (HpWaveStack(0.10),))
            rate = getattr(final, name)
            self.assertLess(node.PER_RATE * rate, node.CAP)
            self.assertAlmostEqual(final.damage_multiplier, 1 + node.PER_RATE * rate)

    def test_will_shock(self):
        character = crimson(stat=self._highest(mastery_raw=30_000))
        final = self._final(character, battle_will.WillShock(), (HpWaveStack(0.10),))
        self.assertAlmostEqual(
            final.damage_multiplier, 1 + battle_will.WillShock.MASTERY_PER_RATE * final.mastery)

    def test_frame_soul_compares_the_rates_with_buffs(self):
        """素では幸運の方が高くても、イグニッションの会心で逆転すれば会心ダメージが伸びる。"""
        character = crimson(stat=self._highest(luck_raw=30_000, crit_raw=10_000))
        skill = character.skill("burning_cross")
        for buffs, field, other in (((), "dmg_luck", "dmg_crit"), ((Ignition.Buff(),), "dmg_crit", "dmg_luck")):
            with_souls = self._final(character, skill, buffs, souls=5)
            without = self._final(character, skill, buffs)
            self.assertGreater(getattr(with_souls, field), getattr(without, field))
            self.assertEqual(getattr(with_souls, other), getattr(without, other))

    def test_sixth_sense_x1_stays_fixed(self):
        x1 = crimson(factors=("twin_striker_s4_sixth_x1_g1",))
        final = self._final(x1, Eruption(1.0), (Ignition.Buff(),), souls=5)
        self.assertEqual(final.dmg_crit, 0.80)


class OptimizerPresetTest(unittest.TestCase):
    """S4 のプリセットが最適化の部品で組め、心相儀を差し替えても映痕が回路に収まること。"""

    def test_s4_presets_build_and_switch_psychoscopes(self):
        from optimizer.presets import PRESETS, with_factor_pattern
        from optimizer.report import format_build
        from optimizer.spec import build_character

        for name in ("s4_twin_striker_crimson_320_3min",):
            start = PRESETS[name].start
            with self.subTest(preset=name):
                character = build_character(start)
                self.assertIs(character.job.season, SEASON_4)
                self.assertEqual(len(character.imprints), len(start.imprints))
                self.assertTrue(any("映痕" in line for line in format_build(start)))
            for pattern in PSYCHOSCOPES:
                with self.subTest(preset=name, pattern=pattern.id):
                    moved = with_factor_pattern(start, pattern.id)
                    self.assertEqual(len(moved.factors), len(start.factors))
                    build_character(moved)


class S4ImagineTest(unittest.TestCase):
    """S4 で増えたイマジン14種（`game_data/imagines/new_s4.py`）。"""

    def _imagine_rotation(self, imagine):
        actions = []
        for _ in range(3):
            actions += [
                SkillAction(imagine), SkillAction("ignition"), SkillAction("lava_impact"),
                SkillAction("burning_cross"), SkillAction("blaze_axe"),
                SkillAction("blazing_swing", delay=1.2), SkillAction("burning_rush"), WaitAction(2.0),
            ]
        return Rotation(actions)

    def _run(self, imagine, seed=0, expected_damage=True):
        character = crimson(skills=MASTERY + (imagine,))
        simulator = Simulator(character, seed=seed, expected_damage=expected_damage)
        simulator.execute_action(self._imagine_rotation(imagine.split(":")[0]))
        simulator.run()
        return simulator

    def test_names_are_unique_and_listed(self):
        from game_data.imagines.registry import IMAGINE_REGISTRY
        from game_data.imagines.new_s4 import S4_NEW_IMAGINES
        from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON

        names = [i.name for i in SEASON_4.imagines]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(S4_NEW_IMAGINES), 14)
        for imagine in S4_NEW_IMAGINES:
            self.assertIn(imagine, IMAGINE_REGISTRY)
            self.assertIn(imagine, TWIN_STRIKER_CRIMSON.available_skills)

    def test_every_new_imagine_runs_and_is_seed_independent_in_expected_mode(self):
        from game_data.imagines.new_s4 import S4_NEW_IMAGINES

        for imagine in S4_NEW_IMAGINES:
            for refine in (0, 5):
                spec = f"{imagine.name}:{refine}"
                with self.subTest(imagine=spec):
                    values = {self._run(spec, seed=s).result.total_damage for s in range(2)}
                    self.assertEqual(len(values), 1)
                    self.assertGreater(values.pop(), 0)
                    self._run(spec, seed=1, expected_damage=False)

    def test_valley_hunter_needs_charge_from_class_skills(self):
        sim = self._run("valley_hunter")
        # 押したクラススキルが50回（0凸2%）に届かない短い戦闘なので、5凸（5%/回）でも20回要る
        self.assertNotIn("valley_hunter", sim.result.skill_damage)

    def test_moon_curse_fires_on_lucky_hits(self):
        sim = self._run("moon_and_haze")
        self.assertGreater(sim.result.skill_damage.get("moon_and_haze_curse", 0.0), 0.0)


class Level320PresetTest(unittest.TestCase):

    def test_s4_preset_uses_level_320_for_every_piece(self):
        from optimizer.presets import PRESETS
        from optimizer.spec import build_character

        start = PRESETS["s4_twin_striker_crimson_320_3min"].start
        for piece in start.equipment:   # 武器も極320
            self.assertEqual((piece.kind, piece.level), ("kyoku", 320))
        # 祈り強度は S4 の装備（11部位×120）だけ
        self.assertEqual(build_character(start).stat.season_strength, 1320)

    def test_equipment_options_skip_levels_without_values(self):
        from game_data.equipment.equipment_slot import EquipmentSlot
        from optimizer.equipment_search import piece_options
        from optimizer.presets import LEVELS_320

        from game_data.equipment import tables
        from game_data.equipment.equipment_kind import RAID

        # 極・匠の320は武器も候補に出る（武器の値は推測）
        weapons = piece_options(EquipmentSlot.WEAPON, TWIN_STRIKER_CRIMSON, LEVELS_320)
        for kind in ("kyoku", "takumi"):
            self.assertTrue(any(p.kind == kind and p.level == 320 for p in weapons), kind)
        arms = piece_options(EquipmentSlot.ARMS, TWIN_STRIKER_CRIMSON, LEVELS_320)
        for kind in ("kyoku", "takumi"):
            self.assertTrue(any(p.kind == kind and p.level == 320 for p in arms), kind)
        # 値の無いレベルは候補に出ない（レイド武器の320）
        self.assertFalse(tables.has_values(RAID, EquipmentSlot.WEAPON, 320))
        self.assertFalse(any(p.kind == "raid" and p.level == 320 for p in weapons))

    def test_s4_equipment_values_follow_the_rules(self):
        """S4 の装備の数値（大陸版・台湾版の実測と、それから推した値）が規則どおりになっていること。"""
        from game_data.equipment.tables import LEVEL_VALUES

        for kind in ("kyoku", "takumi"):
            for level, values in LEVEL_VALUES[kind].items():
                with self.subTest(kind=kind, level=level):
                    # 武器の進化ステータスは防具の2倍（S4 の匠は武器が実測で、防具は半分の切り捨て）
                    for stage, value in values.sub_stat.items():
                        self.assertLessEqual(abs(values.weapon_sub_stat[stage] - value * 2), 1)
                    # 武器攻撃力: S3 はメインステータス×9/16 の切り捨て、S4 は ×0.585 の四捨五入
                    if values.season == "s3":
                        self.assertEqual(values.attack, values.main_stat * 9 // 16)
                    else:
                        self.assertEqual(values.attack, round(values.main_stat * 0.585))
        # S4 の武器の実測3件（極320・暁光380・レイド武器370）と表の暁光340/360・レイド武器350 がこの式に合うこと
        # （暁光320 は蒼海280 と同じ値で、S3 の式 ×9/16 に合う）
        self.assertEqual(LEVEL_VALUES["eien"][320].attack, LEVEL_VALUES["eien"][320].main_stat * 9 // 16)
        for kind, level in (("eien", 340), ("eien", 360), ("eien", 380), ("raid", 350), ("raid", 370)):
            measured = LEVEL_VALUES[kind][level]
            self.assertEqual(measured.attack, round(measured.main_stat * 0.585))
        self.assertEqual(LEVEL_VALUES["kyoku"][320].attack, 323)
        for level in (320, 340, 360):
            kyoku, takumi = LEVEL_VALUES["kyoku"][level], LEVEL_VALUES["takumi"][level]
            with self.subTest(level=level):
                # 匠の武器の段0は台湾版の実測、段2は段0の0.2倍、防具は武器の半分（切り捨て。スタレゾふぁん！の表）。ほかは極と同じ
                self.assertEqual(takumi.weapon_sub_stat[0], {320: 16125, 340: 21750, 360: 36375}[level])
                self.assertEqual(takumi.weapon_sub_stat[2], takumi.weapon_sub_stat[0] * 0.2)
                self.assertEqual(takumi.sub_stat, {k: v // 2 for k, v in takumi.weapon_sub_stat.items()})
                self.assertEqual((takumi.main_stat, takumi.season_strength, takumi.attack, takumi.season),
                                 (kyoku.main_stat, kyoku.season_strength, kyoku.attack, "s4"))
                # 極の段の配分は S3 と同じ 200:100:60
                self.assertEqual(kyoku.sub_stat, {0: kyoku.sub_stat[0], 1: kyoku.sub_stat[0] / 2,
                                                  2: kyoku.sub_stat[0] * 0.3})
        # レイド防具の改鋳ステータスは同じ祈り強度の極と同じ
        for raid_level, kyoku_level in ((350, 340), (370, 360)):
            raid, kyoku = LEVEL_VALUES["kyomou"][raid_level], LEVEL_VALUES["kyoku"][kyoku_level]
            self.assertEqual(raid.sub_stat[2], kyoku.sub_stat[2])
            self.assertEqual(raid.season_strength, kyoku.season_strength)

    def test_s3_series_cannot_be_put_on_s4_raid_armor(self):
        from game_data.equipment.equipment import make_equipment
        from game_data.equipment.equipment_kind import KYOMOU
        from game_data.equipment.equipment_series import allowed_series

        self.assertTrue(allowed_series(KYOMOU, 270))
        self.assertNotIn("genmu", [s.name for s in allowed_series(KYOMOU, 370)])
        piece = make_equipment("arms", 370, ("crit",), kind="kyomou", series="genmu")
        with self.assertRaises(ValueError):
            piece.validate("strength", "twin_striker_crimson")

class RaisedImagineTest(unittest.TestCase):
    """S1〜S3 のイマジンの S4 の値（固定値の生ステータスは S3 の4倍。`game_data/imagines/gold.py`・`purple.py`）。台湾版で確かめた5凸の値。"""

    @staticmethod
    def _value(name, table, target, refine=5):
        imagine = next(c for c in SEASON_4.imagines if c.name == name)
        values = [v for t, v in getattr(imagine, table) if t == target]
        return values[0][refine]

    def test_confirmed_values(self):
        cases = (
            ("igoleus", "ACTIVE", "crit_raw", 56000),
            ("muku_boss", "ACTIVE", "crit_raw", 44800),
            ("goblin_king", "PASSIVE", "versatility_raw", 89600),
            ("heaven_sky", "PASSIVE", "fast_raw", 89600),
            ("emerald_horn", "PASSIVE", "fast_raw", 50400),
            ("blackland_fox", "PASSIVE", "mastery_raw", 50400),
            # 甘藍憂鬱者はランク1〜3（26880/35840/44800）の平均で持つ
            ("cabbage_melancholic", "ACTIVE", "crit_raw", (26880 + 35840 + 44800) / 3),
        )
        for name, table, target, expected in cases:
            with self.subTest(imagine=name):
                self.assertAlmostEqual(self._value(name, table, target), expected)

    def test_goblin_king_summons(self):
        from game_data.imagines.purple import GoblinGuard

        king = next(c for c in SEASON_4.imagines if c.name == "goblin_king")
        effects = {goblin: dict(buff.EFFECTS) for goblin, (_, _, buff, _) in king.GOBLINS.items()}
        self.assertAlmostEqual(effects["archer"]["luck_raw"][5], 35840)
        self.assertAlmostEqual(effects["storm_king"]["luck_raw"][5], 44800)
        self.assertAlmostEqual(GoblinGuard.DEFENSE_DOWN[5], 2000)

    def test_refined_s4_imagine_keeps_the_s4_values(self):
        muku = next(c for c in SEASON_4.imagines if c.name == "muku_boss")
        self.assertAlmostEqual(muku(3).value(dict(muku.ACTIVE)["crit_raw"]), 35840)
        self.assertIsInstance(muku(3), muku)
