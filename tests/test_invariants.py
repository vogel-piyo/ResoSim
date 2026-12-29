"""不変条件テスト：ゲームデータの数値に依存せず常に成り立つべき性質を検証する。

ゴールデン値テスト（test_golden_scenarios.py）が「前回と変わっていないか」を見るのに対し、
こちらは「そもそも壊れていないか」を見る。スキルの倍率やバフの値を調整しても落ちないので、
データ入力が続く間もメンテナンス不要で残る。

実際、`Ignition` の会心率が +0.96（96%）と桁を間違えていた件は、ゴールデン値では
（間違った値のまま固定されるので）検出できず、下記の
ExpectedDamageInvariantTest.test_expected_matches_sampled_mean のような
「期待値と乱択平均が一致するか」の検証で見つかった。
"""

import dataclasses
import math
import statistics
import types
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.actions import Call, SkillAction, WaitAction, WaitUntil
from engine.battle.battle_state import BattleState
from engine.battle.buff_manager import BuffManager
from engine.battle.target import Target, TargetState
from engine.events.event import AttackResult
from engine.battle.recast_manager import RecastManager
from engine.damage_calculator import DamageCalculator
from engine.modifier_sources import gather_modifiers
from engine.random_streams import RandomStreams
from engine.rotation.rotation import Rotation
from engine.simulator import Simulator
from engine.speed_model import SpeedModel
from engine.stat_calculator import StatCalculator
from game_data.job_passives.twin_striker_common import (
    SpecialHitStack,
    TwinStrikerCommonPassive,
)
from game_data.ability_patterns.ability_node import AbilityNode, FIRST_HALF, SECOND_HALF
from game_data.ability_patterns.ability_pattern import AbilityPattern
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.battle_helpers import count_active, counter
from game_data.character_builder import CharacterBuilder
from game_data.equipment import tables
from game_data.equipment.equipment import make_equipment
from game_data.equipment.refinement import refinement_contributions
from game_data.equipment.equipment_kind import (
    EQUIPMENT_KINDS,
    KYOKU,
    KYOMOU,
    RAID,
    RARE_NONE,
    RARE_WEAPON_MODS,
    TAKUMI,
)
from game_data.equipment.equipment_series import (
    EQUIPMENT_SERIES,
    GENMU,
    KYOSHOKU,
    GenmuTwoPiece,
)
from game_data.equipment.equipment_set import equipment_set
from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS, EquipmentSlot
from game_data.equipment.rare_stat import RareStat
from game_data.equipment.sub_stat import SubStat
from game_data.factors.factor_build import FactorBuild, FactorChoice
from game_data.factors.factor_type import FactorType
from game_data.factors.registry import FACTOR_REGISTRY
from game_data.job_passives.twin_striker_crimson import CrimsonGaugeConversion
from game_data.abilities.twin_striker_crimson import (
    ERUPTION_STAGE_CHANCES,
    BurnAttack,
    BurningCharge,
    CrossRush,
    EruptionFlameDance,
    FallenFlameFate,
    FallingFlameDanceFirst,
    crimson_impact_ready,
    final_strike_ready,
    use_crimson_impact,
    use_final_strike,
    FlameArmorBreak,
    FlameChain,
    FlameFlash,
    InfernoMastery,
    RagingFlameEdge1,
    RagingFlameEdge1Stack,
    capped_stage_chances,
    eruption_stage_count,
)
from game_data.skills.common import EmeraldHorn
from game_data.skills.twin_striker_common import BlazingSwing
from game_data.skills.twin_striker_crimson import (
    FlameAreaZone,
    BurningCross,
    BurningRush,
    CrimsonImpact,
    Eruption,
    FinalStrike,
    FlameArea,
    FLAME_SPIN_DURATION,
    FLAME_SPIN_HITS,
    FLAME_SPIN_INTERVAL,
    FlameSpin,
    Ignition,
    LavaImpact,
    try_trigger_flame_spin,
)
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.jobs.twin_striker_formless import TWIN_STRIKER_FORMLESS
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.lookup import resolve
from game_data.modules.module import (
    ADAPTIVE_ATK,
    ADAPTIVE_ATK_UP,
    ADAPTIVE_MAIN_STAT,
    LINK_THRESHOLDS,
    MAX_LEVEL,
    Module,
    ModuleLinkBonus,
    effect_level,
)
from game_data.modules.registry import MODULE_REGISTRY
from game_data.skills.skill import Attack, Skill
from model.damage_context import NO_SKILL, DamageContext
from model.final_stat import FinalStat
from model.working_stat import WorkingStat
from model.modifier import Modifier
from scenarios import twin_striker_crimson, twin_striker_crimson_oath, twin_striker_formless
from scenarios.base_stat import BARE_STAT, BASE_STAT
from game_data.consumables import CONSUMABLE_REGISTRY, FOOD, POTION
from game_data.skills.common import MukuScout


ALL_JOBS = (TWIN_STRIKER_CRIMSON, TWIN_STRIKER_FORMLESS)

# 魔法・氷のジョブ（攻撃の種類・属性・メインステータスで行き先が変わることを確かめるための、炎舞を書き換えたもの）
MAGIC_JOB = dataclasses.replace(
    TWIN_STRIKER_CRIMSON, id="frost_mage_icicle", damage_type="magic", main_stat="intellect",
    element="ice", mastery_element_bonus_rate=0.65,
)
# 霜天型の id のジョブ（型ごとに候補の違うレイド武器のレアステータスを確かめる）
FROSTBEAM_JOB = dataclasses.replace(MAGIC_JOB, id="frost_mage_frostbeam")

# レイド武器のレアステータスの候補は型で決まるので、装備テーブルを総当たりするテストは
# メインステータスから代表の型を1つ選んで検証する。
_JOB_ID_BY_MAIN_STAT = {
    "intellect": "frost_mage_icicle",
    "strength": TWIN_STRIKER_CRIMSON.id,
}
ALL_SCENARIOS = (
    twin_striker_crimson.SCENARIO,
    twin_striker_crimson_oath.SCENARIO,
    twin_striker_formless.SCENARIO,
)


class DeterminismTest(unittest.TestCase):
    """seed を渡した実行は再現し、期待値モードは seed にすら依存しない。"""

    def test_same_seed_reproduces(self):
        for scenario in ALL_SCENARIOS:
            with self.subTest(scenario=scenario.id):
                a = scenario.run(seed=12345).result.total_damage
                b = scenario.run(seed=12345).result.total_damage
                self.assertEqual(a, b)

    def test_different_seeds_differ(self):
        """seed が効いていること自体の確認（固定値を返していたら落ちる）。"""
        values = {twin_striker_crimson.SCENARIO.run(seed=s).result.total_damage
                  for s in range(20)}
        self.assertGreater(len(values), 1, "seed を変えても結果が変わっていない")

    def test_random_streams_are_independent(self):
        """ある用途の乱数は、ほかの用途で何回引いたかに依らない（共通乱数の前提）。

        これが崩れると、ビルドが少し違うだけでそれ以降の判定すべてに別の乱数が当たり、
        最適化で seed を揃えて比べても差のばらつきが減らなくなる。
        """
        quiet = RandomStreams(seed=3)
        busy = RandomStreams(seed=3)
        for _ in range(17):
            busy.stream("crit/other_skill").random()
        self.assertEqual(
            [quiet.stream("crit/some_skill").random() for _ in range(5)],
            [busy.stream("crit/some_skill").random() for _ in range(5)],
        )
        self.assertNotEqual(
            RandomStreams(seed=3).stream("a").random(),
            RandomStreams(seed=4).stream("a").random(),
        )

    def test_expected_damage_is_seed_independent(self):
        for scenario in ALL_SCENARIOS:
            with self.subTest(scenario=scenario.id):
                values = {scenario.run(seed=s, expected_damage=True).result.total_damage
                          for s in range(10)}
                self.assertEqual(len(values), 1, "期待値モードなのに seed で結果が変わる")

    def test_random_modifiers_use_simulator_rng(self):
        """proc やランダムバフがグローバル random を使っていないこと。

        夢幻アローレインの矢・イラプションの段の抽選は乱数を使う。グローバル random が混ざっていると
        同じ seed でも再現しなくなる。
        """
        a = _run_phantom(seed=7).result.total_damage
        b = _run_phantom(seed=7).result.total_damage
        self.assertEqual(a, b)


class ExpectedDamageInvariantTest(unittest.TestCase):
    """期待値ダメージが乱択の期待値として正しいこと。"""

    # 1分間のシナリオは1回0.6秒ほどかかるので本数は控えめにしてある。装備ありの炎舞は
    # 1回ごとのばらつきが4.5%なので、この本数で両者の差の標準誤差は約1%。
    SAMPLES = 80
    MEAN_RUNS = 40
    # 率の桁間違いの類は数十〜数百SE 動くので、8.0 でも十分に捕まえられる。
    TOLERANCE_SE = 8.0

    def test_expected_matches_sampled_mean(self):
        """`Scenario.mean()`（ダメージは期待値・出来事は乱択の平均）が乱択平均と一致すること。

        seed を固定しているのでテスト自体は決定論的（たまたま落ちる/通ることはない）。

        ここが落ちる典型は「会心率/幸運率が100%を超えている」ケース。
        expected_damage は率を [0,1] に丸めるが、丸め忘れや率の桁間違いがあると
        期待値が乱択平均から大きく外れる。

        比べる相手を `run(expected_damage=True)`（出来事も確率を積む決定論の1本道）に
        しないのは、1本道は閾値つきの出来事が連鎖するビルドで原理的に平均と一致しない
        ため。twin_striker_crimson ではヴォルテクスインパクトの発動時間を入れた
        だけで 1本道が平均より12%高くなり、開始時の余りをずらすと ±5% 動いた
        （`Scenario.mean` の docstring）。1本道はゴールデン値（回帰検出）にだけ使う。
        """
        for scenario in ALL_SCENARIOS:
            with self.subTest(scenario=scenario.id):
                sampled = [scenario.run(seed=10_000 + i).result.total_damage
                           for i in range(self.SAMPLES)]
                sampled_mean = statistics.mean(sampled)
                sampled_se = statistics.stdev(sampled) / len(sampled) ** 0.5
                mean = scenario.mean(self.MEAN_RUNS)

                combined = (sampled_se ** 2 + mean.standard_error ** 2) ** 0.5
                if combined == 0:
                    self.assertAlmostEqual(mean.total_damage, sampled_mean, places=6)
                    continue
                deviation = abs(mean.total_damage - sampled_mean) / combined
                self.assertLess(
                    deviation, self.TOLERANCE_SE,
                    f"期待値の平均 {mean.total_damage:,.0f} が乱択平均 {sampled_mean:,.0f} から "
                    f"{deviation:.1f}SE 離れている",
                )

    def test_mean_is_deterministic(self):
        """`Scenario.mean()` は固定 seed の平均なので、何度呼んでも同じ値になる。"""
        scenario = twin_striker_crimson.SCENARIO
        self.assertEqual(scenario.mean(8).total_damage, scenario.mean(8).total_damage)

    def test_rates_above_100_percent_are_clamped(self):
        """会心率が100%を超えたときの期待値＝必ず会心した場合のダメージ。

        乱数判定は `rng.random() < 率` なので率>1は実効確率1。丸めないと
        非会心側に負の重みが乗って期待値が壊れる（この丸めが入る前の挙動）。
        """
        calculator = DamageCalculator()
        context = _synthetic_context(crit=1.5, luck=0.0)

        expected = calculator.expected_damage(context)
        always_crit = calculator._calculate_damage(context, True, False)

        self.assertAlmostEqual(expected, always_crit, places=9)

    def test_rate_below_zero_is_clamped(self):
        calculator = DamageCalculator()
        context = _synthetic_context(crit=-0.3, luck=0.0)

        expected = calculator.expected_damage(context)
        never_crit = calculator._calculate_damage(context, False, False)

        self.assertAlmostEqual(expected, never_crit, places=9)

    def test_lucky_crit_changes_only_the_crit_rate_of_the_lucky_part(self):
        """`FinalStat.lucky_crit`（双炎[連撃]の「幸運の一撃の会心率-20%」）は幸運の一撃の部分の会心だけに効く。

        ゲームは幸運の一撃をヒットと別に表示し（幸運/会心幸運）、ヒット本体の会心率は変わらない。
        """
        calculator = DamageCalculator()
        context = _synthetic_context(crit=0.3, luck=0.4)
        context.final_stat.lucky_crit = -0.2
        damage = calculator._calculate_damage
        main = 0.7 * damage(context, False, False) + 0.3 * damage(context, True, False)
        luck_part = (0.1 * (damage(context, True, True, True) - damage(context, True, False))
                     + 0.9 * (damage(context, False, True, False) - damage(context, False, False)))
        self.assertAlmostEqual(calculator.expected_damage(context), main + 0.4 * luck_part, places=6)

        # 乱択: 本体はいつも会心、幸運の一撃の部分はいつも会心しない
        context.final_stat.crit = 1.0
        context.final_stat.lucky_crit = -1.0
        context.final_stat.luck = 1.0
        context.battle_state = types.SimpleNamespace(time=0.0)
        result = calculator.calculate(context)
        self.assertTrue(result.critical and result.lucky)
        self.assertAlmostEqual(result.damage, damage(context, True, True, False), places=6)
        self.assertLess(result.damage, damage(context, True, True))

    def test_disabled_lucky_hits_beat_any_remaining_rate(self):
        """幸運の一撃を止めるのは率ではなくフラグ（後続の Modifier が足し戻せない）。

        率を0にする実装だと、gather_modifiers の後ろにいる Modifier が
        luck を足し戻した瞬間に黙って復活してしまう。
        """
        calculator = DamageCalculator()
        context = _synthetic_context(crit=0.0, luck=1.0)
        # calculate() は AttackResult に時刻を載せるので battle_state が要る
        context.battle_state = types.SimpleNamespace(time=0.0)
        self.assertTrue(calculator.calculate(context).lucky)

        context.final_stat.lucky_disabled = True
        self.assertFalse(calculator.calculate(context).lucky)

        # 期待値モードでも幸運分が乗らない
        self.assertAlmostEqual(
            calculator.expected_damage(context),
            calculator._calculate_damage(context, False, False),
            places=9,
        )

    def test_equipment_final_damage_multiplies_with_ability_final_damage(self):
        """装備の最終ダメージとアビリティの最終ダメージは加算ではなく掛け算になる
        （両方を乗せた値 × 両方なしの値 ＝ 片方ずつの値の積）。幸運の一撃にも同じく掛かる。"""
        calculator = DamageCalculator()

        def damage(ability, equipment, lucky):
            context = _synthetic_context(crit=0.0, luck=0.0)
            context.final_stat.final_dmg_bonus = ability
            context.final_stat.equipment_final_dmg_bonus = equipment
            return calculator._calculate_damage(context, False, lucky)

        for lucky in (False, True):
            with self.subTest(lucky=lucky):
                self.assertAlmostEqual(
                    damage(0.275, 3.0, lucky) * damage(0.0, 0.0, lucky),
                    damage(0.275, 0.0, lucky) * damage(0.0, 3.0, lucky),
                    delta=damage(0.275, 3.0, lucky) ** 2 * 1e-12,
                )

    def test_crit_dependent_modifiers_stay_live_in_expected_mode(self):
        """期待値モードでも result.critical に反応する効果が生きていること。

        ダメージだけを期待値に差し替え、会心/幸運の判定自体は rng で行っている。
        判定を常に False にすると炎舞一閃（会心の累計で最後の一撃）などが黙って死ぬ。
        """
        for expected_damage in (False, True):
            with self.subTest(expected_damage=expected_damage):
                result = _run_phantom(seed=7, expected_damage=expected_damage).result
                self.assertIn("final_strike", result.skill_damage, "会心起点の最後の一撃が発動していない")


class ContentNamingTest(unittest.TestCase):
    """ID で引くために、全コンテンツが一意な name を持つこと。"""

    def test_skills_and_modules_have_unique_names(self):
        for job in ALL_JOBS:
            for kind, candidates in (("skill", job.available_skills),
                                     ("module", job.available_modules)):
                with self.subTest(job=job.name, kind=kind):
                    self._assert_named_and_unique(candidates)

    def test_factors_have_unique_names(self):
        self._assert_named_and_unique(FACTOR_REGISTRY)

    def _assert_named_and_unique(self, candidates):
        missing = [c.__name__ for c in candidates if not c.name]
        self.assertEqual(missing, [], "name が未設定のクラスがある")

        names = [c.name for c in candidates]
        duplicated = sorted({n for n in names if names.count(n) > 1})
        self.assertEqual(duplicated, [], "name が重複している")

    def test_skill_damage_has_no_none_key(self):
        """name の付け忘れは skill_damage のキーが None になって現れる。"""
        for scenario in ALL_SCENARIOS:
            with self.subTest(scenario=scenario.id):
                result = scenario.run(expected_damage=True).result
                self.assertNotIn(None, result.skill_damage)


class LookupTest(unittest.TestCase):
    """名前・クラス・インスタンスの解決。"""

    def test_all_three_forms_are_equivalent(self):
        candidates = MAGIC_JOB.available_skills

        by_name = resolve("lava_impact", candidates, "skill")
        by_class = resolve(LavaImpact, candidates, "skill")
        instance = LavaImpact()
        by_instance = resolve(instance, candidates, "skill")

        self.assertIsInstance(by_name, LavaImpact)
        self.assertIsInstance(by_class, LavaImpact)
        self.assertIs(by_instance, instance, "インスタンスはそのまま返すこと")

    def test_unknown_name_lists_the_valid_ones(self):
        with self.assertRaises(ValueError) as caught:
            resolve("no_such_skill", MAGIC_JOB.available_skills, "skill")

        message = str(caught.exception)
        self.assertIn("no_such_skill", message)
        self.assertIn("lava_impact", message, "有効な名前の一覧が示されていない")

    def test_builder_rejects_content_outside_the_job(self):
        # 派生スキル（最後の一撃）は装備できるスキルの候補に無い
        with self.assertRaises(ValueError):
            _magic_builder().skill("final_strike")

        with self.assertRaises(ValueError):
            _magic_builder().module("no_such_module")

        with self.assertRaises(ValueError):
            _magic_builder().equip_factor("no_such_factor")


class RotationResolutionTest(unittest.TestCase):
    """ローテーションの文字列が装備済みインスタンスに解決されること。"""

    def test_resolves_to_the_equipped_instance(self):
        character = twin_striker_crimson.build_character()
        simulator = Simulator(character)

        SkillAction("lava_impact").schedule(simulator, 0.0)
        event = simulator.events.pop()

        self.assertIs(
            event.skill,
            character.skill("lava_impact"),
            "装備しているものとは別のインスタンスが使われている",
        )

    def test_unequipped_skill_is_rejected(self):
        character = twin_striker_crimson.build_character()
        simulator = Simulator(character)
        simulator.execute_action(Rotation([SkillAction("meteo_storm")]))

        with self.assertRaises(ValueError) as caught:
            simulator.run()

        self.assertIn("meteo_storm", str(caught.exception))

    def test_ad_hoc_skill_instances_still_work(self):
        """どのジョブの候補にも無いスキル（その場で作ったスキルなど）。"""
        class AdHoc(Skill):
            name = "ad_hoc"
            recast = 1
            attacks = (Attack(ratio=1.0, fixed=0),)

        simulator = Simulator(twin_striker_crimson.build_character())
        simulator.execute_action(Rotation([SkillAction(AdHoc())]))
        simulator.run()

        self.assertEqual(simulator.result.skill_damage and
                         list(simulator.result.skill_damage), ["ad_hoc"])


class RecastInvariantTest(unittest.TestCase):
    """リキャストとチャージの仕様。"""

    class Charged(Skill):
        name = "charged"
        recast = 1
        charge_time = 8
        max_charges = 2

    def test_charges_recover_sequentially(self):
        """charge_time=8 のスキルを t=0 と t=1 に使うと t=8 と t=16 に1つずつ戻る。

        回復中のチャージは常に1つだけで、1つ回復し終えた時点から次が始まる。
        """
        recasts = RecastManager()
        recasts.start(self.Charged, 0)
        recasts.start(self.Charged, 1)

        self.assertEqual(self._charges(recasts, 7.9), 0)
        self.assertEqual(self._charges(recasts, 8.0), 1)
        self.assertEqual(self._charges(recasts, 15.9), 1)
        self.assertEqual(self._charges(recasts, 16.0), 2)

    def test_recast_blocks_even_with_charges_left(self):
        recasts = RecastManager()
        recasts.start(self.Charged, 0)

        self.assertFalse(recasts.ready(self.Charged, 0.5), "リキャスト中は使えない")
        self.assertTrue(recasts.ready(self.Charged, 1.0), "リキャスト明けは使える")

    def test_grant_charge_returns_a_charge_without_advancing_recast(self):
        recasts = RecastManager()
        recasts.start(self.Charged, 0)
        recasts.start(self.Charged, 0)
        self.assertEqual(self._charges(recasts, 0), 0)

        recasts.grant_charge(self.Charged, 0)
        self.assertEqual(self._charges(recasts, 0), 1)

    @staticmethod
    def _charges(recasts, now):
        return recasts.snapshot(now)["charged"]["charges"]


class RecastSpeedInvariantTest(unittest.TestCase):
    """リキャスト速度（FinalStat.recast_speed）による短縮の性質。

    データの数値ではなく「速度が残作業量をどう消化するか」を見るので、
    スキルの値を調整しても落ちない。
    """

    class Slow(Skill):
        name = "slow"
        recast = 3

    class Charged(Skill):
        name = "charged"
        recast = 1
        charge_time = 8
        max_charges = 2

    @staticmethod
    def _at_speed(speed):
        recasts = RecastManager()
        recasts.rate_provider = lambda skill: speed
        return recasts

    @staticmethod
    def _charges(recasts, now):
        return recasts.snapshot(now)["charged"]["charges"]

    def test_constant_speed_matches_the_speed_model(self):
        """速度が一定なら、明けるまでの時間は SpeedModel.apply と一致する。"""
        for speed in (0.0, 0.5, 1.0, 3.0):
            with self.subTest(speed=speed):
                recasts = self._at_speed(speed)
                recasts.start(self.Slow, 0)
                expected = SpeedModel.apply(self.Slow.recast, speed)

                self.assertFalse(recasts.ready(self.Slow, expected - 1e-6))
                self.assertTrue(recasts.ready(self.Slow, expected))

    def test_speed_change_applies_to_a_recast_already_in_flight(self):
        """進行中のリキャストにも遡って効く（バフが途中で乗るケース）。

        recast=3 を等倍で1秒進めた時点で残り2秒。そこで速度+1.0（＝2倍速）にすると
        残りは1秒で消化されるので、合計2秒で明ける。
        """
        speed = 0.0
        recasts = RecastManager()
        recasts.rate_provider = lambda skill: speed
        recasts.start(self.Slow, 0)

        recasts.advance(1.0)      # 速度が変わる瞬間に積分を確定させる（BuffManager の役目）
        speed = 1.0

        self.assertFalse(recasts.ready(self.Slow, 1.9))
        self.assertTrue(recasts.ready(self.Slow, 2.0))

    def test_speed_loss_stops_accelerating_the_remainder(self):
        """バフが切れたら、そこから先は等倍に戻る（短縮は遡って取り消されない）。

        2倍速で1秒進めると3秒中2秒分が済み、残り1秒。等倍に戻せば更に1秒かかる。
        """
        speed = 1.0
        recasts = RecastManager()
        recasts.rate_provider = lambda skill: speed
        recasts.start(self.Slow, 0)

        recasts.advance(1.0)
        speed = 0.0

        self.assertFalse(recasts.ready(self.Slow, 1.9))
        self.assertTrue(recasts.ready(self.Slow, 2.0))

    def test_speed_applies_to_charge_recovery_too(self):
        """短縮率はチャージ回復にも同率で効く（逐次回復のまま半分の時間になる）。"""
        recasts = self._at_speed(1.0)
        recasts.start(self.Charged, 0)
        recasts.start(self.Charged, 0.5)   # 等倍での t=1 に相当

        # 等倍なら t=8 / t=16 で戻るところが、2倍速なので t=4 / t=8 になる
        self.assertEqual(self._charges(recasts, 3.9), 0)
        self.assertEqual(self._charges(recasts, 4.0), 1)
        self.assertEqual(self._charges(recasts, 7.9), 1)
        self.assertEqual(self._charges(recasts, 8.0), 2)

    def test_reduce_is_measured_in_base_time(self):
        """reduce() の固定秒短縮は基準時間で数える（速度の割り増しを受けない）。"""
        recasts = self._at_speed(1.0)
        recasts.start(self.Slow, 0)
        recasts.reduce(self.Slow, 1.0, 0)   # 残り 3 → 2（基準時間）

        # 残り2秒分を2倍速で消化するので1秒で明ける
        self.assertFalse(recasts.ready(self.Slow, 0.9))
        self.assertTrue(recasts.ready(self.Slow, 1.0))

    def test_buff_grants_recast_speed_through_the_simulator(self):
        """バフ経由で recast_speed を積むと、実際にリキャストが速く回る。

        RecastManager 単体ではなく Simulator/BuffManager/StatCalculator を通した経路。
        """
        class Hasten(Modifier):
            def modify_active_final(self, context):
                context.final_stat.recast_speed += 1.0

        def remaining_after(buffed):
            simulator = Simulator(_plain_crimson())
            skill = simulator.character.skill("ignition")   # recast=45（十分に長いもの）
            simulator.state.recasts.start(skill, 0)
            if buffed:
                simulator.buff_manager.add(Hasten(), 100)
            simulator.state.advance(1.0)
            return simulator.state.recasts.remaining(skill, simulator.state.time)

        plain, hastened = remaining_after(False), remaining_after(True)
        # 2倍速なら、1秒後の残りは「残作業量が半分・消化も倍速」で1/4になる
        self.assertAlmostEqual(hastened, (plain - 1.0) / 2, places=9)
        self.assertLess(hastened, plain)


class RecastNeutralBuffTest(unittest.TestCase):
    """「リキャスト速度を変えない」と宣言したバフ（`Modifier.affects_recast_speed = False`）の
    宣言が正しいこと。

    宣言を無視して、どのバフの増減でもリキャスト速度を求め直した実行と、結果が
    ビット単位で同じになるかを見る（宣言が間違っていると、リキャストの進みが変わって
    ヒット数やダメージがずれる）。宣言のあるバフを使うシナリオは全シナリオに入っている。
    """

    def _run(self, scenario, trust, **kwargs):
        previous = BuffManager.trust_recast_neutral
        BuffManager.trust_recast_neutral = trust
        try:
            return scenario.run(**kwargs).result
        finally:
            BuffManager.trust_recast_neutral = previous

    def test_declaration_does_not_change_results(self):
        modes = [dict(expected_damage=True)] + [dict(seed=seed) for seed in range(3)]
        for scenario in ALL_SCENARIOS:
            for kwargs in modes:
                with self.subTest(scenario=scenario.id, **kwargs):
                    trusted = self._run(scenario, True, **kwargs)
                    ignored = self._run(scenario, False, **kwargs)
                    self.assertEqual(trusted.total_damage, ignored.total_damage)
                    self.assertEqual(trusted.skill_damage, ignored.skill_damage)


class EquipmentInvariantTest(unittest.TestCase):
    """装備システムの性質。

    tables.py の仮値が実データに差し替わっても落ちないよう、具体的な数値ではなく
    「集約が純粋な足し算であること」「規則どおり弾かれること」だけを見る。
    """

    # -- 集約が壊れていないこと ------------------------------------------

    def test_building_does_not_mutate_the_shared_stat(self):
        """装備の集約が BARE_STAT を書き換えないこと。

        BARE_STAT はモジュールレベルの共有インスタンスなので、破壊すると
        同一プロセスで2つ目の Character を組んだ時点で値が二重に積まれる。
        """
        before = dataclasses.replace(BARE_STAT)

        twin_striker_crimson.build_character()
        twin_striker_crimson.build_character()

        self.assertEqual(BARE_STAT, before, "共有の CharacterStat が書き換えられている")

    def test_repeated_builds_produce_the_same_stat(self):
        first = twin_striker_crimson.build_character().stat
        second = twin_striker_crimson.build_character().stat
        self.assertEqual(first, second)

    def test_no_equipment_leaves_the_stat_untouched(self):
        """装備を着けないビルドは、装備システム導入前と同じステータスになる。"""
        character = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        ).stat(BASE_STAT).build()
        self.assertEqual(character.stat, BASE_STAT)

    def test_contributions_match_the_applied_delta(self):
        """contributions() の値が、実際に CharacterStat へ入った差分と一致すること。

        最適化は「シミュレータを回さずに合計ステータスを見る」ためにこの等式に依存する。
        """
        character = twin_striker_crimson.build_character()
        contributions = character.equipment.contributions(character.job)

        self.assertTrue(contributions, "装備の寄与が空になっている")

        for field, value in contributions.items():
            with self.subTest(field=field):
                self.assertAlmostEqual(
                    getattr(character.stat, field),
                    getattr(BARE_STAT, field) + value,
                    places=9,
                )

    def test_untouched_fields_stay_at_the_bare_value(self):
        from game_data.equipment.refinement import with_attack_floor
        character = twin_striker_crimson.build_character()
        touched = set(character.equipment.contributions(character.job))
        touched |= set(refinement_contributions(dict(twin_striker_crimson.REFINEMENT), character.job))

        # 装備・精錬を積む前の素のステータスはシナリオの STAT（BARE_STAT に耐久力を入れたもの）
        for field in dataclasses.fields(BARE_STAT):
            if field.name in touched:
                continue
            with self.subTest(field=field.name):
                self.assertEqual(
                    getattr(character.stat, field.name),
                    getattr(with_attack_floor(twin_striker_crimson.STAT), field.name),   # 精錬攻撃力の下限
                )

    # -- ジョブによる振り分け --------------------------------------------

    def test_main_stat_and_attack_route_by_job(self):
        """メインステータスは job.main_stat へ、武器攻撃力は job.damage_type 側へ入る。"""
        weapon = make_equipment("weapon", 260, ("crit", "luck", "mastery"))

        magic = self._character(MAGIC_JOB, weapon)          # intellect / magic
        physical = self._character(TWIN_STRIKER_CRIMSON, weapon)    # strength / physical

        base = tables.base_values(KYOKU, EquipmentSlot.WEAPON, 260, "intellect")

        self.assertEqual(magic.stat.intellect, BARE_STAT.intellect + base.main_stat)
        self.assertEqual(magic.stat.atk_magic, BARE_STAT.atk_magic + base.attack)
        self.assertEqual(magic.stat.strength, BARE_STAT.strength)
        self.assertEqual(magic.stat.atk, BARE_STAT.atk)

        self.assertEqual(physical.stat.strength, BARE_STAT.strength + base.main_stat)
        self.assertEqual(physical.stat.atk, BARE_STAT.atk + base.attack)
        self.assertEqual(physical.stat.intellect, BARE_STAT.intellect)
        self.assertEqual(physical.stat.atk_magic, BARE_STAT.atk_magic)

    def test_defense_value_depends_on_the_main_stat(self):
        """防御力は行き先のフィールドは同じだが、値がメインステータスの種類で変わる。"""
        head = make_equipment("head", 260, ("luck", "mastery", "crit"))

        magic = self._character(MAGIC_JOB, head)            # intellect
        physical = self._character(TWIN_STRIKER_CRIMSON, head)      # strength

        self.assertGreater(magic.stat.defense, 0)
        self.assertNotEqual(magic.stat.defense, physical.stat.defense)

    # -- レアステータスが最後まで届くこと --------------------------------

    def test_rare_stat_reaches_the_final_stat(self):
        """「詠唱速度アップ」が FinalStat.chant_speed に届くこと。

        CharacterStat → WorkingStat の写し忘れ（StatCalculator.build_working）は
        ゴールデン値では検出できない（装備を着けたシナリオの値が黙って下がるだけ）。
        """
        plain = make_equipment("head", 260, ("luck", "mastery", "crit"))
        hastened = plain.with_rare_stat("chant_speed_up")

        before = _final_stat(self._character(MAGIC_JOB, plain))
        after = _final_stat(self._character(MAGIC_JOB, hastened))

        expected = tables.rare_stat_value(hastened.rare_stat, 260)
        self.assertAlmostEqual(
            after.chant_speed - before.chant_speed, expected, places=9
        )

    def test_hp_rare_stat_reaches_the_final_stat(self):
        """防具の「HP上限アップ」が FinalStat.hp に届くこと。

        率ではなく実数で加算される唯一のレアステータスで、行き先も速度や倍率ではなく
        HP の式の「加算値」なので、写し忘れの経路が他と別。
        """
        plain = make_equipment("head", 260, ("luck", "mastery", "crit"))
        tough = plain.with_rare_stat("max_hp_up")

        before = self._character(MAGIC_JOB, plain)
        after = self._character(MAGIC_JOB, tough)

        # 加算値は括弧の内側なので乗算値の分だけ増える
        expected = tables.rare_stat_value(tough.rare_stat, 260) * (
            1 + _working_stat(before).hp_up
        )
        self.assertAlmostEqual(
            _final_stat(after).hp - _final_stat(before).hp, expected, places=6
        )

    def test_rare_stat_level_restriction_is_honored(self):
        """レアステータスはレベルでも制限できる（機構が生きているかを見る）。

        実データには今のところレベル制限のあるレアステータスが無いので、
        ここで作った RareStat で機構だけを検証する。
        """
        high_only = RareStat(
            name="test_only", display_name="テスト用", field="dmg_bonus",
            base_value=0.05, allowed_slots=(EquipmentSlot.HEAD,),
            allowed_levels=(260,),
        )

        self.assertTrue(high_only.allows(EquipmentSlot.HEAD, "intellect", 260))
        self.assertFalse(high_only.allows(EquipmentSlot.HEAD, "intellect", 240))

        with self.assertRaises(ValueError):
            make_equipment(
                "head", 240, ("luck", "mastery", "crit"), rare_stat=high_only
            ).validate("intellect")

    # -- レベルによる伸び --------------------------------------------------

    def test_level_scales_stats_at_different_rates(self):
        """レベルによる伸び方はステータスの種類ごとに違う。

        「レベル」は1つの倍率で全部が伸びる、という以前の実装は誤り。
        """
        low = tables.base_values(KYOKU, EquipmentSlot.WEAPON, 220, "intellect")
        high = tables.base_values(KYOKU, EquipmentSlot.WEAPON, 260, "intellect")

        main_stat_growth = high.main_stat / low.main_stat
        attack_growth = high.attack / low.attack
        sub_stat_growth = (
            tables.sub_stat_value(KYOKU, EquipmentSlot.WEAPON, 260, 0)
            / tables.sub_stat_value(KYOKU, EquipmentSlot.WEAPON, 220, 0)
        )

        self.assertNotAlmostEqual(main_stat_growth, attack_growth, places=3)
        self.assertNotAlmostEqual(main_stat_growth, sub_stat_growth, places=3)

    # -- 武器は他部位と扱いが違う ------------------------------------------

    def test_weapon_has_no_excluded_sub_stat(self):
        """武器には「1種出現しない」規則が無い（他部位で弾かれる組が武器では通る）。"""
        for main_stat in ("strength", "agility", "intellect"):
            with self.subTest(main_stat=main_stat):
                self.assertIsNone(
                    tables.excluded_sub_stat(EquipmentSlot.WEAPON, main_stat)
                )
                self.assertEqual(
                    len(tables.allowed_sub_stats(
                        KYOKU, 0, EquipmentSlot.WEAPON, main_stat)),
                    len(SubStat),
                )

        # intellect の頭部では会心が出ないが、武器なら選べる
        excluded = tables.excluded_sub_stat(EquipmentSlot.HEAD, "intellect")
        with self.assertRaises(ValueError):
            make_equipment("head", 260, (excluded, "luck", "mastery")).validate("intellect")
        make_equipment("weapon", 260, (excluded, "luck", "mastery")).validate("intellect")

    def test_weapon_sub_stats_are_double_the_armor_ones(self):
        """武器の進化ステータスは防具のちょうど2倍（極）。"""
        for stage in KYOKU.stages:
            with self.subTest(stage=stage):
                self.assertEqual(
                    tables.sub_stat_value(KYOKU, EquipmentSlot.WEAPON, 260, stage),
                    2 * tables.sub_stat_value(KYOKU, EquipmentSlot.HEAD, 260, stage),
                )

    def test_weapon_main_stat_is_not_doubled(self):
        """メインステータスは武器も防具も同じ（部位倍率を全部に掛ける実装への逆戻り検出）。"""
        weapon = tables.base_values(KYOKU, EquipmentSlot.WEAPON, 260, "intellect")
        head = tables.base_values(KYOKU, EquipmentSlot.HEAD, 260, "intellect")

        self.assertEqual(weapon.main_stat, head.main_stat)
        self.assertEqual(weapon.season_strength, head.season_strength)
        self.assertEqual(weapon.defense, 0, "武器は防御力を持たない")
        self.assertEqual(head.attack, 0, "武器以外は攻撃力を持たない")

    def test_kyomou_first_two_stages_are_equal(self):
        """虚妄のステータス1と2は等しい（型で固定される2つの値が同額）。"""
        for level in KYOMOU.allowed_levels:
            with self.subTest(level=level):
                self.assertEqual(
                    tables.sub_stat_value(KYOMOU, EquipmentSlot.HEAD, level, 0),
                    tables.sub_stat_value(KYOMOU, EquipmentSlot.HEAD, level, 1),
                )

    def test_kyomou_recast_stage_is_not_a_fixed_ratio_of_the_others(self):
        """虚妄の改鋳ステータス（段2）は本体（段0）と別のレベル刻みで上がる。

        240/250 が共に 711、260/265/270 が共に 900 なので、段0に対する比はレベルで
        変わる。「基準値×段の比率」で導く実装へ戻すと表せなくなるので、その逆戻りを
        ここで検出する。
        """
        ratios = {
            round(
                tables.sub_stat_value(KYOMOU, EquipmentSlot.HEAD, level, 2)
                / tables.sub_stat_value(KYOMOU, EquipmentSlot.HEAD, level, 0),
                6,
            )
            for level in KYOMOU.allowed_levels
        }

        self.assertGreater(len(ratios), 1, "段2が段0の一定比になっている")

    # -- 種別（極/匠/虚妄/レイド武器）--------------------------------------

    def test_each_kind_chooses_its_own_number_of_sub_stats(self):
        """極=3・匠=2・虚妄=1・レイド武器=0。個数が合わない装備は弾かれる。"""
        expected = {KYOKU: 3, TAKUMI: 2, KYOMOU: 1, RAID: 0}

        for kind, count in expected.items():
            with self.subTest(kind=kind.name):
                self.assertEqual(len(kind.chosen_stages), count)

                legal = _legal_piece(kind.allowed_slots[0], "intellect", kind)
                legal.validate("intellect")

                # 段が1つ多い/少ないものは弾かれる
                broken = dataclasses.replace(
                    legal, sub_stats=legal.sub_stats + (SubStat.CRIT,)
                )
                with self.assertRaises(ValueError):
                    broken.validate("intellect")

    def test_takumi_has_no_second_sub_stat(self):
        """匠にはステータス2の段が無く、その分の値も出ない。"""
        self.assertNotIn(1, TAKUMI.stages)

        with self.assertRaises(ValueError):
            tables.sub_stat_value(TAKUMI, EquipmentSlot.HEAD, 260, 1)

    def test_raid_weapon_has_no_recast_sub_stat(self):
        """レイド武器は改鋳ステータス（段2）を持たない。"""
        self.assertNotIn(2, RAID.stages)

        with self.assertRaises(ValueError):
            tables.sub_stat_value(RAID, EquipmentSlot.WEAPON, 270, 2)

    def test_declared_stages_all_have_a_value(self):
        """段構成（EquipmentKind）と数値（tables）は別物なので食い違いうる。"""
        for kind in EQUIPMENT_KINDS:
            slot = kind.allowed_slots[0]
            # 一番上のレベルで見る（S2 の蒼海100 はステータス1・2の値が無い＝0）
            level = kind.allowed_levels[-1]
            for stage in kind.stages:
                with self.subTest(kind=kind.name, stage=stage):
                    self.assertGreater(
                        tables.sub_stat_value(kind, slot, level, stage), 0
                    )

    def test_declared_levels_all_have_values(self):
        """`allowed_levels` と `LEVEL_VALUES` も別物なので食い違いうる。"""
        for kind in EQUIPMENT_KINDS:
            for level in kind.allowed_levels:
                with self.subTest(kind=kind.name, level=level):
                    values = tables.level_values(kind, level)
                    self.assertGreater(values.main_stat, 0)

    def test_takumi_first_sub_stat_ignores_the_exclusion(self):
        """匠のステータス1は「1種出現しない」規則を受けない（極では弾かれる組が通る）。"""
        excluded = tables.excluded_sub_stat(EquipmentSlot.HEAD, "intellect")

        with self.assertRaises(ValueError):
            make_equipment("head", 260, (excluded, "crit", "luck")).validate("intellect")

        make_equipment(
            "head", 260, (excluded, "crit"), kind="takumi"
        ).validate("intellect")

    def test_kyoku_first_two_sub_stats_cannot_be_the_same(self):
        with self.assertRaises(ValueError):
            make_equipment("head", 260, ("luck", "luck", "crit")).validate("intellect")

        # ステータス3は規則を受けないので、1や2と同じでよい（同じフィールドに加算される）
        make_equipment("head", 260, ("luck", "mastery", "luck")).validate("intellect")

    def test_kyomou_takes_no_rare_stat(self):
        with self.assertRaises(ValueError):
            make_equipment(
                "head", 260, ("crit",), kind="kyomou", rare_stat="chant_speed_up"
            ).validate("intellect")

    def test_raid_weapon_rare_stat_is_chosen_from_job_candidates(self):
        """レイド武器のレアステータスは、その型の5候補からだけ選べる。"""
        icicle_id = MAGIC_JOB.id

        # 氷牙型の候補（会心ダメージ）は選べる
        make_equipment(
            "weapon", 270, kind="raid", rare_stat="raid_crit_damage_up"
        ).validate("intellect", icicle_id)

        # 霜天型の候補（詠唱速度）は氷牙型では選べない
        with self.assertRaises(ValueError):
            make_equipment(
                "weapon", 270, kind="raid", rare_stat="raid_chant_speed_up"
            ).validate("intellect", icicle_id)

        # 極/匠用のレアステータスはレイド武器では選べない（型が分からなくても弾く）
        for job_id in (icicle_id, None):
            with self.subTest(job_id=job_id):
                with self.assertRaises(ValueError):
                    make_equipment(
                        "weapon", 270, kind="raid", rare_stat="weapon_matk_up"
                    ).validate("intellect", job_id)

        # 逆にレイド武器用のレアステータスは極の武器には付けられない
        with self.assertRaises(ValueError):
            make_equipment(
                "weapon", 260, ("crit", "luck", "mastery"),
                rare_stat="raid_crit_damage_up",
            ).validate("intellect", icicle_id)

    def test_kind_slot_restriction_is_enforced(self):
        """虚妄は防具のみ・レイド武器は武器のみ。"""
        make_equipment("bracelet_left", 260, ("crit",), kind="kyomou").validate("intellect")
        with self.assertRaises(ValueError):
            make_equipment("ring", 260, ("crit",), kind="kyomou").validate("intellect")

        make_equipment("weapon", 270, kind="raid").validate("intellect")
        with self.assertRaises(ValueError):
            make_equipment("head", 270, kind="raid").validate("intellect")

    def test_kind_level_restriction_is_enforced(self):
        """種別ごとに存在するレベルが違う。"""
        with self.assertRaises(ValueError):
            make_equipment("head", 220, ("crit",), kind="kyomou").validate("intellect")
        with self.assertRaises(ValueError):
            make_equipment("weapon", 260, kind="raid").validate("intellect")
        with self.assertRaises(ValueError):
            make_equipment("head", 270, ("luck", "mastery", "crit")).validate("intellect")

    def test_kyomou_fixed_sub_stats_resolve_by_job_type(self):
        """虚妄のステータス1・2は型で決まるので、同じ装備でもジョブが違えば行き先が変わる。"""
        piece = make_equipment("head", 260, ("versatility",), kind="kyomou")

        for job in (MAGIC_JOB, TWIN_STRIKER_CRIMSON):
            with self.subTest(job=job.id):
                fixed = tables.fixed_sub_stats(job.id)
                contributions = equipment_set(piece).contributions(job)

                for stage, sub in enumerate(fixed):
                    expected = tables.sub_stat_value(
                        KYOMOU, EquipmentSlot.HEAD, 260, stage
                    )
                    self.assertGreaterEqual(contributions[sub.field], expected)

        icicle = equipment_set(piece).contributions(MAGIC_JOB)
        crimson = equipment_set(piece).contributions(TWIN_STRIKER_CRIMSON)
        self.assertNotEqual(
            {f: v for f, v in icicle.items() if f.endswith("_raw")},
            {f: v for f, v in crimson.items() if f.endswith("_raw")},
            "型が違っても固定サブステータスの行き先が同じになっている",
        )

    def test_only_the_chosen_raid_rare_stat_reaches_final_stat(self):
        """レイド武器のレアステータスは、選んだ1種だけが FinalStat へ届く。"""
        plain = _final_stat(self._character(MAGIC_JOB))

        crit = _final_stat(self._character(MAGIC_JOB, make_equipment(
            "weapon", 270, kind="raid", rare_stat="raid_crit_damage_up")))
        damage = _final_stat(self._character(MAGIC_JOB, make_equipment(
            "weapon", 270, kind="raid", rare_stat="raid_damage_up")))

        # 会心ダメージを選べば会心ダメージだけが上がる（残り4種は乗らない）
        self.assertGreater(crit.dmg_crit, plain.dmg_crit)
        self.assertAlmostEqual(crit.dmg_bonus, plain.dmg_bonus, places=9)
        self.assertAlmostEqual(crit.ice_element_bonus, plain.ice_element_bonus, places=9)

        # 別の候補を選べば上がる項目も変わる
        self.assertGreater(damage.dmg_bonus, plain.dmg_bonus)
        self.assertAlmostEqual(damage.dmg_crit, plain.dmg_crit, places=9)

        # 霜天型でしか選べない詠唱速度は、その型でだけ乗る
        frostbeam = _final_stat(self._character(FROSTBEAM_JOB, make_equipment(
            "weapon", 270, kind="raid", rare_stat="raid_chant_speed_up")))
        self.assertGreater(
            frostbeam.chant_speed,
            _final_stat(self._character(FROSTBEAM_JOB)).chant_speed,
        )

    def test_raid_rare_stat_is_optional(self):
        """付けなくても組める（極/匠と同じく未指定は「無し」）。"""
        weapon = make_equipment("weapon", 270, kind="raid")
        weapon.validate("intellect", MAGIC_JOB.id)

        plain = _final_stat(self._character(MAGIC_JOB))
        bare = _final_stat(self._character(MAGIC_JOB, weapon))
        self.assertAlmostEqual(bare.dmg_crit, plain.dmg_crit, places=9)
        self.assertAlmostEqual(bare.dmg_bonus, plain.dmg_bonus, places=9)

    def test_fixed_sub_stats_are_distinct(self):
        """「ステータス1と2は被らない」は、固定される側でも成り立つ。"""
        for job_id, pair in tables.FIXED_SUB_STATS.items():
            with self.subTest(job=job_id):
                self.assertEqual(len(pair), 2)
                self.assertIsNot(pair[0], pair[1])

    def test_every_job_has_fixed_sub_and_rare_stats(self):
        for job in ALL_JOBS:
            with self.subTest(job=job.id):
                tables.fixed_sub_stats(job.id)
                choices = tables.job_rare_stat_choices(job.id)
                self.assertTrue(choices)
                # 候補が重複していると「5種から1つ」の意味が崩れる
                self.assertEqual(len(set(choices)), len(choices))

    def test_unregistered_job_type_is_rejected(self):
        """虚妄/レイド武器を着けたのに型が未登録なら、黙って 0 にせずエラーにする。"""
        for lookup in (tables.fixed_sub_stats, tables.job_rare_stat_choices):
            with self.subTest(lookup=lookup.__name__):
                with self.assertRaises(ValueError) as caught:
                    lookup("no_such_job")
                self.assertIn("available:", str(caught.exception))

    # -- 選択の規則 ------------------------------------------------------

    def test_exactly_one_sub_stat_is_excluded_for_restricted_stages(self):
        """規則を受ける段（極のステータス1・2）では5種のうち1種だけが出現しない。

        武器にはこの規則が無いので対象外（test_weapon_has_no_excluded_sub_stat を参照）。
        """
        for main_stat in ("strength", "agility", "intellect"):
            for slot in EQUIPMENT_SLOTS:
                if slot is EquipmentSlot.WEAPON:
                    continue
                with self.subTest(main_stat=main_stat, slot=slot.value):
                    allowed = tables.allowed_sub_stats(KYOKU, 0, slot, main_stat)
                    excluded = tables.excluded_sub_stat(slot, main_stat)

                    self.assertEqual(len(allowed), len(SubStat) - 1)
                    self.assertIsNotNone(excluded, "除外ステータスが未定義")
                    self.assertNotIn(excluded, allowed)

    def test_free_stages_allow_every_sub_stat(self):
        """ステータス3は種別を問わず自由。匠のステータス1も自由。"""
        for kind, stage in ((KYOKU, 2), (TAKUMI, 0), (TAKUMI, 2), (KYOMOU, 2)):
            for slot in EQUIPMENT_SLOTS:
                with self.subTest(kind=kind.name, stage=stage, slot=slot.value):
                    self.assertEqual(
                        len(tables.allowed_sub_stats(kind, stage, slot, "intellect")),
                        len(SubStat),
                    )

    def test_every_slot_can_be_filled_with_a_legal_piece(self):
        """各種別が着けられる部位すべてについて、allowed_* だけで装備を組めること。

        テーブルの取りこぼし（レアステータスが1つも付けられない部位など）を検出する。
        """
        for main_stat in ("intellect", "strength"):
            for kind in EQUIPMENT_KINDS:
                level = kind.allowed_levels[-1]
                for slot in kind.allowed_slots:
                    with self.subTest(main_stat=main_stat, kind=kind.name,
                                      slot=slot.value):
                        piece = _legal_piece(slot, main_stat, kind, level)

                        job_id = _JOB_ID_BY_MAIN_STAT[main_stat]
                        # S4 の金品質の極の武器はステータス1・2がクラスの型の組で決まる
                        pairs = tables.weapon_sub_stat_pairs(kind, slot, level, piece.quality, job_id)
                        if pairs is not None:
                            self.assertTrue(pairs, "ステータス1・2の組が1つも無い")
                            piece = piece.with_sub_stats(*pairs[0], *piece.sub_stats[2:])
                        if kind.rare_stat_source == RARE_WEAPON_MODS:
                            # 蒼海・暁光は武器改造の4枠（どの枠にも候補があり、①②は別々のもの）
                            mods = [tables.weapon_mod_choices(i, job_id) for i in range(tables.WEAPON_MOD_SLOTS)]
                            self.assertTrue(all(mods), "武器改造の候補が無い枠がある")
                            piece = piece.with_mods((mods[0][0], mods[1][1], mods[2][0], mods[3][0]))
                        elif kind.rare_stat_source != RARE_NONE:
                            rares = tables.allowed_rare_stats(
                                slot, main_stat, level, kind, job_id
                            )
                            self.assertTrue(rares, "レアステータスの候補が1つも無い")
                            piece = piece.with_rare_stat(rares[0])

                        piece.validate(main_stat, job_id)

    def test_illegal_equipment_is_rejected(self):
        cases = {
            "ステータス1と2が同じ": lambda: make_equipment(
                "head", 260, ("luck", "luck", "crit")),
            "出現しないステータス": lambda: make_equipment(
                "head", 260, ("crit", "luck", "mastery")),   # intellect の頭部は会心が出ない
            "部位に付けられないレアステータス": lambda: make_equipment(
                "head", 260, ("luck", "mastery", "crit"),
                rare_stat="weapon_matk_up"),                 # 武器専用
            "メインステータス違いのレアステータス": lambda: make_equipment(
                "weapon", 260, ("crit", "luck", "mastery"),
                rare_stat="weapon_atk_up"),                  # 物理専用
            "部位に埋め込めないジェム": lambda: make_equipment(
                "head", 260, ("luck", "mastery", "crit"),
                gem="main_stat_gem"),                        # 武器/護符専用
            "未知のレベル": lambda: make_equipment("head", 3, ("luck", "mastery", "crit")),
            "サブステータスが4つ": lambda: make_equipment(
                "head", 260, ("luck", "mastery", "crit", "versatility")),
            "虚妄なのに3つ指定": lambda: make_equipment(
                "head", 260, ("luck", "mastery", "crit"), kind="kyomou"),
            "虚妄にレアステータス": lambda: make_equipment(
                "head", 260, ("crit",), kind="kyomou", rare_stat="chant_speed_up"),
            "虚妄を着けられない部位に": lambda: make_equipment(
                "ring", 260, ("crit",), kind="kyomou"),
            "レイド武器を武器以外に": lambda: make_equipment("head", 270, kind="raid"),
            "レイド武器に極のレアステータス": lambda: make_equipment(
                "weapon", 270, kind="raid", rare_stat="weapon_matk_up"),
            "極にレイド武器のレアステータス": lambda: make_equipment(
                "weapon", 260, ("crit", "luck", "mastery"),
                rare_stat="raid_crit_damage_up"),
            "その種別に無いレベル": lambda: make_equipment("weapon", 260, kind="raid"),
        }

        for label, make in cases.items():
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    make().validate("intellect")

    def test_unknown_names_list_the_valid_ones(self):
        for make in (lambda: make_equipment("no_such_slot", 260),
                     lambda: make_equipment("head", 260, ("no_such_stat",)),
                     lambda: make_equipment("head", 260, rare_stat="no_such_rare"),
                     lambda: make_equipment("head", 260, gem="no_such_gem"),
                     lambda: make_equipment("head", 260, kind="no_such_kind"),
                     lambda: make_equipment("head", 250, ("crit",), kind="kyomou",
                                            series="no_such_series")):
            with self.assertRaises(ValueError) as caught:
                make()
            self.assertIn("available:", str(caught.exception))

    def test_same_slot_cannot_be_equipped_twice(self):
        subs = ("luck", "mastery", "crit")
        builder = _magic_builder().equip("head", 260, subs)

        with self.assertRaises(ValueError):
            builder.equip("head", 260, subs)

        with self.assertRaises(ValueError):
            equipment_set(make_equipment("head", 260), make_equipment("head", 240))

    def test_bracelets_are_independent_slots(self):
        """腕輪-左/右は別部位なので、両方に装備できる。"""
        pieces = equipment_set(
            make_equipment("bracelet_left", 260),
            make_equipment("bracelet_right", 260),
        )
        self.assertEqual(len(pieces.pieces), 2)

    def test_with_piece_replaces_without_mutating(self):
        """最適化が変種を作る経路（元の一式が変わらないこと）。"""
        original = equipment_set(
            make_equipment("head", 260, ("crit", "luck", "fast"))
        )
        variant = original.with_piece(
            make_equipment("head", 260, ("luck", "crit", "fast"))
        )

        self.assertEqual(len(variant.pieces), 1)
        self.assertNotEqual(original, variant)
        self.assertEqual(original.piece(EquipmentSlot.HEAD).sub_stats[0], SubStat.CRIT)

    # -- セット効果 ------------------------------------------------------

    def test_set_bonuses_activate_at_their_piece_thresholds(self):
        """セット効果は必要部位数に達したときだけ出る（部位数を1つずつ増やして確認）。"""
        slots = ("head", "body", "arms", "legs")
        for series in EQUIPMENT_SERIES:
            thresholds = sorted(bonus.pieces for bonus in series.bonuses)
            for count in range(len(slots) + 1):
                equipment = equipment_set(*[
                    self._kyomou(slot, series.name) for slot in slots[:count]
                ])
                expected = sum(1 for t in thresholds if count >= t)
                self.assertEqual(
                    len(equipment.set_modifiers()), expected,
                    f"{series.name} を {count} 部位",
                )

    def test_series_are_counted_independently(self):
        """別シリーズの部位は同じ数に数えない（2+2 は 4部位効果を出さない）。"""
        equipment = equipment_set(
            self._kyomou("head", "genmu"),
            self._kyomou("body", "genmu"),
            self._kyomou("arms", "kyoshoku"),
            self._kyomou("legs", "kyoshoku"),
        )
        modifiers = equipment.set_modifiers()

        # 型ごとのセット効果を持つので、2部位効果の数はシリーズあたり1つとは限らない
        expected = sum(len(series.active_bonuses(2)) for series in (GENMU, KYOSHOKU))
        self.assertEqual(len(modifiers), expected)
        four_piece = {
            id(b.modifier) for series in (GENMU, KYOSHOKU) for b in series.bonuses if b.pieces >= 4
        }
        self.assertFalse(any(id(m) in four_piece for m in modifiers), "2+2 で4部位効果が出ている")
        for series in (GENMU, KYOSHOKU):
            self.assertTrue(
                any(m is series.bonuses[0].modifier for m in modifiers),
                f"{series.name} の2部位効果が出ていない",
            )

    def test_series_is_optional_and_gives_no_set_modifiers(self):
        """シリーズ未指定の装備はセット効果を持たない（既存の定義が影響を受けない）。"""
        equipment = equipment_set(*[
            make_equipment(slot, 250, ("crit",), kind="kyomou")
            for slot in ("head", "body", "arms", "legs")
        ])

        self.assertEqual(equipment.set_modifiers(), ())

    def test_series_does_not_change_the_numeric_contributions(self):
        """シリーズは数値に一切影響しない（効くのはセット効果だけ）。

        ここが崩れると、セット効果が素の足し算に混ざって
        `test_contributions_match_the_applied_delta` の等式が意味を失う。
        """
        plain = equipment_set(make_equipment("head", 250, ("crit",), kind="kyomou"))
        with_series = equipment_set(self._kyomou("head", "genmu"))

        self.assertEqual(
            plain.contributions(TWIN_STRIKER_CRIMSON),
            with_series.contributions(TWIN_STRIKER_CRIMSON),
        )

    def test_series_must_belong_to_the_kind(self):
        """その種別に無いシリーズは黙って無視せず弾く。"""
        with self.assertRaises(ValueError) as caught:
            make_equipment(
                "head", 260, ("crit", "luck", "fast"), series="genmu"
            ).validate("strength")
        self.assertIn("available:", str(caught.exception))

    def test_set_modifiers_reach_gather_modifiers(self):
        """セット効果が Character 経由で Modifier のディスパッチに載る。"""
        pieces = [
            self._kyomou(slot, "kyoshoku")
            for slot in ("head", "body", "arms", "legs")
        ]
        character = self._character(TWIN_STRIKER_CRIMSON, *pieces)
        state = BattleState.from_character(character)
        gathered = gather_modifiers(character, NO_SKILL, state)

        self.assertTrue(character.equipment_modifiers)
        for modifier in character.equipment_modifiers:
            self.assertIn(modifier, gathered)

    # -- ヘルパー --------------------------------------------------------

    @staticmethod
    def _kyomou(slot, series):
        return make_equipment(slot, 250, ("crit",), kind="kyomou", series=series)

    @staticmethod
    def _character(job, *pieces):
        return (
            CharacterBuilder(
                job=job,
                pattern=NO_PSYCHOSCOPE,
                ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
            )
            .stat(BARE_STAT)
            .equipment(equipment_set(*pieces))
            .build()
        )


class ResourceInvariantTest(unittest.TestCase):
    """リソースの初期化、特に HP の算出と配線。

    HP = (加算値 + 耐久力 × 変換率) × (1 + 乗算値) は全ジョブ共通で、
    変換率だけが Job ごとに異なる。耐久力や変換率の実値が変わっても落ちないよう、
    具体的な数値ではなく式と配線だけを見る。
    """

    def test_hp_follows_formula(self):
        for scenario in ALL_SCENARIOS:
            with self.subTest(scenario=scenario.id):
                character = scenario.build()
                context = _stat_context(character)
                StatCalculator().build(context)
                expected = (
                    StatCalculator.HP_BASE
                    + context.working_stat.hp_bonus
                    + context.working_stat.endurance * character.job.endurance_to_hp_rate
                ) * (1 + context.working_stat.hp_up)
                self.assertAlmostEqual(context.final_stat.hp, expected)

    def test_hp_resource_starts_full_at_computed_maximum(self):
        for scenario in ALL_SCENARIOS:
            with self.subTest(scenario=scenario.id):
                character = scenario.build()
                hp = BattleState.from_character(character).resources.get("hp")
                self.assertAlmostEqual(hp.maximum, _final_stat(character).hp)
                self.assertEqual(hp.current, hp.maximum)

    def test_hp_multiplier_comes_from_modifiers(self):
        """乗算値は因子など Modifier 側から足せる（modify_raw で hp_up を加算）。"""
        character = twin_striker_crimson.SCENARIO.build()
        base = _hp_maximum(character)

        boosted = dataclasses.replace(
            character, factors=(*character.factors, _HpUpModifier(0.5))
        )
        self.assertAlmostEqual(_hp_maximum(boosted), base * 1.5)

    def test_hp_addend_comes_from_modifiers(self):
        """加算値も因子など Modifier 側から足せる（modify_raw で hp_bonus を加算）。

        固定値（HP_BASE）だけでなく上乗せ分の経路があること。加算値は括弧の内側に
        入るので、乗算値が乗っていればその分だけ増える。
        """
        character = twin_striker_crimson.SCENARIO.build()
        base = _hp_maximum(character)
        hp_up = _working_stat(character).hp_up

        boosted = dataclasses.replace(
            character, factors=(*character.factors, _HpBonusModifier(5000))
        )
        self.assertAlmostEqual(
            _hp_maximum(boosted), base + 5000 * (1 + hp_up)
        )

    def test_hp_without_endurance_is_base_only(self):
        """耐久力 0 なら HP は加算値だけになる（値が別経路から漏れていないこと）。

        モジュールのリンク効果は modify_raw で耐久力を足すので、
        「耐久力 0」を作るにはモジュールも外す必要がある。
        """
        character = twin_striker_crimson.SCENARIO.build()
        # 心相儀のノード・因子・映痕も耐久力を足すので外す
        bare = dataclasses.replace(
            character,
            stat=dataclasses.replace(character.stat, endurance=0),
            modules=[], factors=(), factor_modifiers=(), imprints=(), abilities=(),
        )
        self.assertAlmostEqual(
            _hp_maximum(bare),
            (StatCalculator.HP_BASE + _working_stat(bare).hp_bonus)
            * (1 + _working_stat(bare).hp_up),
        )

    def test_crimson_gauge_starts_empty(self):
        """表示はパーセント。上限は攻撃力×100（`test_s4_crimson`）で、0 から溜まる。"""
        state = BattleState.from_character(twin_striker_crimson.SCENARIO.build())
        gauge = state.resources.get("crimson_gauge")
        self.assertGreater(gauge.maximum, 0)
        self.assertEqual(gauge.current, 0)
        self.assertEqual(gauge.percent, 0)

    def test_explicit_maximum_is_not_overridden(self):
        """数値を書いてあるリソースは HP に引きずられない。"""
        for job in ALL_JOBS:
            for definition in job.resources:
                if definition.maximum is None:
                    continue
                with self.subTest(job=job.id, resource=definition.name):
                    self.assertEqual(
                        definition.resolved_maximum(12345), definition.maximum
                    )


class JobPassiveInvariantTest(unittest.TestCase):
    """Job.passives（型固有の常在機構）の配線。"""

    def test_job_passives_are_gathered(self):
        """パッシブは選択の余地なく gather_modifiers に載る（＝全フックが呼ばれる）。"""
        character = twin_striker_crimson.SCENARIO.build()
        gathered = gather_modifiers(
            character, NO_SKILL, BattleState.from_character(character)
        )
        for passive in character.job.passives:
            self.assertIn(passive, gathered)

    def test_passives_are_not_duplicated_by_scenarios(self):
        """パッシブはジョブ側の1経路だけから来る（装備等から二重に積まれない）。"""
        for scenario in ALL_SCENARIOS:
            with self.subTest(scenario=scenario.id):
                character = scenario.build()
                gathered = gather_modifiers(
                    character, NO_SKILL, BattleState.from_character(character)
                )
                for passive in character.job.passives:
                    self.assertEqual(
                        sum(1 for m in gathered if m is passive), 1
                    )


def _plain_crimson(abilities=True):
    """炎舞のビルドから、心相儀のノード・因子・映痕（と `abilities` ならアビリティも）を外したもの。

    ゲージ・リキャスト・HP を足す効果を持たない形で、式そのものを確かめるため。
    """
    character = twin_striker_crimson.build_character()
    character = dataclasses.replace(character, factors=(), factor_modifiers=(), imprints=())
    if abilities:
        character = dataclasses.replace(character, abilities=())
    return character


def _gauge_run(character, until=10):
    """ゲージが空のまま（開始状態を作らずに）標準のローテーションを `until` 秒回す（満タン・熱き戦意の前）。"""
    simulator = Simulator(character, expected_damage=True)
    simulator.execute_action(twin_striker_crimson.rotation())
    simulator.run(until=until)
    gauge = simulator.state.resources.get("crimson_gauge")
    assert gauge.current < gauge.maximum, "満タンになった（熱き戦意で溜まらなくなる）"
    return simulator


class CrimsonGaugeInvariantTest(unittest.TestCase):
    """与ダメージ→crimson_gauge の変換。

    RATE の値そのものは見ず、「率が FinalStat まで届くか」「稼いだ量が
    合計ダメージ×率と一致するか」という配線と式だけを見る。
    """

    def test_conversion_rate_reaches_the_final_stat(self):
        character = twin_striker_crimson.SCENARIO.build()
        self.assertAlmostEqual(
            _final_stat(character).crimson_gauge_rate,
            CrimsonGaugeConversion.RATE,
        )

    def test_recovery_bonus_multiplies_the_rate(self):
        """「回復効果+X%」は crimson_gauge_up に積めば率へ乗る（アビリティ用の口）。

        3項（率・回復効果・最終効果）は FinalStat に畳み込まれずに載っているので、
        実効値は crimson_gauge_conversion() で読む。
        """
        character = twin_striker_crimson.SCENARIO.build()
        base = _final_stat(character).crimson_gauge_conversion()

        boosted = dataclasses.replace(
            character, factors=(*character.factors, _CrimsonGaugeUpModifier(0.1))
        )
        self.assertAlmostEqual(
            _final_stat(boosted).crimson_gauge_conversion(), base * 1.1
        )

    def test_jobs_without_the_passive_convert_nothing(self):
        """率0のジョブへ漏れていないこと。"""
        for scenario in ALL_SCENARIOS:
            character = scenario.build()
            # 炎舞（シーズン違いも。S4 は変換の常在機構が別クラス）は除く
            if character.job.id == TWIN_STRIKER_CRIMSON.id:
                continue
            with self.subTest(scenario=scenario.id):
                self.assertEqual(_final_stat(character).crimson_gauge_rate, 0)

    def test_gauge_gains_a_share_of_the_damage_dealt(self):
        """稼いだ総量＝変換対象のダメージ×率、ゲージの現在値＝上限で頭打ちにしたもの。

        率は戦闘中に動きうるので、素の率と最大まで乗った率で挟んで見る。
        率が動かないビルドでの厳密一致は下の test_constant_rate_... が見る。
        ゲージが満タンになると熱き戦意に入って溜まらなくなるので、空から始めて満タンになる前（10秒）だけを見る。
        """
        simulator = _gauge_run(_plain_crimson())
        convertible = _convertible_damage(simulator.result)
        base = CrimsonGaugeConversion.RATE
        highest = _highest_crimson_gauge_rate(simulator.character)

        generated = simulator.result.resource_generated["crimson_gauge"]
        self.assertGreater(generated, 0)
        self.assertGreaterEqual(generated, convertible * base * (1 - 1e-9))
        self.assertLessEqual(generated, convertible * highest * (1 + 1e-9))

        # 現在値は「実際に入った量 − 実際に減った量」。generated との差が溢れた分。
        gauge = simulator.state.resources.get("crimson_gauge")
        self.assertAlmostEqual(
            gauge.current,
            simulator.result.resource_gained["crimson_gauge"]
            - simulator.result.resource_spent["crimson_gauge"],
        )
        # 上限で切られたぶんだけ gained < generated になる。クランプが
        # 「min(現在値+量, 上限) − 現在値」の引き算なので、溢れていない回でも
        # 最下位桁が1つずれうる——他の突き合わせと同じ 1e-9 の余裕を持たせる。
        self.assertLessEqual(
            simulator.result.resource_gained["crimson_gauge"],
            generated * (1 + 1e-9),
        )

    def test_constant_rate_gains_exactly_that_share(self):
        """率を動かす経路が無ければ、総量＝変換対象のダメージ×率 が厳密に成り立つ。

        率を動かしうるのはアビリティと共通アビリティ（Job.passives 側）なので、両方外して固定する。
        """
        character = _plain_crimson()
        job = dataclasses.replace(
            character.job,
            passives=tuple(
                passive for passive in character.job.passives
                if not isinstance(passive, TwinStrikerCommonPassive)
            ),
        )
        character = dataclasses.replace(character, abilities=(), job=job)
        simulator = _gauge_run(character)

        rate = _final_stat(character).crimson_gauge_conversion()
        self.assertAlmostEqual(rate, CrimsonGaugeConversion.RATE)
        self.assertAlmostEqual(
            simulator.result.resource_generated["crimson_gauge"],
            _convertible_damage(simulator.result) * rate,
            places=6,
        )

    def test_gain_is_capped_at_the_maximum(self):
        """上限を超えた分は溢れ、generated と gained の差になる。"""
        simulator = twin_striker_crimson.SCENARIO.run(expected_damage=True)
        gauge = simulator.state.resources.get("crimson_gauge")

        overflow = gauge.maximum * 2
        gained = simulator.gain_resource("crimson_gauge", overflow)

        self.assertEqual(gauge.current, gauge.maximum)
        self.assertLess(gained, overflow)
        self.assertAlmostEqual(
            simulator.result.resource_generated["crimson_gauge"]
            - simulator.result.resource_gained["crimson_gauge"],
            overflow - gained,
        )


class TwinStrikerCommonPassiveInvariantTest(unittest.TestCase):
    """共通アビリティツリー前半（TwinStrikerCommonPassive）の配線。

    倍率の値そのものではなく、「効果がどの経路で FinalStat / リソースへ届くか」を見る。
    値を調整しても落ちないので、データ入力が続く間もそのまま残る。
    """

    def _character(self):
        return _plain_crimson()

    def _without_ability(self):
        """同じビルドから共通アビリティだけを外したもの（差分を取るための対照）。

        共通アビリティは選択するノードではなく Job.passives なので、
        character.abilities ではなく job.passives から抜く。
        """
        character = self._character()
        job = dataclasses.replace(
            character.job,
            passives=tuple(
                passive for passive in character.job.passives
                if not isinstance(passive, TwinStrikerCommonPassive)
            ),
        )
        return dataclasses.replace(character, job=job)

    def _frame_soul_maximum(self, character):
        return BattleState.from_character(character).resources.get("frame_soul").maximum

    # ---- 炎魂の効果と速度（筋力300以上のビルドで見る） ----

    def _geared_stat(self, skill_name=None, souls=0, buffs=()):
        """装備ありのビルド（筋力300以上）で、炎魂の数とバフを指定したステータス。"""
        character = twin_striker_crimson.build_character()
        simulator = Simulator(character)
        simulator.state.resources.get("frame_soul").current = souls
        for buff in buffs:
            simulator.buff_manager.add(buff, 60)
        skill = character.skill(skill_name) if skill_name else None
        return character, simulator.final_stat(skill)

    def test_soul_boost_reaches_attack_speed_but_not_crit_damage(self):
        """筋力300の「炎魂の効果+50%」は攻撃速度には掛かり、会心ダメージには掛からない。"""
        character, empty = self._geared_stat("lava_impact", souls=0)
        _, full = self._geared_stat("lava_impact", souls=5)
        self.assertGreater(full.crit, full.luck)   # 会心ダメージ側に入るビルドであること
        self.assertGreaterEqual(
            character.stat.strength, TwinStrikerCommonPassive.SOUL_BOOST_STRENGTH
        )

        self.assertAlmostEqual(
            full.dmg_crit - empty.dmg_crit, 5 * TwinStrikerCommonPassive.SOUL_DMG_CRIT
        )
        # 攻撃速度側はブースト後の値（効果文の 5% ではなく、実測から入れた値）が使われる。
        self.assertAlmostEqual(
            full.attack_speed - empty.attack_speed,
            5 * TwinStrikerCommonPassive.SOUL_ATTACK_SPEED_BOOSTED,
        )
        self.assertGreater(
            TwinStrikerCommonPassive.SOUL_ATTACK_SPEED_BOOSTED,
            TwinStrikerCommonPassive.SOUL_ATTACK_SPEED,
        )

    def test_general_attack_speed_ignores_skill_specific_speed(self):
        """スキル種別ごとの攻撃速度（炎魂のマスタースキル攻撃速度など）は attack_speed にだけ入り、
        general_attack_speed（ステータス画面の値）は変わらない。"""
        _, plain = self._geared_stat(None, souls=5)
        _, mastery = self._geared_stat("lava_impact", souls=5)

        self.assertAlmostEqual(plain.attack_speed, plain.general_attack_speed)
        self.assertGreater(mastery.attack_speed, mastery.general_attack_speed)
        self.assertAlmostEqual(mastery.general_attack_speed, plain.general_attack_speed)

    def test_flame_focus_does_not_depend_on_soul_speed(self):
        """炎舞［集中］は general_attack_speed を見るので、炎魂の数でマスタリーダメージが変わらない。"""
        _, empty = self._geared_stat("lava_impact", souls=0)
        _, full = self._geared_stat("lava_impact", souls=5)

        self.assertAlmostEqual(full.skill_dmg_bonus, empty.skill_dmg_bonus)

    def test_flame_area_haste_does_not_depend_on_soul_speed(self):
        """炎舞エリア・迅速も general_attack_speed を見るので、炎舞エリア内の炎舞回復効果が
        炎魂のマスタースキル攻撃速度で変わらない（炎魂は最大未満で比べる。最大だと別の
        「炎魂が最大なら回復効果+10%」が乗るため）。"""
        _, empty = self._geared_stat("lava_impact", souls=0, buffs=(FlameAreaZone(),))
        _, four = self._geared_stat("lava_impact", souls=4, buffs=(FlameAreaZone(),))

        self.assertGreater(four.attack_speed, empty.attack_speed)
        self.assertAlmostEqual(four.crimson_gauge_up, empty.crimson_gauge_up)

    def test_fast_buff_reaches_attack_and_chant_speed(self):
        """バフの「ファスト+X%」は速度の換算より前に入り、攻撃速度・詠唱速度の両方に届く。"""
        _, before = self._geared_stat()
        _, after = self._geared_stat(buffs=(EmeraldHorn.Buff(),))
        fast = after.fast - before.fast

        self.assertGreater(fast, 0)
        self.assertAlmostEqual(
            after.general_attack_speed - before.general_attack_speed,
            fast * (TWIN_STRIKER_CRIMSON.fast_to_attack_speed
                    + TwinStrikerCommonPassive.FAST_TO_ATTACK_SPEED),
        )
        self.assertAlmostEqual(
            after.chant_speed - before.chant_speed,
            fast * TWIN_STRIKER_CRIMSON.fast_to_chant_speed,
        )

    # ---- frame_soul の獲得 ----

    def test_frame_soul_starts_empty_and_is_capped(self):
        """0から始まり、通常攻撃/特殊攻撃の命中で増え、上限を超えない。"""
        simulator = Simulator(self._character(), expected_damage=True)
        soul = simulator.state.resources.get("frame_soul")
        self.assertEqual(soul.current, 0)

        uses = int(soul.maximum) + 3
        simulator.execute_action(
            Rotation([SkillAction("blazing_swing", delay=1.5)] * uses)
        )
        simulator.run()

        self.assertEqual(soul.current, soul.maximum)

    def test_frame_soul_is_not_gained_by_mastery_skills(self):
        """マスタースキルの命中では増えない（対象は basic/special だけ）。"""
        simulator = Simulator(self._character(), expected_damage=True)
        simulator.execute_action(Rotation([SkillAction("lava_impact")]))
        simulator.run()

        self.assertGreater(simulator.result.attack_count, 0)
        self.assertEqual(simulator.state.resources.get("frame_soul").current, 0)

    # ---- frame_soul の効果 ----

    def test_max_frame_soul_does_not_raise_the_crimson_gauge_rate(self):
        """「紅蓮」の炎舞型の効果（炎魂が最大なら回復効果+10%）は効いていない（S4炎舞3分320紫の実測）。"""
        character = self._character()
        maximum = self._frame_soul_maximum(character)
        base = CrimsonGaugeConversion.RATE

        self.assertAlmostEqual(
            _final_stat_with(character, frame_soul=0).crimson_gauge_conversion(), base
        )
        self.assertAlmostEqual(
            _final_stat_with(
                character, frame_soul=maximum - 1
            ).crimson_gauge_conversion(),
            base,
        )
        self.assertAlmostEqual(
            _final_stat_with(character, frame_soul=maximum).crimson_gauge_conversion(),
            base,
        )

    def test_frame_soul_does_nothing_without_the_ability(self):
        """アビリティを外せば、満タンでも率は動かない（他経路から漏れていないこと）。"""
        character = self._without_ability()
        self.assertAlmostEqual(
            _final_stat_with(
                character, frame_soul=self._frame_soul_maximum(character)
            ).crimson_gauge_conversion(),
            CrimsonGaugeConversion.RATE,
        )

    def test_frame_soul_speeds_up_mastery_skills_only(self):
        """1スタックにつきマスタースキル攻撃速度が上がる。他の種別には効かない。"""
        character = self._character()
        maximum = self._frame_soul_maximum(character)

        def attack_speed(skill_name, souls):
            context = _stat_context(character)
            context.battle_state.resources.get("frame_soul").current = souls
            context.skill = character.skill(skill_name)
            return StatCalculator().build(context).attack_speed

        self.assertGreater(
            attack_speed("lava_impact", maximum), attack_speed("lava_impact", 0)
        )
        self.assertAlmostEqual(
            attack_speed("blazing_swing", maximum), attack_speed("blazing_swing", 0)
        )

    def test_frame_soul_boosts_the_higher_of_luck_or_crit(self):
        """幸運確率と会心確率の大小で、伸びる側の一撃ダメージだけが変わる。"""
        character = self._character()
        base = _final_stat_with(character, frame_soul=0)
        full = _final_stat_with(
            character, frame_soul=self._frame_soul_maximum(character)
        )

        if base.luck >= base.crit:
            self.assertGreater(full.dmg_luck, base.dmg_luck)
            self.assertAlmostEqual(full.dmg_crit, base.dmg_crit)
        else:
            self.assertGreater(full.dmg_crit, base.dmg_crit)
            self.assertAlmostEqual(full.dmg_luck, base.dmg_luck)

    # ---- 攻撃力/攻撃速度の変換率 ----

    def test_main_stat_rate_bonus_is_added_with_its_fraction_truncated(self):
        """変換率の増加分は「その項だけ」切り捨てて攻撃力に足される。

        筋力による攻撃力 = 筋力 × Job.main_stat_rate + floor(筋力 × 増加分)
        （基礎の変換率の項は切り捨てない）。
        """
        strength, bonus = 5103, 0.125
        character = dataclasses.replace(
            self._without_ability(),
            stat=dataclasses.replace(BASE_STAT, strength=strength),
        )
        boosted = dataclasses.replace(
            character,
            factors=(*character.factors, _MainStatRateBonusModifier(bonus)),
        )

        # 筋力は Modifier（モジュールのリンク効果など）でも増えるので、
        # 期待値は素の値ではなく変換の入力になる WorkingStat の筋力から作る
        main_stat = _working_stat(character).strength

        gained = _final_stat(boosted).atk - _final_stat(character).atk
        # 挟まる乗算は atk_up だけ（＝切り捨て済みの整数が素通しで足されている）
        self.assertAlmostEqual(
            gained, math.floor(main_stat * bonus) * (1 + BASE_STAT.atk_up)
        )
        # 切り捨て前の値ではないこと
        self.assertNotAlmostEqual(
            gained, main_stat * bonus * (1 + BASE_STAT.atk_up), places=3
        )

    def test_fast_to_attack_speed_conversion_is_raised(self):
        """ファスト→攻撃速度の変換率が増える（ファスト由来の分だけ速くなる）。"""
        plain = _final_stat(self._without_ability())
        boosted = _final_stat(self._character())

        self.assertGreater(plain.fast, 0)
        self.assertAlmostEqual(boosted.fast, plain.fast)
        self.assertAlmostEqual(
            boosted.attack_speed - plain.attack_speed,
            plain.fast * TwinStrikerCommonPassive.FAST_TO_ATTACK_SPEED,
        )

    # ---- 特殊攻撃命中時のスタック ----

    def test_special_hit_stack_is_capped_and_reaches_the_damage_bonus(self):
        """特殊攻撃の命中でスタックが増え、上限で頭打ちになり、dmg_bonus に届く。"""
        character = self._character()
        simulator = Simulator(character, expected_damage=True)
        ability = next(
            passive for passive in character.job.passives
            if isinstance(passive, TwinStrikerCommonPassive)
        )
        skill = character.skill("blaze_axe")
        attack = skill.attacks[0]
        context = DamageContext(
            battle_state=simulator.state,
            character=character,
            skill=skill,
            attack=attack,
        )
        result = AttackResult(
            time=0, skill=skill, attack=attack,
            damage=0, critical=False, lucky=False,
        )

        cap = TwinStrikerCommonPassive.SPECIAL_STACK_CAP
        for _ in range(cap + 2):
            ability.on_hit(context, result, simulator)

        stacks = [
            active for active in simulator.state.active_modifiers
            if isinstance(active.modifier, SpecialHitStack)
        ]
        # タイマーはスタック全体で1つ（1つのバフが上限のスタック数を持つ）
        self.assertEqual(len(stacks), 1)
        self.assertEqual(stacks[0].modifier.stacks, cap)

        def damage_bonus():
            return StatCalculator().build(
                DamageContext(
                    battle_state=simulator.state,
                    character=character,
                    skill=NO_SKILL,
                    attack=None,
                )
            ).dmg_bonus

        # 基準は「同じ battle_state からスタックだけを外した値」にする。素の
        # キャラクターと比べると、on_hit が稼いだ frame_soul のぶん
        # （「自身のHPが対象より高い場合」の +50%）が差に混ざってしまう。
        stacked = damage_bonus()
        for active in stacks:
            simulator.state.active_modifiers.remove(active)

        self.assertAlmostEqual(
            stacked - damage_bonus(),
            SpecialHitStack.damage_up(simulator.state) * cap,
        )

    # ---- frame_energy ----

    def test_frame_energy_maximum_gets_the_ability_bonus(self):
        """「上限+50」は Job 側に書いた素の上限へ足される。"""
        definition = next(
            d for d in TWIN_STRIKER_CRIMSON.resources if d.name == "frame_energy"
        )
        without = BattleState.from_character(self._without_ability())
        with_ability = BattleState.from_character(self._character())

        self.assertEqual(
            without.resources.get("frame_energy").maximum, definition.maximum
        )
        self.assertEqual(
            with_ability.resources.get("frame_energy").maximum,
            definition.maximum + TwinStrikerCommonPassive.FRAME_ENERGY_MAX_BONUS,
        )

    def test_frame_energy_gain_rolls_over_into_frame_soul(self):
        """frame_energy を一定量獲得するたび frame_soul が1増え、余りは持ち越す。"""
        step = TwinStrikerCommonPassive.FRAME_ENERGY_PER_SOUL
        simulator = Simulator(self._character())
        energy = simulator.state.resources.get("frame_energy")
        soul = simulator.state.resources.get("frame_soul")

        # frame_energy は満タンで始まるので、獲得できる状態にしてから見る
        simulator.state.resources.consume("frame_energy", energy.current)

        simulator.gain_resource("frame_energy", step - 1)
        self.assertEqual(soul.current, 0)

        simulator.gain_resource("frame_energy", 1)
        self.assertEqual(soul.current, 1)

        simulator.gain_resource("frame_energy", step * 2)
        self.assertEqual(soul.current, 3)


# --------------------------------------------------------------------------
# ヘルパー
# --------------------------------------------------------------------------


class AdaptiveAttackInvariantTest(unittest.TestCase):
    """「適応攻撃力」はジョブの攻撃の種別（Job.damage_type）の側へ入る（ムークスカウト）。"""

    def test_muku_scout_follows_the_damage_type(self):
        for build, up, other in (
            (twin_striker_crimson.build_character, "atk_up", "atk_magic_up"),
            (lambda: dataclasses.replace(twin_striker_crimson.build_character(), job=MAGIC_JOB),
             "atk_magic_up", "atk_up"),
        ):
            character = build()
            scout = next(
                (s for s in character.skills if s.name == "muku_scout"), None,
            ) or MukuScout()
            without = dataclasses.replace(
                character, skills=[s for s in character.skills if s.name != "muku_scout"],
            )
            with_scout = dataclasses.replace(without, skills=without.skills + [scout])
            before = _working_stat(without)
            # パッシブはスタック制（最大3スタックで ATK_UP）。最大スタックにしてから比べる
            context = _stat_context(with_scout)
            state = scout._state(context.battle_state)
            state.stacks = MukuScout.STACKS
            state.expire = float("inf")
            StatCalculator().build_working(context)
            after = context.working_stat
            with self.subTest(job=character.job.name):
                self.assertAlmostEqual(
                    getattr(after, up) - getattr(before, up), MukuScout.ATK_UP,
                )
                self.assertAlmostEqual(getattr(after, other), getattr(before, other))
                # スタックが無ければ乗らない
                self.assertAlmostEqual(getattr(_working_stat(with_scout), up), getattr(before, up))


class ConsumableInvariantTest(unittest.TestCase):
    """料理と薬（game_data/consumables.py）。"""

    def _character(self, *consumables):
        return dataclasses.replace(
            twin_striker_crimson.build_character(),
            consumables=tuple(c() for c in CONSUMABLE_REGISTRY if c.name in consumables),
        )

    def test_consumables_have_unique_names_and_categories(self):
        ContentNamingTest()._assert_named_and_unique(CONSUMABLE_REGISTRY)
        for item in CONSUMABLE_REGISTRY:
            self.assertIn(item.category, (FOOD, POTION), item.name)

    def test_only_one_food_and_one_potion(self):
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        )
        builder.consumable("fried_tsumire_g2").consumable("radiant_moon_essence_g2")
        with self.assertRaises(ValueError):
            builder.consumable("suancai_fish_g2")
        with self.assertRaises(ValueError):
            builder.consumable("blaze_lizard_spray_g3")
        self.assertEqual(len(builder.build().consumables), 2)

    def test_s4_consumables_are_only_for_s4_jobs(self):
        """S4 の料理・薬は S3 のジョブでは使えず、S4 のジョブは S3 のものも使える（ジェムと同じ）。"""
        from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
        from game_data.consumables import consumables_of
        from game_data.factor_patterns.registry import NO_PSYCHOSCOPE

        s3_job = dataclasses.replace(
            TWIN_STRIKER_CRIMSON, season=dataclasses.replace(TWIN_STRIKER_CRIMSON.season, id="s3"))
        s3 = CharacterBuilder(
            job=s3_job, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        )
        with self.assertRaises(ValueError):
            s3.consumable("s4_food_atk_335")
        s4 = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        )
        s4.consumable("s4_food_atk_335").consumable("blaze_lizard_spray_g3")
        # S3 のジョブが使えるものは変わらない（4×3）
        self.assertEqual((len(consumables_of(FOOD, "s3")), len(consumables_of(POTION, "s3"))), (4, 3))
        for category in (FOOD, POTION):
            self.assertTrue(set(consumables_of(category, "s3")) < set(consumables_of(category, "s4")))

    def test_s4_food_beats_its_lower_tiers(self):
        def total(*consumables):
            character = dataclasses.replace(
                twin_striker_crimson.build_character(),
                consumables=tuple(c() for c in CONSUMABLE_REGISTRY if c.name in consumables),
            )
            return _final_stat(character)

        foods = [total(n) for n in ("s4_food_atk_220", "s4_food_atk_280", "s4_food_atk_335")]
        self.assertLess(foods[0].atk, foods[1].atk)
        self.assertLess(foods[1].atk, foods[2].atk)
        potions = [total(n) for n in ("s4_fire_strength_1600", "s4_fire_strength_2500", "s4_fire_strength_3200")]
        self.assertLess(potions[0].fire_element_bonus, potions[1].fire_element_bonus)
        self.assertLess(potions[1].fire_element_bonus, potions[2].fire_element_bonus)

    def test_optimizer_candidates_drop_dominated_consumables(self):
        """最適化の候補は、効かない効果を除いてほかに負けていないものだけ。"""
        from game_data.consumables import useful_consumables
        from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
        names = lambda job, category: {c.name for c in useful_consumables(category, job)}
        self.assertEqual(names(TWIN_STRIKER_CRIMSON, FOOD), {"s4_food_atk_335", "s4_food_atk_400"})
        self.assertEqual(
            names(TWIN_STRIKER_CRIMSON, POTION), {"s4_fire_strength_3200", "s4_potion_physical_amp_2000"}
        )

    def test_food_attack_is_added_after_attack_up(self):
        """料理攻撃力は攻撃力アップを受けない（攻撃力 = (…)×(1+攻撃力アップ) + 料理攻撃力）。"""
        plain = _final_stat(self._character())
        fed = _final_stat(self._character("fried_tsumire_g2"))
        self.assertAlmostEqual(fed.atk - plain.atk, 240)

    def test_amp_multiplies_the_damage(self):
        """物理増強強度1000 → 増強 1000/(1000+18000)（S4 の分母）、ダメージは (1 + 増強%) 倍。"""
        results = {}
        for key, consumables in (("plain", ()), ("amp", ("radiant_moon_essence_g2",))):
            character = self._character(*consumables)
            skill = character.skill("burning_cross")
            context = DamageContext(
                battle_state=BattleState.from_character(character),
                character=character, skill=skill, attack=skill.attacks[0],
            )
            StatCalculator().build(context)
            results[key] = (
                context.final_stat,
                DamageCalculator()._calculate_damage(context, False, False),
            )
        amp = results["amp"][0].physical_amp
        self.assertAlmostEqual(amp, 1000 / 19000)
        self.assertEqual(results["plain"][0].physical_amp, 0)
        self.assertAlmostEqual(results["amp"][1] / results["plain"][1], 1 + amp)


class _HpUpModifier(Modifier):
    """HP の乗算値だけを足すダミーの因子。"""

    def __init__(self, amount):
        self.amount = amount

    def modify_raw(self, context):
        context.working_stat.hp_up += self.amount


class _HpBonusModifier(Modifier):
    """HP の加算値だけを足すダミーの因子。"""

    def __init__(self, amount):
        self.amount = amount

    def modify_raw(self, context):
        context.working_stat.hp_bonus += self.amount


class _CrimsonGaugeUpModifier(Modifier):
    """crimson_gauge の「回復効果+X%」だけを足すダミーの因子。"""

    def __init__(self, amount):
        self.amount = amount

    def modify_raw(self, context):
        context.working_stat.crimson_gauge_up += self.amount


class _MainStatRateBonusModifier(Modifier):
    """メインステータス→攻撃力の「変換率の増加分」だけを足すダミーの因子。"""

    def __init__(self, amount):
        self.amount = amount

    def modify_raw(self, context):
        context.working_stat.main_stat_rate_bonus += self.amount


def _final_stat_with(character, **resources):
    """リソースの現在値を指定したうえでのステータスのスナップショット。"""
    context = _stat_context(character)
    for name, value in resources.items():
        context.battle_state.resources.get(name).current = value
    return StatCalculator().build(context)


def _highest_crimson_gauge_rate(character):
    """frame_soul を最大まで積んだときの crimson_gauge 変換率（戦闘中の率の上限）。"""
    soul = BattleState.from_character(character).resources.get("frame_soul")
    return _final_stat_with(
        character, frame_soul=soul.maximum
    ).crimson_gauge_conversion()


def _working_stat(character):
    context = _stat_context(character)
    StatCalculator().build(context)
    return context.working_stat


def _hp_maximum(character):
    return BattleState.from_character(character).resources.get("hp").maximum

def _stat_context(character):
    """攻撃を伴わないステータス計算用のコンテキスト（timing.py と同じ使い方）。

    skill は gather_modifiers に積まれ、効果側が context.skill.name を見るので
    None にできない（中立な NO_SKILL を渡す）。attack=None は DamageCalculator を
    通さない限り安全。
    """
    simulator = Simulator(character)
    return DamageContext(
        battle_state=simulator.state,
        character=character,
        skill=NO_SKILL,
        attack=None,
    )


def _final_stat(character):
    """攻撃を伴わないステータスのスナップショット。"""
    return StatCalculator().build(_stat_context(character))


def _working_stat(character):
    """変換前（生ステータス）のスナップショット。"""
    context = _stat_context(character)
    StatCalculator().build_working(context)
    return context.working_stat


def _legal_piece(slot, main_stat, kind, level=None):
    """その部位/メインステータス/種別で正当な装備を1つ作る。

    規則を受ける段どうしは被れないので、候補から順に別のものを取る。
    レベルを省略したら、その種別に存在する最初のレベルを使う。
    """
    if level is None:
        level = kind.allowed_levels[0]

    sub_stats = []
    used = set()
    for stage in kind.chosen_stages:
        allowed = tables.allowed_sub_stats(kind, stage, slot, main_stat)
        if stage in kind.restricted_stages:
            choice = next(s for s in allowed if s not in used)
            used.add(choice)
        else:
            choice = allowed[0]
        sub_stats.append(choice)

    return make_equipment(slot, level, sub_stats, kind=kind)


def _magic_builder():
    return CharacterBuilder(
        job=MAGIC_JOB,
        pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    )


def _synthetic_context(crit, luck):
    """DamageCalculator の計算式だけを直接叩くための最小のコンテキスト。

    _calculate_damage が読むのは final_stat と attack だけなので、他は None でよい。
    """
    return DamageContext(
        battle_state=None,
        character=types.SimpleNamespace(job=MAGIC_JOB),
        skill=NO_SKILL,
        attack=Attack(ratio=2.0, fixed=100),
        final_stat=FinalStat(
            atk_magic=5000, atk_refinement=0, matk_refinement=700,
            atk_ice_element=40, atk_all_element=120,
            crit=crit, fast=0, luck=luck, mastery=0.2, versatility=0.3,
            dmg_crit=0.84, dmg_luck=0.9352,
        ),
    )


def _convertible_damage(result):
    """crimson_gauge へ変換される対象のダメージ（除外スキルを除いた合計）。"""
    excluded = CrimsonGaugeConversion.EXCLUDED_SKILLS
    return sum(
        damage for name, damage in result.skill_damage.items()
        if name not in excluded
    )


def _build_phantom_character():
    """乱数を使う効果（夢幻アローレイン・イラプションの抽選）と会心で数える効果（炎舞一閃）を持つビルド。"""
    from game_data.factor_patterns.dream_arrow_rain import DREAM_ARROW_RAIN

    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON,
        pattern=DREAM_ARROW_RAIN,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    )
    builder.apply_factor_build(FactorBuild(pattern=DREAM_ARROW_RAIN, selections=twin_striker_crimson.SELECTIONS))
    character = (
        builder
        .stat(dataclasses.replace(BASE_STAT, crit_raw=400_000))   # 会心を多くして炎舞一閃を確実に出す
        .skill("ignition")
        .skill("burning_cross")
        .skill("lava_impact")
        .skill("burning_rush")
        .equip_factor("twin_striker_s4_sixth_x6_g3")
        .build()
    )
    return dataclasses.replace(
        character, abilities=[*character.abilities, FlameFlash(), EruptionFlameDance()],
    )


def _phantom_rotation():
    actions = [SkillAction("ignition")]
    for _ in range(30):
        # HPを戻しながらラッシュを続ける（払えなくなると会心が閾値に届く前に止まる）
        actions += [Call(lambda simulator: simulator.gain_resource("hp", float("1e9"))),
                    SkillAction("burning_rush"), WaitAction(0.6)]
    return Rotation(actions)


def _run_phantom(seed, expected_damage=False):
    simulator = Simulator(
        _build_phantom_character(), seed=seed, expected_damage=expected_damage
    )
    simulator.execute_action(_phantom_rotation())
    simulator.run()
    return simulator


class TwinStrikerCrimsonSkillInvariantTest(unittest.TestCase):
    """炎舞のスキルの配線（倍率の値ではなく、満たすべき性質だけを見る）。

    値を調整しても落ちないので、データ入力が続く間もそのまま残る。
    """

    def _simulator(self, **resources):
        """炎舞のビルドでシミュレータを1つ作り、リソースの初期値を上書きする。"""
        simulator = Simulator(
            twin_striker_crimson.SCENARIO.build(),
            expected_damage=True,
            debug_log=True,
        )
        for name, value in resources.items():
            simulator.state.resources.get(name).current = value
        return simulator

    def test_burning_cross_hits_twice_and_lifesteals_once_per_cast(self):
        """1回の発動で独立して2ヒットするが、HP吸収のバフは1回の発動につき1つ。"""
        simulator = self._simulator()
        simulator.execute_action(Rotation([SkillAction("burning_cross")]))
        simulator.run()

        applied = [
            entry for entry in simulator.debug_log.entries
            if entry.category == "buff" and entry.title == "apply"
            and entry.details["modifier"] == "LifestealBuff"
        ]
        self.assertEqual(simulator.result.skill_count["burning_cross"], 2)
        self.assertEqual(len(applied), 1)

    def test_flame_area_is_created_after_the_own_hit(self):
        """炎舞エリアは自分の命中の後に張られる（張ったスキル自身の攻撃はエリアの外）。"""
        simulator = self._simulator()
        simulator.execute_action(Rotation([SkillAction("lava_impact")]))
        simulator.run()

        def in_area(skill_name):
            return [
                "FlameAreaZone" in [
                    active["modifier"]
                    for active in entry.details["state"]["active_modifiers"]
                ]
                for entry in simulator.debug_log.entries
                if entry.category == "attack" and entry.details["skill"] == skill_name
            ]

        self.assertEqual(in_area("lava_impact"), [False])
        # エリアはその後に張られている（最後のティックはエリアの失効と同時刻になり
        # 失効が先に処理されるので、全ティックがエリア内とは限らない）
        self.assertTrue(any(in_area("flame_area")))

    def _sampled_simulator(self):
        """乱数モードのシミュレータ。

        期待値モードの FlameFlash は「会心の回数」ではなく「会心率」を積む
        （発動回数を seed に依存させないため）ので、会心の回数を数える性質を
        確かめるにはこちらを使う。
        """
        return Simulator(
            twin_striker_crimson.SCENARIO.build(), expected_damage=False
        )

    def _spends_by(self, simulator, source_name):
        """そのソースが消費したリソース名を、消費した順に並べて返す。"""
        return [
            entry.details["resource"]
            for entry in simulator.debug_log.entries
            if entry.category == "resource"
            and entry.title == "spend"
            and entry.details["source"] == source_name
        ]

    def _run(self, simulator, actions):
        simulator.execute_action(Rotation(actions))
        simulator.run()
        return simulator.result

    # ---- ブレイズスイングの段 ----

    def test_blazing_swing_cycles_through_its_stages(self):
        """使用のたびに段が進み、段数ぶんで一巡する。"""
        stages = BlazingSwing.STAGES
        uses = len(stages) + 1

        simulator = self._simulator()
        ratios = []
        original = simulator.attack_resolver.resolve

        def spy(sim, skill, attack):
            if skill.name == "blazing_swing":
                ratios.append(attack.ratio)
            return original(sim, skill, attack)

        simulator.attack_resolver.resolve = spy
        self._run(
            simulator, [SkillAction("blazing_swing", delay=1.5)] * uses
        )

        self.assertEqual(
            ratios,
            [attack.ratio for stage in stages for attack in stage]
            + [attack.ratio for attack in stages[0]],
        )

    def test_blazing_swing_restarts_after_another_skill(self):
        """続けて使ったときだけ段が進み、ほかのスキルを挟むと1段目に戻る。"""
        stages = BlazingSwing.STAGES

        simulator = self._simulator()
        ratios = []
        original = simulator.attack_resolver.resolve

        def spy(sim, skill, attack):
            if skill.name == "blazing_swing":
                ratios.append(attack.ratio)
            return original(sim, skill, attack)

        simulator.attack_resolver.resolve = spy
        self._run(simulator, [
            SkillAction("blazing_swing", delay=1.5), SkillAction("blazing_swing", delay=1.5),
            SkillAction("blaze_axe", delay=1.5), SkillAction("blazing_swing", delay=1.5),
            SkillAction("blazing_swing", delay=1.5),
        ])

        first, second = ([attack.ratio for attack in stage] for stage in stages[:2])
        self.assertEqual(ratios, first + second + first + second)

    # ---- 通常攻撃キャンセル ----

    def _swing_then(self, simulator, gap, skill="burning_cross"):
        """スイングを押して `gap` 秒後に別のスキルを押す（スイングの発動が終わるのを待たない）。
        (スイングのヒット数, そのスキルを使った時刻の並び, 稼いだ霊火) を返す。"""
        hits, uses = [], []
        original = simulator.attack_resolver.resolve

        def spy(sim, used, attack):
            if used.name == "blazing_swing":
                hits.append(sim.state.time)
            return original(sim, used, attack)

        simulator.attack_resolver.resolve = spy
        self._run(simulator, [
            SkillAction("blazing_swing"),
            SkillAction(skill, delay=gap, interrupt=True, on_accepted=lambda: uses.append(simulator.state.time)),
            WaitAction(3),
        ])
        return len(hits), uses, simulator.result.resource_generated["frame_energy"]

    def test_swing_cancel_skips_the_motion_but_lets_the_next_skill_out(self):
        """スイングの最初のヒットより前に別のスキルを押すと、スイングのヒット・霊火は出ずにそのスキルがすぐ出る。"""
        gap = BlazingSwing.CANCEL_MIN_GAP + 0.02
        hits, uses, energy = self._swing_then(self._simulator(), gap)
        self.assertEqual(hits, 0)
        self.assertEqual(energy, 0)
        self.assertEqual(len(uses), 1)
        self.assertAlmostEqual(uses[0], gap, places=9)

    def test_swing_cannot_be_cancelled_too_early(self):
        """押した直後（`CANCEL_MIN_GAP` より前）は中止できず、別のスキルは出ない（ヒット・霊火もいつもどおり出る）。"""
        if BlazingSwing.CANCEL_MIN_GAP <= 0:
            self.skipTest("最短の秒が0")
        hits, uses, energy = self._swing_then(self._simulator(), BlazingSwing.CANCEL_MIN_GAP / 2)
        self.assertEqual(hits, 1)
        self.assertEqual(energy, BlazingSwing.FRAME_ENERGY)
        self.assertEqual(uses, [])

    def test_swing_cancelled_after_its_hit_keeps_the_hit(self):
        """段のヒットの後に別のスキルを押すと、出たヒットと霊火はそのままで、そのスキルがすぐ出る。"""
        simulator = self._simulator()
        first_hit = (
            simulator.timing.for_skill(simulator, simulator.character.skill("blazing_swing")).activation_time
            * BlazingSwing.STAGES[0][0].at
        )
        gap = max(first_hit, BlazingSwing.CANCEL_MIN_GAP) + 0.01
        hits, uses, energy = self._swing_then(self._simulator(), gap)
        self.assertEqual(hits, 1)
        self.assertEqual(energy, BlazingSwing.FRAME_ENERGY)
        self.assertEqual(len(uses), 1)
        self.assertAlmostEqual(uses[0], gap, places=9)

    def test_second_stage_cancelled_between_its_hits_drops_the_rest(self):
        """2段目（2ヒット）の1ヒット目の後に別のスキルを押すと、2ヒット目は出ない。スイングの発動は段の終わりまで続く。"""
        simulator = self._simulator()
        timing = simulator.timing.for_skill(simulator, simulator.character.skill("blazing_swing"))
        second = BlazingSwing.STAGES[1]
        between = (second[0].at + second[1].at) / 2 * timing.activation_time
        self.assertGreater(second[1].at, 1.0)   # 2ヒット目は発動時間（1段目の長さ）より後
        hits, uses = [], []
        original = simulator.attack_resolver.resolve

        def spy(sim, used, attack):
            if used.name == "blazing_swing":
                hits.append(sim.state.time)
            return original(sim, used, attack)

        simulator.attack_resolver.resolve = spy
        self._run(simulator, [
            SkillAction("blazing_swing"),
            SkillAction("blazing_swing"),
            SkillAction("burning_cross", delay=between, interrupt=True,
                        on_accepted=lambda: uses.append(simulator.state.time)),
            WaitAction(3),
        ])
        self.assertEqual(len(hits), 2)   # 1段目の1ヒット＋2段目の1ヒット目
        self.assertEqual(len(uses), 1)

    def _script_run(self, steps):
        from scenarios.rotation_script import RotationScript, compile_script
        simulator = self._simulator()
        hits = []
        original = simulator.attack_resolver.resolve

        def spy(sim, used, attack):
            hits.append((sim.state.time, used.name))
            return original(sim, used, attack)

        simulator.attack_resolver.resolve = spy
        simulator.execute_action(compile_script(RotationScript(tuple(steps)), (), repeats=1))
        simulator.run()
        return simulator, hits

    def test_basic_cancel_step_presses_the_skill_right_after_the_swing(self):
        """手順 ("basic_cancel", スキル) は通常攻撃を押してすぐスキルを出し、通常攻撃のヒットは出ない。
        秒を書けば通常攻撃から少なくともその秒だけあける（中止できる間を過ぎれば通常攻撃が終わってから押す）。"""
        from scenarios.rotation_script import format_step
        swing_use = []
        for gap, expect_swing_hits in ((0, 0), (0.1, 0), (1.0, 1)):
            with self.subTest(gap=gap):
                simulator, hits = self._script_run([("basic_cancel", "burning_cross", gap)])
                swings = [t for t, name in hits if name == "blazing_swing"]
                crosses = [t for t, name in hits if name == "burning_cross"]
                self.assertEqual(len(swings), expect_swing_hits)
                self.assertEqual(len(crosses), 2)
                swing_use.append(crosses[0])
        # あける間が長いほどクロスは遅れる
        self.assertLess(swing_use[0], swing_use[1])
        self.assertLess(swing_use[1], swing_use[2])
        self.assertEqual(format_step(("basic_cancel", "burning_cross"), {"burning_cross": "クロス"}),
                         "通常攻撃キャンセル（通常攻撃を押してすぐ クロス）")

    def test_basic_cancel_step_skips_the_swing_when_the_skill_cannot_be_paid(self):
        """スキルのコストを払えなければ通常攻撃も押さない（押すと中止できず、通常攻撃が最後まで出てしまう）。"""
        from scenarios.rotation_script import RotationScript, compile_script
        simulator = self._simulator()
        simulator.state.resources.get("frame_energy").current = 0
        simulator.execute_action(compile_script(
            RotationScript((("basic_cancel", "burning_cross"),)), (), repeats=1))
        simulator.run()
        self.assertEqual(simulator.state.last_pressed, None)
        self.assertEqual(simulator.result.skill_damage.get("blazing_swing", 0), 0)
        self.assertEqual(simulator.result.skill_damage.get("burning_cross", 0), 0)

    def test_swing_cancel_still_counts_as_a_basic_attack_for_stat_symphony(self):
        """中止したスイングも押したことになり、ステータスハーモニーの通常攻撃のスタックが付く。"""
        from game_data.factor_patterns.element_symphony import _state
        from scenarios import twin_striker_crimson_320_purple
        simulator = Simulator(twin_striker_crimson_320_purple.build_character(), expected_damage=True)
        hits, uses, _ = self._swing_then(simulator, BlazingSwing.CANCEL_MIN_GAP)
        self.assertEqual(hits, 0)
        self.assertEqual(len(uses), 1)
        self.assertIn("basic", _state(simulator.state).until)

    # ---- バーニングラッシュのコスト ----

    def test_burning_rush_spends_energy_then_hp(self):
        """消費の優先度は 霊火 → HP。炎舞ゲージは払わない（満タンでも）。

        量ではなく順序だけを見る（一度下位のリソースへ落ちたら、上位に戻らない）。
        """
        simulator = self._simulator()
        gauge = simulator.state.resources.get("crimson_gauge")
        gauge.current = gauge.maximum

        self._run(simulator, [SkillAction("burning_rush"), WaitAction(30)])

        priority = {"frame_energy": 0, "hp": 1}
        spent = self._spends_by(simulator, BurningRush.name)
        ranks = [priority[name] for name in spent]

        self.assertEqual(set(spent), set(priority), "霊火とHPの両方を消費していない")
        self.assertEqual(ranks, sorted(ranks), f"優先順位が守られていない: {spent}")

    def test_burning_rush_falls_back_to_hp(self):
        """霊火もゲージも無ければHPを払う。"""
        simulator = self._simulator(frame_energy=0, crimson_gauge=0)

        result = self._run(
            simulator, [SkillAction("burning_rush"), WaitAction(5)]
        )

        self.assertEqual(result.resource_spent["frame_energy"], 0)
        self.assertEqual(result.resource_spent["crimson_gauge"], 0)
        self.assertGreater(result.resource_spent["hp"], 0)
        self.assertEqual(
            set(self._spends_by(simulator, BurningRush.name)), {"hp"}
        )

    def test_burning_rush_pays_less_often_than_it_hits(self):
        """支払いのリズム（0.8秒）はダメージの間隔とは別で、1回の支払いが複数回を賄う。

        支払い間隔がダメージ間隔より長いという前提そのものも確かめる
        （逆転したらこの性質は成り立たない）。
        """
        self.assertGreater(
            BurningRush.PAYMENT_INTERVAL, BurningRush.channel_interval,
            "支払い間隔がダメージ間隔より短いと、この不変条件は意味を持たない",
        )

        simulator = self._simulator()
        result = self._run(simulator, [SkillAction("burning_rush")])

        payments = self._spends_by(simulator, BurningRush.name)
        self.assertGreater(len(payments), 0)
        self.assertGreater(result.skill_count["burning_rush"], len(payments))

    def test_burning_rush_energy_cost_shrinks_with_attack_speed(self):
        """霊火は50以上あるときだけ払えるが、1回に減るのは 50 ÷ (1 + 共通の攻撃速度)。

        攻撃速度はスキル種別に依らないもの（general_attack_speed）。このビルドは
        戦闘中にバフが付かないので、戦闘後のステータスで1回ぶんを求められる。
        """
        simulator = self._simulator()
        result = self._run(simulator, [SkillAction("burning_rush")])

        speed = simulator.final_stat(BurningRush()).general_attack_speed
        self.assertGreater(speed, 0, "攻撃速度0では 50 と区別できない")
        energy_payments = self._spends_by(simulator, BurningRush.name).count(
            "frame_energy"
        )
        self.assertGreater(energy_payments, 0)
        self.assertAlmostEqual(
            result.resource_spent["frame_energy"],
            BurningRush.FRAME_ENERGY_COST / (1 + speed) * energy_payments,
        )

    def test_skill_pressed_right_after_burning_rush_waits_for_its_first_hit(self):
        """ラッシュの直後に押したスキルは、1ヒット目が確定する時間（HIT_KEEP_TIME を
        ラッシュの攻撃速度で縮めたもの）まで出ず、1ヒット目は残る。"""
        simulator = self._simulator()
        keep = simulator.timing.by_attack_speed(
            simulator, simulator.character.skill("burning_rush"), BurningRush.HIT_KEEP_TIME,
        )
        self.assertGreater(keep, 0)

        result = self._run(simulator, [SkillAction("burning_rush"), SkillAction("burning_cross")])

        uses = {
            str(entry.details["skill"]): entry.time
            for entry in simulator.debug_log.entries
            if entry.category == "skill" and entry.title == "use"
        }
        self.assertAlmostEqual(uses["burning_cross"] - uses["burning_rush"], keep)
        self.assertEqual(result.skill_count["burning_rush"], 1)

    def test_skill_that_cannot_be_used_does_not_stop_burning_rush(self):
        """霊火の足りないバーニングクロスを押しても、ラッシュは止まらない（出ないスキルは何もしない）。"""
        simulator = self._simulator(frame_energy=0)
        self._run(simulator, [
            SkillAction("burning_rush"), WaitAction(1.0), SkillAction("burning_cross"),
        ])

        log = simulator.debug_log.entries
        blocked = [
            e for e in log if e.category == "skill" and e.title == "blocked"
            and e.details["skill"] == "burning_cross"
        ]
        self.assertEqual([e.details["reason"] for e in blocked], ["cost"])
        cancels = [
            e for e in log if e.category == "activity" and e.title == "cancel"
            and e.details["skill"] == "burning_rush"
        ]
        self.assertEqual(cancels, [], "出なかったクロスがラッシュを止めた")
        rush_hits = [
            e.time for e in log if e.category == "attack"
            and e.details["skill"] == "burning_rush"
        ]
        self.assertGreater(max(rush_hits), blocked[0].time)

    def test_burning_rush_cannot_pay_energy_below_the_full_cost(self):
        """減る量は50未満でも、霊火が50未満なら霊火では払えない。"""
        simulator = self._simulator(crimson_gauge=0)
        energy = simulator.state.resources.get("frame_energy")
        energy.current = BurningRush.FRAME_ENERGY_COST - 1

        self._run(simulator, [SkillAction("burning_rush"), WaitAction(5)])

        self.assertNotIn("frame_energy", self._spends_by(simulator, BurningRush.name))

    def test_burning_rush_needs_half_hp(self):
        """現在HPが最大HPの半分未満だと発動できない。"""
        simulator = self._simulator()
        hp = simulator.state.resources.get("hp")
        hp.current = hp.maximum * BurningRush.HP_GATE * 0.99

        result = self._run(
            simulator, [SkillAction("burning_rush"), WaitAction(5)]
        )

        self.assertNotIn("burning_rush", result.skill_damage)

    def test_burning_rush_stops_when_it_can_no_longer_pay(self):
        """継続は時間ではなく支払いで終わる。

        HPちょうど半分・霊火とゲージ0から始めると、HPの15%を1回しか払えない
        （HPで払えるのはHPが50%以上のときだけ）。
        買った2ヒットぶんを使い切ったところで継続が終わる。
        """
        simulator = self._simulator(frame_energy=0, crimson_gauge=0)
        hp = simulator.state.resources.get("hp")
        hp.current = hp.maximum * BurningRush.HP_GATE

        self._run(simulator, [SkillAction("burning_rush"), WaitAction(30)])

        self.assertEqual(len(self._spends_by(simulator, BurningRush.name)), 1)
        hp_left = simulator.state.resources.get("hp").current
        self.assertAlmostEqual(hp_left, hp.maximum * (BurningRush.HP_GATE - BurningRush.COST_RATE))
        self.assertIsNone(
            simulator.state.activity, "資源が尽きても継続が終わっていない"
        )

    def test_burning_rush_is_locked_for_a_while_after_it_is_cancelled(self):
        """中止した時点から、縮まないラグ＋攻撃速度で縮む1秒（END_LOCKOUT_LAG + END_LOCKOUT）は
        ラッシュを使えない。

        リキャストは使用した時点からではなく継続が終わった時点から入る（ゲームの仕様）ので、
        1秒以上続けてから中止しても、直後は使えない。
        """
        simulator = self._simulator()
        rush = simulator.character.skill("burning_rush")
        seen = {}

        def record(key):
            def fn(sim):
                seen[key] = (sim.state.time, rush.can_use(sim))
            return Call(fn)

        lockout = rush.lockout(simulator)
        self.assertLess(
            lockout, BurningRush.END_LOCKOUT_LAG + BurningRush.END_LOCKOUT, "攻撃速度で縮んでいない",
        )
        self.assertGreater(lockout, BurningRush.END_LOCKOUT_LAG, "ラグまで縮んでいる")
        self._run(simulator, [
            SkillAction("burning_rush"),
            WaitAction(1.5),
            SkillAction("burning_rush"),     # 継続中に再度使用 → 中止（新しくは使わない）
            record("cancelled"),
            WaitAction(lockout * 0.9),
            record("still_locked"),
            WaitAction(lockout * 0.2),
            record("unlocked"),
        ])

        self.assertFalse(seen["cancelled"][1])
        self.assertFalse(seen["still_locked"][1])
        self.assertTrue(seen["unlocked"][1])

    def test_burning_rush_is_locked_after_it_runs_out_of_resources(self):
        """払えなくなって自然に終わったときも、中止と同じく END_LOCKOUT は使えない。

        HP の条件（50%以上）で弾かれているのと区別するため、判定の直前にHPを満タンに戻す。
        """
        simulator = self._simulator(frame_energy=0, crimson_gauge=0)
        rush = simulator.character.skill("burning_rush")
        hp = simulator.state.resources.get("hp")
        seen = {}

        def record(key):
            def fn(sim):
                hp.current = hp.maximum
                seen[key] = rush.can_use(sim)
            return Call(fn)

        lockout = rush.lockout(simulator)
        self._run(simulator, [
            SkillAction("burning_rush"),
            WaitUntil(lambda sim: sim.state.activity is None, poll=0.01),
            record("ended"),
            WaitAction(lockout * 1.1),
            record("unlocked"),
        ])

        self.assertFalse(seen["ended"])
        self.assertTrue(seen["unlocked"])

    # ---- イラプション［炎舞］の幸運の一撃の無効化 ----

    def _lucky_disabled(self, character, skill):
        context = _stat_context(character)
        context.skill = skill
        return StatCalculator().build(context).lucky_disabled

    def test_eruption_ability_disables_lucky_hits_on_burning_rush_too(self):
        """「幸運の一撃は発生しなくなる」はイラプションと発動元の両方に掛かる。"""
        character = twin_striker_crimson.SCENARIO.build()

        self.assertTrue(
            self._lucky_disabled(character, character.skill("burning_rush"))
        )
        self.assertTrue(self._lucky_disabled(character, Eruption(ratio=1.0)))
        # 対象外のスキルには掛からない（丸ごと幸運を殺していないこと）
        self.assertFalse(
            self._lucky_disabled(character, character.skill("lava_impact"))
        )

    def test_lucky_hits_come_back_without_the_ability(self):
        """アビリティを外せば元に戻る（他の経路から漏れていないこと）。"""
        character = twin_striker_crimson.SCENARIO.build()
        without = dataclasses.replace(
            character,
            abilities=[
                ability for ability in character.abilities
                if not isinstance(ability, EruptionFlameDance)
            ],
        )

        self.assertFalse(
            self._lucky_disabled(without, without.skill("burning_rush"))
        )

    # ---- 霊火の生成 ----

    def test_ignition_doubles_the_frame_energy_generated(self):
        """イグニッション中は生成される霊火が2倍になる。"""
        plain = self._simulator(frame_energy=0)
        plain_result = self._run(plain, [SkillAction("blaze_axe")])

        boosted = self._simulator(frame_energy=0)
        boosted_result = self._run(
            boosted, [SkillAction("ignition"), SkillAction("blaze_axe")]
        )

        self.assertGreater(plain_result.resource_generated["frame_energy"], 0)
        self.assertAlmostEqual(
            boosted_result.resource_generated["frame_energy"],
            plain_result.resource_generated["frame_energy"]
            * (1 + Ignition.FRAME_ENERGY_UP),
        )

    # ---- 炎舞エリア ----

    def test_lava_impact_creates_one_flame_area(self):
        """ラーヴァインパクト1回につき、炎舞エリアのダメージが tick 数ぶん出る。"""
        simulator = self._simulator()
        result = self._run(
            simulator, [SkillAction("lava_impact"), WaitAction(10)]
        )

        self.assertEqual(
            result.skill_count["flame_area"], len(FlameArea.attacks)
        )

    # ---- アビリティによる派生 ----

    def test_crimson_impact_becomes_usable_after_two_lava_impacts(self):
        """ラーヴァ2回でクリムゾンインパクトが押せるようになり、押すと派生元を消費せずに撃てる。"""
        simulator = self._simulator()
        ability = FallingFlameDanceFirst()
        lava = simulator.character.skill("lava_impact")

        self.assertFalse(use_crimson_impact(simulator), "ラーヴァ0回では押せない")
        ability.on_cast(lava, simulator)
        self.assertFalse(crimson_impact_ready(simulator.state))
        ability.on_cast(lava, simulator)
        self.assertTrue(crimson_impact_ready(simulator.state))

        before = len(simulator.events._queue)
        self.assertTrue(use_crimson_impact(simulator))
        self.assertEqual(len(simulator.events._queue) - before, 1)
        event = simulator.events.pop()
        self.assertIsInstance(event.skill, CrimsonImpact)
        self.assertTrue(event.free, "派生元のリキャスト/コストを消費しないこと")
        self.assertFalse(crimson_impact_ready(simulator.state), "押すと派生は消える")
        self.assertGreater(simulator.state.busy_until, simulator.state.time,
                           "モーションの間は次の操作を待たせる")

    def _rush_crits(self, simulator, count):
        """バーニングラッシュの会心を `count` 回、炎舞一閃に数えさせる。"""
        skill = simulator.character.skill("burning_rush")
        context = _stat_context(simulator.character)
        context.battle_state = simulator.state
        context.skill = skill
        context.attack = skill.attacks[0]
        StatCalculator().build(context)
        critical = AttackResult(
            time=0, skill=skill, attack=skill.attacks[0], damage=0, critical=True, lucky=False,
        )
        for _ in range(count):
            FlameFlash().on_hit(context, critical, simulator)

    def _pressed_final_strike(self, simulator):
        self.assertTrue(use_final_strike(simulator))
        strikes = [e.skill for _, _, e in simulator.events._queue if isinstance(getattr(e, "skill", None), FinalStrike)]
        self.assertEqual(len(strikes), 1)
        return strikes[0]

    def test_final_strike_becomes_usable_after_the_threshold(self):
        """ラッシュの会心が累計で届くと派生し、押すまで勝手には出ない。押すと派生は消える。"""
        simulator = self._sampled_simulator()
        self._rush_crits(simulator, FlameFlash.CRIT_THRESHOLD - 1)
        self.assertFalse(final_strike_ready(simulator.state))
        self.assertFalse(use_final_strike(simulator))
        self._rush_crits(simulator, 1)
        self.assertTrue(final_strike_ready(simulator.state))
        self.assertEqual(len(simulator.events._queue), 0, "押していないのに出た")
        self.assertEqual(self._pressed_final_strike(simulator).crits, FlameFlash.CRIT_THRESHOLD)
        self.assertFalse(final_strike_ready(simulator.state))
        self.assertGreater(simulator.state.busy_until, simulator.state.time)

    def test_final_strike_counts_only_the_last_rush(self):
        """最終ダメージは直前の1回のラッシュの会心の数（新しいラッシュで数え直す。派生までの累計は続く）。"""
        simulator = self._sampled_simulator()
        rush = simulator.character.skill("burning_rush")
        self._rush_crits(simulator, FlameFlash.CRIT_THRESHOLD - 3)
        FlameFlash().on_cast(rush, simulator)
        self._rush_crits(simulator, 3)
        self.assertEqual(self._pressed_final_strike(simulator).crits, 3)

    def test_pressing_the_rush_again_uses_the_derived_final_strike(self):
        """派生していれば、ラッシュ中にラッシュを押すと中止ではなく最後の一撃が出て、その後にラッシュが続く。"""
        for derived in (False, True):
            with self.subTest(derived=derived):
                simulator = self._sampled_simulator()
                actions = [SkillAction("burning_rush"), WaitAction(0.5)]
                if derived:
                    actions.append(Call(lambda sim: self._rush_crits(sim, FlameFlash.CRIT_THRESHOLD)))
                actions.append(SkillAction("burning_rush", interrupt=True))
                simulator.execute_action(Rotation(actions))
                simulator.run(until=4.0)
                counts = simulator.result.skill_count
                self.assertEqual(counts.get("final_strike", 0), int(derived))
                rush = simulator.character.skill("burning_rush")
                activity = simulator.state.activity
                channeling = activity is not None and activity.skill is rush
                self.assertEqual(channeling, derived, "派生が無ければラッシュは止まる")

    def test_eruption_stage_bands_match_the_chance_table(self):
        """段数の抽選が確率表どおりの帯に分かれていること（確率表の値には依存しない）。"""
        class _Roll:
            def __init__(self, value):
                self.value = value

            def random(self):
                return self.value

        # 上の段ほど狭い帯を占める。境界のすぐ内側/外側で段数が変わる
        threshold = 0.0
        for count in range(len(ERUPTION_STAGE_CHANCES), 0, -1):
            threshold += ERUPTION_STAGE_CHANCES[count - 1]
            self.assertEqual(
                eruption_stage_count(_Roll(threshold - 1e-9)), count
            )
        self.assertEqual(eruption_stage_count(_Roll(threshold + 1e-9)), 0)
        self.assertEqual(eruption_stage_count(_Roll(1 - 1e-9)), 0)

    def test_eruption_stage_chances_are_capped_in_proportion(self):
        """段の確率の合計が1を超えたら、段どうしの比を保って合計1に縮める。超えなければ変えない。"""
        self.assertIs(capped_stage_chances(ERUPTION_STAGE_CHANCES), ERUPTION_STAGE_CHANCES)
        over = (0.6, 0.5, 0.3)
        capped = capped_stage_chances(over)
        self.assertAlmostEqual(sum(capped), 1.0)
        for before, after in zip(over, capped):
            self.assertAlmostEqual(after / capped[0], before / over[0])

    # ---- 期待値モードの決定論 ----

    def test_random_derived_skills_fire_but_stay_seed_independent(self):
        """乱数で発動する派生スキルが、期待値モードでは seed に依存しないこと。

        DeterminismTest.test_expected_damage_is_seed_independent は「値が変わらない」
        しか見ないので、そもそも派生スキルが発動しているかをここで押さえる
        （発動していなければ、その不変条件は素通りしてしまう）。
        """
        scenario = twin_striker_crimson.SCENARIO
        result = scenario.run(expected_damage=True).result

        for name in ("eruption", "flame_spin", "crimson_impact"):
            with self.subTest(skill=name):
                self.assertGreater(
                    result.skill_damage.get(name, 0), 0,
                    f"{name} が発動していない",
                )

        values = {
            scenario.run(seed=seed, expected_damage=True).result.total_damage
            for seed in range(5)
        }
        self.assertEqual(len(values), 1)


# ---------------------------------------------------------------------------
# アビリティツリー（DAG + ポイント制）
# ---------------------------------------------------------------------------

class TargetInvariantTest(unittest.TestCase):
    """対象（敵）のHPのモデルと、それを見る効果の性質（値ではなく性質だけを見る）。"""

    def test_target_hp_goes_down_by_the_damage_dealt(self):
        """無敵のラインに届かない限り、対象の減ったHPは与えたダメージの合計と一致する。"""
        target = Target(max_hp=1e12)
        simulator = twin_striker_crimson.SCENARIO.run(
            expected_damage=True, target=target
        )
        lost = target.max_hp - simulator.state.target.hp

        self.assertAlmostEqual(
            lost, simulator.result.total_damage,
            delta=simulator.result.total_damage * 1e-9,
        )

    def test_target_hp_stops_at_the_invulnerable_line(self):
        """無敵のラインより下には減らない。ダメージの記録はその後も続く。"""
        target = Target(max_hp=1000, invulnerable_ratio=0.1)
        simulator = twin_striker_crimson.SCENARIO.run(
            expected_damage=True, target=target
        )

        self.assertAlmostEqual(simulator.state.target.hp, 100)
        self.assertTrue(simulator.state.target.invulnerable)
        self.assertGreater(simulator.result.total_damage, target.max_hp)

    def test_initial_hp_does_not_start_below_the_invulnerable_line(self):
        state = TargetState(
            Target(max_hp=1000, invulnerable_ratio=0.3, initial_ratio=0.1)
        )
        self.assertAlmostEqual(state.hp, 300)

    def test_invalid_target_is_rejected(self):
        for kwargs in (
            {"max_hp": 0},
            {"max_hp": 1, "invulnerable_ratio": 1.5},
            {"max_hp": 1, "initial_ratio": -0.1},
        ):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                Target(**kwargs)

    # ---- 幻夢2部位（対象の失ったHPに応じて） ----

    def test_genmu_two_piece_grows_with_lost_hp_and_caps_below_30_percent(self):
        """失ったHPに対して単調に増え、満タンで0、残り30%以下で最大になる。"""
        effect = GenmuTwoPiece()
        state = BattleState()
        state.target = TargetState(Target(max_hp=1000))

        bonuses = []
        for hp in (1000, 900, 700, 500, 300, 100):
            state.target.hp = hp
            bonuses.append(effect.bonus(state))

        self.assertEqual(bonuses[0], 0.0)
        self.assertEqual(bonuses, sorted(bonuses))
        self.assertAlmostEqual(bonuses[-2], GenmuTwoPiece.MAX_FINAL_DMG_BONUS)
        self.assertAlmostEqual(bonuses[-1], GenmuTwoPiece.MAX_FINAL_DMG_BONUS)

    def test_genmu_two_piece_is_at_max_without_a_target(self):
        """対象のモデルが無いときは最大（対象を渡さない既存のシナリオの挙動）。"""
        self.assertEqual(
            GenmuTwoPiece().bonus(BattleState()), GenmuTwoPiece.MAX_FINAL_DMG_BONUS
        )

    # ---- 特殊攻撃スタックの強化（対象のHPで変わる） ----

    def test_special_hit_enhancement_follows_the_target_hp(self):
        """HP80%以上では強化なし、80%を下回ると +30% から始まり、HPが下がるほど増えて
        30%以下で最大（+100%）。"""
        state = BattleState()
        state.target = TargetState(Target(max_hp=1000))

        def enhancement(hp):
            state.target.hp = hp
            return SpecialHitStack.enhancement(state)

        self.assertEqual(enhancement(1000), 0.0)
        self.assertEqual(enhancement(800), 0.0)
        self.assertAlmostEqual(enhancement(799.999), SpecialHitStack.ENHANCE_MIN, places=4)

        falling = [enhancement(hp) for hp in (790, 700, 550, 400, 300, 100)]
        self.assertEqual(falling, sorted(falling))
        self.assertAlmostEqual(falling[-2], SpecialHitStack.ENHANCE_MAX)
        self.assertAlmostEqual(falling[-1], SpecialHitStack.ENHANCE_MAX)

    def test_special_hit_enhancement_is_at_max_without_a_target(self):
        """対象のモデルが無いときは最大（対象を渡さない既存のシナリオの挙動）。"""
        self.assertEqual(
            SpecialHitStack.enhancement(BattleState()), SpecialHitStack.ENHANCE_MAX
        )

    # ---- 自身のHPが対象より高い場合 ----

    def test_hp_advantage_compares_hp_ratios(self):
        """HPは割合どうしで比べる。対象の実数HPが自分よりずっと多くても、割合で下回れば乗る。
        満タンどうし（100% 対 100%）では乗らない。対象が無ければ乗る。"""
        character = twin_striker_crimson.build_character()
        simulator = Simulator(character, target=Target(max_hp=1e9))
        own_hp = simulator.state.resources.get("hp").current
        self.assertGreater(simulator.state.target.hp, own_hp)

        full = simulator.final_stat().dmg_bonus
        simulator.state.target.hp = 0.999e9      # 実数はまだ自分の何千倍もある
        scratched = simulator.final_stat().dmg_bonus
        without_target = Simulator(character).final_stat().dmg_bonus

        self.assertGreater(scratched, full)
        self.assertAlmostEqual(scratched, without_target)

    def test_hp_advantage_counts_souls_at_cast(self):
        """「炎魂があれば+7.5%」は発動時の炎魂で決まる。墜炎の宿命が最後の炎魂を消費しても、
        その発動の攻撃には+7.5%が乗る（消費後の炎魂0で数えると+5%になる）。"""
        character = twin_striker_crimson.build_character()
        seen = {}

        for souls in (0, 1):
            simulator = Simulator(
                character, expected_damage=True,
                target=Target(max_hp=1e9, initial_ratio=0.5),
            )
            simulator.state.resources.get("frame_soul").current = souls
            calculator = simulator.attack_resolver.damage_calculator
            original = calculator.calculate

            def calculate(context, souls=souls):
                if context.skill.name == "burning_cross" and souls not in seen:
                    seen[souls] = (
                        context.battle_state.resources.get("frame_soul").current,
                        context.final_stat.dmg_bonus,
                    )
                return original(context)

            calculator.calculate = calculate
            simulator.execute_action(Rotation([SkillAction("burning_cross")]))
            simulator.run()

        left, consumed_bonus = seen[1]
        self.assertEqual(left, 0)   # 墜炎の宿命が消費して、命中時は0
        self.assertAlmostEqual(
            consumed_bonus - seen[0][1],
            TwinStrikerCommonPassive.HP_ADVANTAGE_DAMAGE
            * TwinStrikerCommonPassive.HP_ADVANTAGE_SOUL_BOOST,
        )


CRIMSON_TREE = TWIN_STRIKER_CRIMSON_ABILITY_TREE

# 「炎舞破斬」まで一直線に降りる前半の経路（後半の入口 crimson_endurance_3_1 の親の片方）
PATH_TO_BREAKING_SLASH = (
    "crimson_endurance_1_1",
    "crimson_burning_charge",
    "crimson_strength_flame_armor_break",
    "crimson_flame_armor_break",
    "crimson_endurance_flame_armor_break",
    "crimson_flame_breaking_slash",
)


def _crimson_builder():
    return CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON,
        pattern=NO_PSYCHOSCOPE,
        ability_pattern=CRIMSON_TREE,
    ).stat(BASE_STAT)


def _selectable_order(nodes, already_selected=()):
    """実際に選べる順序（親のどれか1つが選択済みになった順）に並べ替える。

    DAG なので「親が全部先」ではなく「親のどれか1つが先」で足りる。
    """
    selected = set(already_selected)
    remaining = list(nodes)
    order = []
    while remaining:
        ready = [
            node for node in remaining
            if not CRIMSON_TREE.find_parents(node.id)
            or any(p.id in selected for p in CRIMSON_TREE.find_parents(node.id))
        ]
        if not ready:
            raise AssertionError(
                f"unreachable nodes: {[node.id for node in remaining]}"
            )
        for node in ready:
            order.append(node)
            selected.add(node.id)
            remaining.remove(node)
    return order


class AbilityPatternStructureTest(unittest.TestCase):
    """アビリティツリーは木ではなく DAG（合流あり）である。"""

    def test_children_and_parents_agree(self):
        """children の全ての辺が find_parents からも見えること。"""
        for node in CRIMSON_TREE.nodes():
            for child in node.children:
                self.assertIn(
                    node.id, [p.id for p in CRIMSON_TREE.find_parents(child.id)]
                )

    def test_only_roots_have_no_parent(self):
        rootless = [
            node.id for node in CRIMSON_TREE.nodes()
            if not CRIMSON_TREE.find_parents(node.id)
        ]
        self.assertCountEqual(rootless, [root.id for root in CRIMSON_TREE.roots])

    def test_merged_nodes_are_shared_instances(self):
        """合流ノードは同じインスタンスを共有している（コピーではない）。"""
        merged = CRIMSON_TREE.find_node("crimson_endurance_2_1")
        parents = CRIMSON_TREE.find_parents(merged.id)
        self.assertGreater(len(parents), 1)
        for parent in parents:
            self.assertTrue(any(child is merged for child in parent.children))

    def test_duplicate_ids_are_rejected(self):
        """別インスタンスで同じidを使うのは（合流ではなく）id衝突なので落とす。"""
        ability = CRIMSON_TREE.find_node("crimson_soul_flame").ability
        with self.assertRaises(ValueError):
            AbilityPattern(
                id="dup", display_name="dup",
                roots=(
                    AbilityNode(id="same", display_name="A", ability=ability),
                    AbilityNode(id="same", display_name="B", ability=ability),
                ),
            )

    def test_second_half_cannot_hold_a_first_half_child(self):
        """後半ノードの下に前半ノードがぶら下がるのは書き間違い。"""
        ability = CRIMSON_TREE.find_node("crimson_soul_flame").ability
        first = AbilityNode(id="first", display_name="A", ability=ability)
        second = AbilityNode(
            id="second", display_name="B", ability=ability,
            children=(first,), section=SECOND_HALF,
        )
        with self.assertRaises(ValueError):
            AbilityPattern(id="mixed", display_name="mixed", roots=(second,))


class TwinStrikerCrimsonAbilityTreeTest(unittest.TestCase):
    """炎舞アビリティツリーの構造とポイント制。

    ノードの効果ではなく「選べる順序」と「使えるポイント」を見るので、
    数値ノードの値（耐久力+30 など）を調整しても落ちない。
    """

    def test_section_sizes(self):
        self.assertEqual(len(CRIMSON_TREE.section_nodes(FIRST_HALF)), 30)
        self.assertEqual(len(CRIMSON_TREE.section_nodes(SECOND_HALF)), 29)

    def test_selecting_a_child_before_its_parent_fails(self):
        with self.assertRaises(ValueError):
            _crimson_builder().ability("crimson_burning_charge")

    def test_selecting_the_same_node_twice_fails(self):
        builder = _crimson_builder().ability("crimson_endurance_1_1")
        with self.assertRaises(ValueError):
            builder.ability("crimson_endurance_1_1")

    def test_unknown_node_fails(self):
        with self.assertRaises(ValueError):
            _crimson_builder().ability("no_such_node")

    def test_a_merged_node_is_unlocked_by_either_parent(self):
        """合流ノードは親のどちらか一方だけでも解禁される。"""
        merged = "crimson_endurance_2_1"
        via_strength = (
            "crimson_endurance_1_2",
            "crimson_raging_flame_edge_2",
            "crimson_strength_raging_flame_edge_2",
        )
        via_fire_atk = (
            "crimson_endurance_1_2",
            "crimson_raging_flame_edge_2",
            "crimson_fire_atk_raging_flame_edge_2",
        )
        for path in (via_strength, via_fire_atk):
            builder = _crimson_builder().ability(*path).ability(merged)
            self.assertEqual(builder.ability_points_spent, 31 + len(path) + 1)

    # ---- ポイント制 ----

    def test_fixed_points_are_counted_before_anything_is_selected(self):
        """共通アビリティ(30) + 炎舞型(1) は木の外だが前半のポイントを使っている。"""
        self.assertEqual(_crimson_builder().ability_points_spent, 31)

    def test_the_second_half_unlocks_at_fifty_first_half_points(self):
        builder = _crimson_builder().ability(*PATH_TO_BREAKING_SLASH)
        self.assertEqual(builder.ability_points_spent, 37)

        # 親（炎舞破斬）は取れているが、前半のポイントがまだ50に届かない
        with self.assertRaises(ValueError):
            builder.ability("crimson_endurance_3_1")

        rest = [
            node for node in CRIMSON_TREE.section_nodes(FIRST_HALF)
            if node.id not in PATH_TO_BREAKING_SLASH
        ]
        filler = _selectable_order(rest, already_selected=PATH_TO_BREAKING_SLASH)[:13]
        builder.ability(*[node.id for node in filler])

        self.assertEqual(builder.ability_points_spent, 50)
        builder.ability("crimson_endurance_3_1")
        self.assertEqual(builder.ability_points_spent, 51)

    def test_the_point_limit_stops_further_selection(self):
        builder = _crimson_builder()
        order = _selectable_order(CRIMSON_TREE.section_nodes(FIRST_HALF))
        builder.ability(*[node.id for node in order])
        self.assertEqual(builder.ability_points_spent, 61)

        second = _selectable_order(
            CRIMSON_TREE.section_nodes(SECOND_HALF),
            already_selected=[node.id for node in order],
        )
        builder.ability(*[node.id for node in second[:9]])
        self.assertEqual(builder.ability_points_spent, 70)

        with self.assertRaises(ValueError):
            builder.ability(second[9].id)

    # ---- ステータスノードの効果 ----

    def test_stat_nodes_reach_the_stats(self):
        """耐久力/火属性攻撃力のノードが WorkingStat と FinalStat に届く。"""
        plain = _crimson_builder().build()
        # 耐久力1-2 → 怒炎狂鋭・二 → 炎属性攻撃力（耐久力1個・火属性攻撃力1個）
        geared = _crimson_builder().ability(
            "crimson_endurance_1_2",
            "crimson_raging_flame_edge_2",
            "crimson_fire_atk_raging_flame_edge_2",
        ).build()

        base_working = _working_stat(plain)
        node_working = _working_stat(geared)

        self.assertAlmostEqual(node_working.endurance - base_working.endurance, 30)
        self.assertAlmostEqual(
            node_working.atk_fire_element - base_working.atk_fire_element, 5
        )
        self.assertAlmostEqual(
            _final_stat(geared).atk_fire_element
            - _final_stat(plain).atk_fire_element,
            5,
        )

    def test_strength_nodes_reach_the_attack_power(self):
        """筋力ノードはメインステータス→攻撃力の変換を通る。"""
        plain = _crimson_builder().build()
        geared = _crimson_builder().ability(
            "crimson_endurance_1_1",
            "crimson_burning_charge",
            "crimson_strength_flame_armor_break",
        ).build()

        base = _working_stat(plain)
        working = _working_stat(geared)
        self.assertAlmostEqual(working.strength - base.strength, 10)
        self.assertGreater(_final_stat(geared).atk, _final_stat(plain).atk)


class DefenseInvariantTest(unittest.TestCase):
    """敵の防御力の式（DamageCalculator._defense_multiplier）。

        敵の防御力 = (基礎防御力 － 防御力ダウン) × (1 － 防御力無視%)
        防御係数   = 1 － 敵の防御力 ÷ (敵の防御力 + 6500)

    基礎防御力の値そのものは見ず、式の性質（単調性・丸め・会心限定）だけを見る。
    """

    JOB = types.SimpleNamespace(damage_type="physical")
    SOFTENING = 6500

    def _multiplier(self, is_critical=False, **fields):
        stat = _synthetic_context(crit=0, luck=0).final_stat
        for name, value in fields.items():
            setattr(stat, name, value)
        return DamageCalculator()._defense_multiplier(stat, self.JOB, is_critical)

    def _expected(self, defense):
        return 1 - defense / (defense + self.SOFTENING)

    def test_no_correction_matches_the_base_defense(self):
        base = DamageCalculator.DEFENSE_PHYSICAL
        self.assertAlmostEqual(self._multiplier(), self._expected(base))

    def test_defense_down_is_subtracted_before_the_ignore(self):
        """ダウンは引き算、無視は掛け算で、この順に適用される。"""
        base = DamageCalculator.DEFENSE_PHYSICAL
        down, ignore = base / 4, 0.5

        self.assertAlmostEqual(
            self._multiplier(defense_down=down, defense_ignore=ignore),
            self._expected((base - down) * (1 - ignore)),
        )

    def test_more_ignore_never_lowers_the_damage(self):
        """無視率を上げると防御係数は単調に増える（＝ダメージが減らない）。"""
        multipliers = [
            self._multiplier(defense_ignore=ignore)
            for ignore in (0.0, 0.1, 0.25, 0.5, 1.0)
        ]
        self.assertEqual(multipliers, sorted(multipliers))

    def test_full_ignore_removes_the_defense_entirely(self):
        self.assertAlmostEqual(self._multiplier(defense_ignore=1.0), 1.0)

    def test_rates_and_defense_are_clamped(self):
        """無視率が100%を超えても、防御力が負になっても係数は1で止まる。

        丸めないと防御力が負になり、防御係数が1を超えて（＝ダメージが増えて）しまう。
        """
        self.assertAlmostEqual(self._multiplier(defense_ignore=3.0), 1.0)
        self.assertAlmostEqual(self._multiplier(defense_down=1e9), 1.0)

    def test_crit_only_ignore_applies_to_critical_hits_only(self):
        """defense_ignore_crit は会心の一撃のときだけ効く（アビリティ「炎舞破甲」）。"""
        plain = self._multiplier()
        self.assertAlmostEqual(
            self._multiplier(defense_ignore_crit=0.22, is_critical=False), plain
        )
        self.assertGreater(
            self._multiplier(defense_ignore_crit=0.22, is_critical=True), plain
        )

    def test_crit_only_ignore_adds_to_the_constant_ignore(self):
        """常時の無視率と会心限定の無視率は加算されてから丸められる。"""
        base = DamageCalculator.DEFENSE_PHYSICAL
        self.assertAlmostEqual(
            self._multiplier(
                defense_ignore=0.3, defense_ignore_crit=0.2, is_critical=True
            ),
            self._expected(base * 0.5),
        )

    def test_the_ability_reaches_the_final_stat(self):
        """「炎舞破甲」の無視率が FinalStat まで届く（配線だけを見る）。"""
        character = _plain_crimson()
        plain = _final_stat(character).defense_ignore_crit

        armored = dataclasses.replace(character, abilities=[FlameArmorBreak()])
        self.assertAlmostEqual(
            _final_stat(armored).defense_ignore_crit,
            plain + FlameArmorBreak.DEFENSE_IGNORE,
        )


class ResourceSpendHookTest(unittest.TestCase):
    """Modifier.on_resource_spend（消費の通知）。"""

    class _Watcher(Modifier):
        """1つのリソースの消費だけを記録する。"""

        def __init__(self, watched):
            self.watched = watched
            self.seen = []

        def on_resource_spend(self, name, spent, simulator):
            if name != self.watched:
                return
            self.seen.append(spent)

    def _simulator(self, watcher):
        character = twin_striker_crimson.SCENARIO.build()
        return Simulator(
            dataclasses.replace(character, factors=(*character.factors, watcher))
        )

    def test_the_hook_receives_the_amount_actually_removed(self):
        """通知される量は0で頭打ちにした後の実際の減少量。"""
        watcher = self._Watcher("crimson_gauge")
        simulator = self._simulator(watcher)
        gauge = simulator.state.resources.get("crimson_gauge")
        gauge.current = 10

        simulator.spend_resource("crimson_gauge", 4)
        simulator.spend_resource("crimson_gauge", 999)   # 残高を超える

        self.assertEqual(watcher.seen, [4, 6])
        self.assertEqual(gauge.current, 0)

    def test_other_resources_are_still_dispatched(self):
        """名前で弾くのはハンドラの責務で、ディスパッチ自体は全リソースに来る。"""
        watcher = self._Watcher("hp")
        simulator = self._simulator(watcher)
        simulator.state.resources.get("crimson_gauge").current = 10

        simulator.spend_resource("crimson_gauge", 5)
        self.assertEqual(watcher.seen, [])

        simulator.spend_resource("hp", 7)
        self.assertEqual(watcher.seen, [7])

    def test_raging_flame_edge_1_stacks_are_capped(self):
        """怒炎狂鋭・一：消費し続けても上限スタックを超えない。"""
        character = twin_striker_crimson.SCENARIO.build()
        ability = RagingFlameEdge1()
        simulator = Simulator(dataclasses.replace(character, abilities=[ability]))

        hp = simulator.state.resources.get("hp")
        for _ in range(20):
            hp.current = hp.maximum
            simulator.spend_resource("hp", hp.maximum * ability.LOSS_FRACTION)

        stacks = [
            active for active in simulator.state.active_modifiers
            if isinstance(active.modifier, RagingFlameEdge1Stack)
        ]
        self.assertEqual(len(stacks), 1)
        self.assertEqual(stacks[0].modifier.stacks, ability.CAP)

    def test_stacking_buff_shares_one_timer_refreshed_even_at_cap(self):
        # スタックするバフはタイマーが1つで、上限でも付くたびに効果時間が戻る
        from game_data.battle_helpers import add_stacks, count_active
        simulator = Simulator(twin_striker_crimson.SCENARIO.build())

        def stacks_and_expiry():
            actives = [a for a in simulator.state.active_modifiers
                       if isinstance(a.modifier, RagingFlameEdge1Stack)]
            return count_active(simulator.state, RagingFlameEdge1Stack), [a.expire_time for a in actives]

        add_stacks(simulator, RagingFlameEdge1Stack, RagingFlameEdge1Stack, 2, 3, 5)
        self.assertEqual(stacks_and_expiry(), (2, [5]))
        simulator.state.time = 4
        add_stacks(simulator, RagingFlameEdge1Stack, RagingFlameEdge1Stack, 5, 3, 5)
        self.assertEqual(stacks_and_expiry(), (3, [9]))
        simulator.state.time = 8
        add_stacks(simulator, RagingFlameEdge1Stack, RagingFlameEdge1Stack, 1, 3, 5)
        self.assertEqual(stacks_and_expiry(), (3, [13]))


class BattleStartHookTest(unittest.TestCase):
    """Modifier.on_battle_start と、最大チャージ数への加算。"""

    def _character(self, *abilities):
        character = twin_striker_crimson.SCENARIO.build()
        return dataclasses.replace(character, abilities=list(abilities))

    def _max_charges(self, character):
        simulator = Simulator(character)
        skill = simulator.character.skill("burning_cross")
        # snapshot は「一度でも問い合わせたスキル」しか載せないので先に触っておく
        simulator.state.recasts.ready(skill, 0)
        return simulator.state.recasts.snapshot(0)["burning_cross"]["max_charges"]

    def test_the_hook_runs_once_at_construction(self):
        """戦闘開始時フックが呼ばれ、Simulator が使える状態で渡される。"""
        seen = []

        class Recorder(Modifier):
            def on_battle_start(self, simulator):
                seen.append(simulator.state)

        simulator = Simulator(self._character(Recorder()))
        self.assertEqual(seen, [simulator.state])

    def test_cross_rush_adds_one_charge(self):
        """クロスラッシュを取るとバーニングクロスの最大チャージが1増える。"""
        without = self._max_charges(self._character())
        with_ability = self._max_charges(self._character(CrossRush()))

        self.assertEqual(without, BurningCross.max_charges)
        self.assertEqual(with_ability, without + CrossRush.CHARGE_BONUS)

    def test_the_bonus_does_not_leak_between_simulators(self):
        """加算は RecastManager インスタンスごと（Simulator をまたいで漏れない）。"""
        self._max_charges(self._character(CrossRush()))
        self.assertEqual(self._max_charges(self._character()), BurningCross.max_charges)

    def test_setting_the_bonus_twice_does_not_stack(self):
        """set なので、同じ発生源から二重に呼ばれても増えない。"""
        manager = RecastManager()
        manager.set_max_charge_bonus(BurningCross, 1)
        manager.set_max_charge_bonus(BurningCross, 1)

        manager.start(BurningCross(), 0)
        self.assertEqual(
            manager.snapshot(0)["burning_cross"]["max_charges"],
            BurningCross.max_charges + 1,
        )


class SkillCostsForTest(unittest.TestCase):
    """Skill.costs_for（発動時にコストを差し替えるフック）。"""

    def _simulator(self, *abilities):
        character = twin_striker_crimson.SCENARIO.build()
        return Simulator(
            dataclasses.replace(character, abilities=list(abilities)),
            expected_damage=True,
        )

    def test_the_free_flag_waives_the_cost_exactly_once(self):
        """バーニングチャージのフラグは1回の発動で消える。"""
        simulator = self._simulator(BurningCharge())
        skill = simulator.character.skill("burning_cross")
        cost = skill.costs[0].amount

        energy = simulator.state.resources.get("frame_energy")
        energy.current = cost * 3

        self.assertEqual(skill.costs_for(simulator), skill.costs)

        simulator.state._crimson_free_burning_cross = True
        self.assertEqual(skill.costs_for(simulator), ())

        simulator.execute_action(Rotation([SkillAction("burning_cross")]))
        simulator.run()
        self.assertEqual(energy.current, cost * 3)                  # 消費なし
        self.assertEqual(skill.costs_for(simulator), skill.costs)   # フラグは消えた

    def test_costs_for_has_no_side_effects(self):
        """SkillUseEvent が2回呼ぶので、問い合わせでフラグが消えてはいけない。"""
        simulator = self._simulator(BurningCharge())
        skill = simulator.character.skill("burning_cross")
        simulator.state._crimson_free_burning_cross = True

        self.assertEqual(skill.costs_for(simulator), ())
        self.assertEqual(skill.costs_for(simulator), ())


class TwinStrikerCrimsonAbilityInvariantTest(unittest.TestCase):
    """炎舞アビリティの配線（値ではなく、満たすべき性質だけを見る）。"""

    def _simulator(self, *abilities, expected_damage=True):
        character = twin_striker_crimson.SCENARIO.build()
        return Simulator(
            dataclasses.replace(character, abilities=list(abilities)),
            expected_damage=expected_damage,
        )

    def _final_stat_for(self, simulator, skill_name):
        skill = simulator.character.skill(skill_name)
        return simulator.timing.final_stat(simulator, skill)

    def _hit(self, ability, simulator, skill_name, times=1):
        """on_hit を times 回だけ直接叩く（ダメージ解決は要らない性質のとき用）。"""
        context = types.SimpleNamespace(
            skill=simulator.character.skill(skill_name),
            battle_state=simulator.state,
        )
        for _ in range(times):
            ability.on_hit(context, None, simulator)

    # ---- 炎舞連撃 ----

    def test_flame_chain_accumulates_and_resets_on_cast(self):
        """バーニングラッシュのヒットで貯まり、対象スキルの発動で使い切る。"""
        ability = FlameChain()
        simulator = self._simulator(ability)
        self._hit(ability, simulator, "burning_rush", times=4)

        lava = simulator.character.skill("lava_impact")
        ability.on_cast(lava, simulator)
        self.assertAlmostEqual(
            self._final_stat_for(simulator, "lava_impact").final_dmg_bonus,
            4 * ability.PER_HIT,
        )

        # 使ったら 0 に戻る（次の発動は貯め直し）
        ability.on_cast(lava, simulator)
        self.assertAlmostEqual(
            self._final_stat_for(simulator, "lava_impact").final_dmg_bonus, 0
        )

    def test_flame_chain_is_capped(self):
        ability = FlameChain()
        simulator = self._simulator(ability)
        self._hit(
            ability, simulator, "burning_rush",
            times=int(ability.CAP / ability.PER_HIT) + 20,
        )
        ability.on_cast(simulator.character.skill("lava_impact"), simulator)

        self.assertAlmostEqual(
            self._final_stat_for(simulator, "lava_impact").final_dmg_bonus,
            ability.CAP,
        )

    def test_flame_chain_only_boosts_its_target_skills(self):
        ability = FlameChain()
        simulator = self._simulator(ability)
        self._hit(ability, simulator, "burning_rush")
        ability.on_cast(simulator.character.skill("lava_impact"), simulator)

        self.assertAlmostEqual(
            self._final_stat_for(simulator, "blaze_axe").final_dmg_bonus, 0
        )

    # ---- 墜炎の宿命 ----

    def test_fallen_flame_fate_consumes_at_most_two_souls(self):
        ability = FallenFlameFate()
        simulator = self._simulator(ability)
        souls = simulator.state.resources.get("frame_soul")
        souls.current = souls.maximum

        ability.on_cast(simulator.character.skill("lava_impact"), simulator)
        self.assertEqual(souls.current, souls.maximum - ability.MAX_CONSUMED)

    def test_fallen_flame_fate_scales_with_the_souls_consumed(self):
        """消費したスタック数だけ、その回のスキルの火属性ボーナスが増える。"""
        ability = FallenFlameFate()
        empty = self._simulator(ability)
        empty.state.resources.get("frame_soul").current = 0
        lava = empty.character.skill("lava_impact")
        ability.on_cast(lava, empty)
        base = self._final_stat_for(empty, "lava_impact").fire_element_bonus

        full = self._simulator(ability)
        full.state.resources.get("frame_soul").current = ability.MAX_CONSUMED
        ability.on_cast(full.character.skill("lava_impact"), full)

        self.assertAlmostEqual(
            self._final_stat_for(full, "lava_impact").fire_element_bonus - base,
            ability.MAX_CONSUMED * ability.FIRE_ELEMENT_BONUS_PER_STACK,
        )

    def test_inferno_mastery_keeps_the_souls_during_ignition(self):
        """業炎の極意があるイグニッション中は、消費してもスタックが減らない。"""
        ability = FallenFlameFate()
        simulator = self._simulator(ability, InfernoMastery())
        souls = simulator.state.resources.get("frame_soul")
        souls.current = souls.maximum
        simulator.buff_manager.add(Ignition.Buff(), Ignition.duration)

        ability.on_cast(simulator.character.skill("lava_impact"), simulator)
        self.assertEqual(souls.current, souls.maximum)

    # ---- 焚攻（常時ON） ----

    def test_burn_attack_applies_to_every_skill(self):
        """敵の種別のモデルが無いので、常に精鋭以上を相手にしている前提で常時乗る。"""
        plain = self._simulator()
        boosted = self._simulator(BurnAttack())

        for name in ("blaze_axe", "burning_rush", "lava_impact"):
            with self.subTest(skill=name):
                self.assertAlmostEqual(
                    self._final_stat_for(boosted, name).fire_element_bonus
                    - self._final_stat_for(plain, name).fire_element_bonus,
                    BurnAttack.FIRE_ELEMENT_BONUS,
                )


class CrimsonGaugeConversionStagesTest(unittest.TestCase):
    """炎舞ゲージの変換率が3段（率 × 回復効果 × 最終効果）であること。

    畳み込まずに FinalStat へ載せてあるのは、modify_final の段でも回復効果が
    積まれるため（炎舞エリア・迅速は攻撃速度を見る）。
    """

    def _stat(self, **fields):
        stat = _synthetic_context(crit=0, luck=0).final_stat
        for name, value in fields.items():
            setattr(stat, name, value)
        return stat

    def test_conversion_multiplies_the_three_stages(self):
        stat = self._stat(
            crimson_gauge_rate=0.2,
            crimson_gauge_up=0.5,
            crimson_gauge_final_up=0.25,
        )
        self.assertAlmostEqual(stat.crimson_gauge_conversion(), 0.2 * 1.5 * 1.25)

    def test_the_two_bonus_stages_are_independent(self):
        """回復効果と最終効果は同じバケットではない（掛け算で合成される）。"""
        both = self._stat(
            crimson_gauge_rate=0.2, crimson_gauge_up=1.0, crimson_gauge_final_up=1.0
        ).crimson_gauge_conversion()
        summed = self._stat(
            crimson_gauge_rate=0.2, crimson_gauge_up=2.0
        ).crimson_gauge_conversion()

        self.assertAlmostEqual(both, 0.2 * 4)
        self.assertAlmostEqual(summed, 0.2 * 3)

    def test_a_zero_rate_stays_zero(self):
        """率0のジョブでは、いくら回復効果が乗っても何も変換されない。"""
        stat = self._stat(crimson_gauge_up=5.0, crimson_gauge_final_up=5.0)
        self.assertEqual(stat.crimson_gauge_conversion(), 0)


# ---------------------------------------------------------------------------
# 因子（極性 / クラス因子 / 実像因子と虚妄エネルギー）
# ---------------------------------------------------------------------------

def _crimson_simulator(*factors, expected_damage=True):
    """炎舞のビルドに因子だけを差し替えたシミュレータ。"""
    character = dataclasses.replace(
        twin_striker_crimson.SCENARIO.build(), factors=tuple(factors)
    )
    return Simulator(character, expected_damage=expected_damage)


def _working_stat_with_buffs(simulator):
    """いま有効なバフを含めた生ステータス（`modify_active_raw` 適用後）。"""
    context = DamageContext(
        battle_state=simulator.state,
        character=simulator.character,
        skill=NO_SKILL,
        attack=None,
    )
    StatCalculator().build_working(context)
    return context.working_stat


class NonStackingBuffInvariantTest(unittest.TestCase):
    """重ならないバフ（BuffManager.refresh）は付け直すと効果時間が更新されるだけ。

    以前、重ならないバフを add で積んでいた間は、1分間のローテーションで3重に乗り、
    合計ダメージが実測（約90M）より36%高く出ていた。
    """

    def test_refresh_replaces_the_same_kind_and_extends_it(self):
        simulator = _crimson_simulator()
        manager = simulator.buff_manager
        manager.refresh(Ignition.Buff(), 10)
        simulator.state.time = 4.0
        manager.refresh(Ignition.Buff(), 10)

        active = [a for a in simulator.state.active_modifiers
                  if isinstance(a.modifier, Ignition.Buff)]
        self.assertEqual(len(active), 1)
        self.assertAlmostEqual(active[0].expire_time, 14.0)

        # 先に外した方の失効イベントが来ても、付け直した方は消えない
        simulator.run()
        self.assertEqual(simulator.state.time, 14.0)


class FirstHitClockTest(unittest.TestCase):
    """戦闘時間を最初のヒットから数える打ち切り（`Simulator.run(from_first_hit=True)`）。"""

    def _hit_times(self, from_first_hit):
        simulator = _crimson_simulator()
        times = []
        record = simulator.result.record

        def spy(combat):
            times.append(combat.time)
            return record(combat)

        simulator.result.record = spy
        actions = [WaitAction(2.0)]
        for _ in range(8):
            actions += [SkillAction("blazing_swing"), WaitAction(1.0)]
        simulator.execute_action(Rotation(actions))
        simulator.run(until=3.0, from_first_hit=from_first_hit)
        return simulator, times

    def test_duration_counts_from_the_first_hit(self):
        simulator, times = self._hit_times(True)
        first = simulator.result.first_hit_time
        self.assertEqual(first, times[0])
        self.assertGreater(first, 2.0)
        self.assertLessEqual(max(times), first + 3.0)
        self.assertGreater(max(times), 3.0)   # 開始から数えれば打ち切られていたヒット

    def test_duration_counts_from_the_start_by_default(self):
        _, times = self._hit_times(False)
        self.assertLessEqual(max(times), 3.0)


class HitFractionInvariantTest(unittest.TestCase):
    """発動時間は「発動→次のスキルを使えるまで」で、ヒットはその割合（Attack.at）の位置に来る。"""

    def _hits(self, simulator, rotation):
        times = []
        record = simulator.result.record

        def spy(combat):
            times.append((combat.time, combat.skill.name))
            return record(combat)

        simulator.result.record = spy
        simulator.execute_action(rotation)
        simulator.run()
        return times

    def test_next_action_waits_for_the_whole_cast_time(self):
        simulator = _crimson_simulator()
        vortex = simulator.character.skill("vortex_impact")
        cast = simulator.timing.for_skill(simulator, vortex).activation_time
        swing_casts = []
        swing_skill = simulator.character.skill("blazing_swing")
        on_use = swing_skill.on_use

        def spy(sim):
            # スイングの発動からヒットまで（発動時間×1段目のヒットの位置）。使った時点の攻撃速度で決まる
            swing_casts.append(
                sim.timing.for_skill(sim, swing_skill).activation_time * swing_skill.STAGES[0][0].at
            )
            on_use(sim)

        swing_skill.on_use = spy
        try:
            hits = self._hits(simulator, Rotation(
                [SkillAction("vortex_impact"), SkillAction("blazing_swing")]
            ))
        finally:
            del swing_skill.on_use
        swing = min(t for t, name in hits if name == "blazing_swing")
        self.assertAlmostEqual(swing - swing_casts[0], cast, places=6)

    def test_hits_land_at_their_fraction_of_the_cast_time(self):
        simulator = _crimson_simulator()
        vortex = simulator.character.skill("vortex_impact")
        cast = simulator.timing.for_skill(simulator, vortex).activation_time

        hits = self._hits(simulator, Rotation([SkillAction("vortex_impact")]))
        landed = sorted(t for t, name in hits if name == "vortex_impact")
        for time, attack in zip(landed, vortex.attacks):
            self.assertAlmostEqual(time, attack.at * cast, places=6)

    def test_ultimate_cast_time_does_not_scale_with_attack_speed(self):
        simulator = _crimson_simulator()
        vortex = simulator.character.skill("vortex_impact")
        self.assertEqual(
            simulator.timing.for_skill(simulator, vortex).activation_time,
            vortex.cast_time,
        )


class FlameSpinTriggerInvariantTest(unittest.TestCase):
    """重なったフレイムスピンは不発にならず、**ダメージが二重に出ないだけ**（実測で確認）。

    2つ目は裏で進み、1つ目の最後のヒットより後のヒットだけが出る。発動元が3つ
    （炎舞奥義・クラス因子X9・実像因子X4）あっても、判定は `FlameSpin.attacks_for` の1箇所。
    """

    def _spin_hits(self, second_delay):
        # 重なりで落とすのは `Season.flame_spin_overlap_drops` のとき（S3 の実測の挙動。S4 は落とさない＝`test_s4_crimson`）
        character = twin_striker_crimson.SCENARIO.build()
        season = dataclasses.replace(character.job.season, flame_spin_overlap_drops=True)
        character = dataclasses.replace(
            character, job=dataclasses.replace(character.job, season=season), factors=(),
        )
        simulator = Simulator(character, expected_damage=True)
        times = []
        record = simulator.result.record

        def spy(combat):
            if combat.skill.name == "flame_spin":
                times.append(combat.time)
            return record(combat)

        simulator.result.record = spy
        self.assertTrue(try_trigger_flame_spin(simulator, FlameSpin()))
        simulator.trigger_skill(FlameSpin(), delay=second_delay)
        simulator.run()
        return times

    def test_overlapping_hits_are_dropped_but_the_rest_continue(self):
        # 1つ目の途中（2ヒットぶん後）で2つ目 → 2つ目の最後の2ヒットだけが出る
        second = 2 * FLAME_SPIN_INTERVAL
        times = self._spin_hits(second)

        self.assertEqual(len(times), FLAME_SPIN_HITS + 2)
        self.assertEqual(times, sorted(times))
        self.assertEqual(len(set(round(t, 9) for t in times)), len(times))

    def test_a_spin_after_the_previous_one_ends_is_not_cut(self):
        times = self._spin_hits(FLAME_SPIN_DURATION + FLAME_SPIN_INTERVAL)
        self.assertEqual(len(times), 2 * FLAME_SPIN_HITS)

    def test_the_genmou_bonus_only_applies_to_that_activation(self):
        """滅妄ダメージの上乗せは、それを持たせた発動の攻撃にだけ乗る。"""
        boosted = FlameSpin(genmou_bonus=0.5)
        plain = FlameSpin()
        simulator = _crimson_simulator()

        self.assertAlmostEqual(
            simulator.timing.final_stat(simulator, boosted).dmg_genmou
            - simulator.timing.final_stat(simulator, plain).dmg_genmou,
            0.5,
        )


class ModuleInvariantTest(unittest.TestCase):
    """モジュール（パワーコア）のリンクレベル→効果と、リンク効果の配線。

    数値そのものではなく「どのレベルで有効になるか」「どのフィールドへ届くか」を見る。
    """

    # ステータスを持たないレベル帯を使って、リンク効果だけを取り出せるコア
    # （物理耐性は Lv1/Lv2 が物理防御力だけ＝未実装、特攻回復強化の Lv2 は魔法攻撃力だけ）
    STAT_FREE_CORES = (("physical_resist", 12), ("special_heal_boost", 4))

    def _working(self, *modules):
        builder = _magic_builder().stat(BASE_STAT)
        for name, link_level in modules:
            builder.module(name, link_level)
        return _working_stat(builder.build())

    def test_link_level_thresholds_select_the_effect_level(self):
        """1/4/8/12/16/20 が Lv1~6 の境界（届いていなければ Lv0＝効果なし）。"""
        self.assertEqual(effect_level(0), 0)
        for level, threshold in enumerate(LINK_THRESHOLDS, start=1):
            with self.subTest(level=level):
                self.assertEqual(effect_level(threshold), level)
                self.assertEqual(effect_level(threshold - 1), max(level - 1, 0))
        self.assertEqual(effect_level(99), MAX_LEVEL)

    def test_every_core_has_one_value_per_level(self):
        for core in MODULE_REGISTRY:
            for key, values in core.VALUES.items():
                with self.subTest(core=core.name, key=key):
                    self.assertEqual(len(values), MAX_LEVEL)

    def test_value_keys_reach_a_real_stat_field(self):
        """`_` で始まらないキーは WorkingStat のフィールドに解決できること。

        センチネル（適応物理/魔法攻撃力・適応筋力/知力/敏捷）はジョブごとに
        行き先が変わるので、全ジョブで確かめる。
        """
        sentinels = (ADAPTIVE_ATK, ADAPTIVE_ATK_UP, ADAPTIVE_MAIN_STAT)
        fields = {f.name for f in dataclasses.fields(WorkingStat)}

        for core in MODULE_REGISTRY:
            for key in core.VALUES:
                if key.startswith("_"):
                    continue
                with self.subTest(core=core.name, key=key):
                    if key in sentinels:
                        for job in ALL_JOBS:
                            self.assertIn(job.main_stat, fields)
                            self.assertIn(
                                "atk" if job.damage_type == "physical" else "atk_magic",
                                fields,
                            )
                    else:
                        self.assertIn(key, fields)

    def test_the_level_selects_the_row(self):
        """効果レベルに届いていない数値は 0 のまま。"""
        core = resolve("crit_focus", MODULE_REGISTRY, "module", 12)
        self.assertEqual(core.level, 4)
        self.assertEqual(core.value("dmg_crit"), 0)
        self.assertEqual(
            resolve("crit_focus", MODULE_REGISTRY, "module", 16).value("dmg_crit"),
            type(core).VALUES["dmg_crit"][4],
        )

    def test_adaptive_fields_follow_the_job(self):
        """「適応物理/魔法攻撃力」「適応筋力/知力/敏捷」の行き先はジョブで決まる。"""
        magic = _working_stat(
            _magic_builder().stat(BASE_STAT).module("elite_strike", 20).build()
        )
        plain_magic = _working_stat(_magic_builder().stat(BASE_STAT).build())

        self.assertGreater(magic.atk_magic, plain_magic.atk_magic)
        self.assertGreater(magic.intellect, plain_magic.intellect)
        # 物理側（筋力）はリンク効果ぶんしか増えない
        self.assertAlmostEqual(magic.atk, plain_magic.atk)

    def test_link_effect_is_two_per_total_link_level(self):
        """リンク効果＝リンクレベルの合計。1つにつき筋力/知力/敏捷/耐久力 +2。"""
        base = self._working()
        total = sum(link for _, link in self.STAT_FREE_CORES)
        boosted = self._working(*self.STAT_FREE_CORES)

        for field in ModuleLinkBonus.FIELDS:
            with self.subTest(field=field):
                self.assertAlmostEqual(
                    getattr(boosted, field) - getattr(base, field),
                    total * ModuleLinkBonus.PER_LINK,
                )

    def test_no_modules_means_no_link_effect(self):
        """モジュールを装備しなければリンク効果の Modifier も積まれない。"""
        character = _magic_builder().stat(BASE_STAT).build()
        self.assertEqual(
            [m for m in character.modules if isinstance(m, ModuleLinkBonus)], []
        )

    def test_building_twice_does_not_stack_the_link_effect(self):
        """build() を2回呼んでもリンク効果は1つだけ（ビルダーの状態を汚さない）。"""
        builder = _magic_builder().stat(BASE_STAT).module("crit_focus", 20)
        first = _working_stat(builder.build())
        second = _working_stat(builder.build())
        self.assertAlmostEqual(first.intellect, second.intellect)

    def test_a_link_level_is_required(self):
        builder = _magic_builder().stat(BASE_STAT)
        with self.assertRaises(ValueError):
            builder.module("crit_focus")

    def test_every_core_is_equippable_by_name(self):
        """レジストリの全コアが名前で引けて、どのジョブでも装備できる。"""
        for core in MODULE_REGISTRY:
            with self.subTest(core=core.name):
                character = (
                    _magic_builder().stat(BASE_STAT).module(core.name, 20).build()
                )
                self.assertTrue(
                    any(isinstance(m, core) for m in character.modules)
                )


if __name__ == "__main__":
    unittest.main()
