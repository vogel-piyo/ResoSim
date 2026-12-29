"""シーズン4の炎舞の仕組み（台湾版のゲーム内表示）の振る舞い。

炎舞ゲージの上限が攻撃力×100・ラッシュがゲージを払わない・熱き戦意（満タンの次のダメージで入り、
毎秒4%減って0で終わる、最終ダメージ+20%、ゲージを100%とみなす）・紅蓮の覚悟（究極スキルで入る）・
魂焔（20/50/80%の段・熱き戦意で2倍）・火焔奥義（イグニッションの延長、最大+5秒）と、実測に合わせたこと。
"""

import dataclasses
import unittest
from unittest import mock

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.actions import SkillAction, WaitAction
from engine.battle.battle_state import BattleState
from engine.rotation.rotation import Rotation
from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from game_data.abilities.twin_striker_crimson import (
    CrimsonResolve, CrossRush, FlameFocus, FlameSecretArt, SoulFlame,
)
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.battle_helpers import crimson_boiling, crimson_gauge_percent
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.factors.factor_build import FactorBuild
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.job_passives.twin_striker_crimson import (
    CrimsonGaugeConversion, notify_equipment, start_boiling,
)
from game_data.skills.twin_striker_crimson import (
    AXE_RECOVERY, CROSS_RECOVERY, BlazeAxe, BurningCross, BurningRush, FinalStrike, FlameSpin, Ignition,
)
from model.damage_context import NO_SKILL, DamageContext
from scenarios.base_stat import BASE_STAT


MASTERY = ("burning_rush", "lava_impact", "burning_cross", "ignition")


def crimson(*abilities):
    """S4 の炎舞（アビリティなし）。`abilities` は直接足すアビリティのインスタンス（木の道を通さずに試す）。"""
    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    ).stat(BASE_STAT)
    builder.apply_factor_build(FactorBuild(pattern=NO_PSYCHOSCOPE, selections=()))
    for name in MASTERY:
        builder.skill(name)
    character = builder.build()
    if abilities:
        character = dataclasses.replace(character, abilities=[*character.abilities, *abilities])
    return character


def final_stat(simulator, skill=NO_SKILL):
    context = DamageContext(battle_state=simulator.state, character=simulator.character,
                            skill=skill)
    StatCalculator().build(context)
    return context.final_stat


def fill_gauge(simulator):
    gauge = simulator.state.resources.get("crimson_gauge")
    gauge.current = gauge.maximum
    return gauge


def run_actions(simulator, actions, until=None):
    simulator.execute_action(Rotation(list(actions)))
    simulator.run(until=until)


class GaugeTest(unittest.TestCase):

    def test_gauge_maximum_is_attack_times_100(self):
        character = crimson()
        state = BattleState.from_character(character)
        sim = Simulator(character)
        self.assertAlmostEqual(
            state.resources.get("crimson_gauge").maximum,
            final_stat(sim).atk * 100,
        )

    def test_one_percent_of_damage_including_burning_rush(self):
        sim = Simulator(crimson(), expected_damage=True)
        run_actions(sim, [SkillAction("burning_rush"), WaitAction(1.0)], until=1.0)
        damage = sim.result.total_damage
        self.assertGreater(damage, 0)
        self.assertAlmostEqual(
            sim.result.resource_gained.get("crimson_gauge", 0.0),
            damage * CrimsonGaugeConversion.RATE * (1 + final_stat(sim).crimson_gauge_up),
            delta=damage * 1e-3,
        )

    def test_burning_rush_pays_hp_instead_of_gauge(self):
        sim = Simulator(crimson(), expected_damage=True)
        sim.state.resources.get("frame_energy").current = 0
        gauge = sim.state.resources.get("crimson_gauge")
        gauge.current = gauge.maximum * 0.5
        run_actions(sim, [SkillAction("burning_rush"), WaitAction(3.0)], until=3.0)
        self.assertEqual(sim.result.resource_spent.get("crimson_gauge", 0.0), 0.0)
        hp = sim.state.resources.get("hp")
        spent = sim.result.resource_spent.get("hp", 0.0)
        self.assertGreater(spent, 0)
        payments = spent / (hp.maximum * BurningRush.COST_RATE)
        self.assertAlmostEqual(payments, round(payments), places=6)


class BoilingBloodTest(unittest.TestCase):

    def test_full_gauge_boils_on_the_next_hit_drains_and_ends(self):
        sim = Simulator(crimson(), expected_damage=True)
        gauge = fill_gauge(sim)
        before = final_stat(sim).final_dmg_bonus
        run_actions(sim, [SkillAction("lava_impact")], until=1.0)
        self.assertTrue(crimson_boiling(sim.state))
        self.assertEqual(crimson_gauge_percent(sim.state), 100.0)
        # 最終ダメージの効果どうしは掛け算
        self.assertAlmostEqual((1 + final_stat(sim).final_dmg_bonus) / (1 + before),
                               1 + CrimsonGaugeConversion.BOILING_FINAL_DMG)
        # 毎秒4%減り、25秒で0になって終わる（その間ゲージは回復しない）
        run_actions(sim, [WaitAction(0.1)] * 300, until=30.0)
        self.assertFalse(crimson_boiling(sim.state))
        self.assertAlmostEqual(gauge.current, 0.0, delta=gauge.maximum * 1e-9)

    def test_resolve_boils_only_with_the_ultimate(self):
        sim = Simulator(crimson(CrimsonResolve()), expected_damage=True)
        fill_gauge(sim)
        run_actions(sim, [SkillAction("lava_impact")], until=1.0)
        self.assertFalse(crimson_boiling(sim.state))
        base_fire = final_stat(sim).fire_element_bonus
        run_actions(sim, [SkillAction("vortex_impact")], until=2.0)
        self.assertTrue(crimson_boiling(sim.state))
        self.assertAlmostEqual(final_stat(sim).fire_element_bonus - base_fire,
                               CrimsonResolve.FIRE_ELEMENT_BONUS)


class AbilityTest(unittest.TestCase):

    def test_soul_blaze_stacks_by_threshold_and_doubles_while_boiling(self):
        sim = Simulator(crimson(SoulFlame()))
        gauge = sim.state.resources.get("crimson_gauge")

        def atk_at(percent):
            gauge.current = gauge.maximum * percent
            return final_stat(sim).atk

        base = atk_at(0.0)
        one = atk_at(0.2) - base       # 1段ぶんの攻撃力の増分
        self.assertGreater(one, 0)
        for percent, stacks in ((0.19, 0), (0.5, 2), (0.85, 3)):
            with self.subTest(percent=percent):
                self.assertAlmostEqual(atk_at(percent) - base, one * stacks, places=6)
        gauge.current = gauge.maximum
        start_boiling(sim)
        self.assertAlmostEqual(final_stat(sim).atk - base, one * 3 * 2, places=6)

    def test_flame_secret_art_extends_ignition_up_to_five_seconds(self):
        sim = Simulator(crimson(FlameSecretArt()), expected_damage=True)
        sim.state.resources.get("frame_energy").current = 150
        run_actions(sim, [SkillAction("ignition"), SkillAction("burning_rush"), WaitAction(30.0)],
                    until=14.0)
        buff = next(a for a in sim.state.active_modifiers if isinstance(a.modifier, Ignition.Buff))
        extended = getattr(buff.modifier, "_extended", 0.0)
        self.assertGreater(extended, 0.0)
        self.assertLessEqual(extended, FlameSecretArt.MAX_EXTENSION + 1e-9)
        self.assertGreater(buff.expire_time, Ignition.duration)

    def test_flame_focus_reads_the_attack_speed_from_the_highest_primary_bonus(self):
        """ステータスハーモニーの行き先がファストのとき、その分の攻撃速度（×(0.6＋1.0)）も炎舞［集中］に入る
        （S4炎舞3分320金の実測）。"""
        from game_data.factor_patterns.element_symphony import _state
        from scenarios.twin_striker_crimson_320_gold import SCENARIO

        def rush_stat(stacks):
            sim = Simulator(SCENARIO.build(), expected_damage=True)
            if stacks:
                _state(sim.state).until.update({kind: 100.0 for kind in ("basic", "special", "mastery")})
            return sim.final_stat(sim.character.skill("burning_rush"))

        base, stacked = rush_stat(False), rush_stat(True)
        self.assertGreater(stacked.fast, base.fast)       # 行き先がファスト
        speed = stacked.general_attack_speed - base.general_attack_speed
        self.assertAlmostEqual(speed, 0.045 * 1.6)
        self.assertAlmostEqual(stacked.skill_dmg_bonus - base.skill_dmg_bonus, speed * FlameFocus.DAMAGE_PER_SPEED)

    def test_harmony_renewal_counts_the_old_and_the_new_stack(self):
        """ステータスハーモニーを付き直して行き先を決め直すとき、比べる率には消える前の分と新しい分の両方が入る。
        消えただけのときは消える前の分だけ（双炎型の6分間の実測）。"""
        from game_data.factor_patterns.element_symphony import ElementSymphonyCore, _retarget, _state
        from model.modifier import Modifier
        from scenarios.twin_striker_crimson_320_gold import SCENARIO

        per_stack = ElementSymphonyCore.PER_STACK
        for lead, renewed, expected in (
                (1.5, True, "fast"), (1.5, False, "luck"), (2.5, True, "luck")):
            with self.subTest(lead=lead, renewed=renewed):
                sim = Simulator(SCENARIO.build(), expected_damage=True)
                stat = sim.final_stat()

                class LuckBuff(Modifier):
                    amount = stat.fast - stat.luck + lead * per_stack

                    def modify_active_final(self, context):
                        context.final_stat.luck += self.amount

                state = _state(sim.state)
                state.until["special"] = 5.0
                _retarget(sim)
                self.assertEqual(state.target, "fast")
                sim.buff_manager.add(LuckBuff(), 3.0)     # 幸運がファストを lead スタック分だけ上回る
                state.until["special"] = 6.0
                _retarget(sim, ("special",) if renewed else ())
                self.assertEqual(state.target, expected)

    def test_harmony_destination_moves_only_when_a_stack_ends(self):
        """ステータスハーモニーの行き先は、付いている分が消えるとき（付き直しも）にだけ決め直す。途中で会心とファストの
        大小が入れ替わっても、別の種類が新しく付いても動かず、全部消えても残る（S4炎舞3分320金の実測）。"""
        from game_data.factor_patterns.element_symphony import ElementSymphonyCore, _retarget, _state
        from model.modifier import Modifier
        from scenarios.twin_striker_crimson_320_gold import SCENARIO

        class CritBuff(Modifier):
            def modify_active_final(self, context):
                context.final_stat.crit += 0.5

        sim = Simulator(SCENARIO.build(), expected_damage=True)
        rush = sim.character.skill("burning_rush")
        base = sim.final_stat(rush)
        state = _state(sim.state)
        state.until["basic"] = 5.0
        _retarget(sim)
        self.assertEqual(state.target, "fast")
        sim.buff_manager.add(CritBuff(), 3.0)       # 会心がファストを追い越す
        _retarget(sim)                              # スタックは同じなので決め直さない
        self.assertEqual(state.target, "fast")
        stat = sim.final_stat(rush)
        self.assertGreater(stat.crit, stat.fast)
        self.assertAlmostEqual(stat.fast - base.fast, ElementSymphonyCore.PER_STACK)
        state.until["special"] = 5.0                # 別の種類が付いても、同じ行き先に足すだけ
        _retarget(sim)
        self.assertEqual(state.target, "fast")
        self.assertAlmostEqual(sim.final_stat(rush).fast - base.fast, 2 * ElementSymphonyCore.PER_STACK)
        state.until["special"] = 6.0                # 付き直すと全部まとめて会心へ移る
        _retarget(sim)
        self.assertEqual(state.target, "crit")
        self.assertAlmostEqual(sim.final_stat(rush).fast, base.fast)

    def test_harmony_destination_stays_after_every_stack_ends(self):
        """全部消えたときに決めた行き先に、次に付いた分も入る（S4炎舞3分320金の実測）。"""
        from game_data.factor_patterns.element_symphony import _retarget, _state
        from model.modifier import Modifier
        from scenarios.twin_striker_crimson_320_gold import SCENARIO

        class CritBuff(Modifier):
            def modify_active_final(self, context):
                context.final_stat.crit += 0.5

        sim = Simulator(SCENARIO.build(), expected_damage=True)
        state = _state(sim.state)
        state.until["basic"] = 5.0
        _retarget(sim)
        state.until["basic"] = 0.0
        _retarget(sim)
        self.assertEqual(state.target, "fast")
        sim.buff_manager.add(CritBuff(), 3.0)       # 何も付いていない間に会心がファストを追い越す
        state.until["special"] = 5.0
        _retarget(sim)
        self.assertEqual(state.target, "fast")

    def test_highest_primary_compares_the_crit_after_crit_up(self):
        """「最も高い率」の判定の会心は、会心率に掛かる割合（crit_up）を掛けた後の値（S4炎舞3分320金の実測）。"""
        from model.final_stat import FinalStat
        stat = FinalStat(*([0.0] * 10))
        stat.crit, stat.fast, stat.crit_up = 0.72, 0.75, 0.075
        self.assertEqual(stat.highest_primary_name(), "crit")
        stat.crit_up = 0.0
        self.assertEqual(stat.highest_primary_name(), "fast")



if __name__ == "__main__":
    unittest.main()


def crimson_with_s4_raid(pieces):
    """S4 の炎舞にS4 のレイド防具（370）を `pieces` 部位着けたもの。"""
    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    ).stat(BASE_STAT)
    builder.apply_factor_build(FactorBuild(pattern=NO_PSYCHOSCOPE, selections=()))
    for name in MASTERY:
        builder.skill(name)
    for slot in ("head", "body", "arms", "legs")[:pieces]:
        builder.equip(slot, 370, ("crit",), kind="kyomou", series="s4_raid")
    return builder.build()


class S4RaidSetTest(unittest.TestCase):
    """S4 のレイド装備の炎舞のセット効果（`equipment_series.S4CrimsonTwoPiece`/`FourPiece`）。"""

    def test_series_goes_only_on_s4_levels(self):
        from game_data.equipment.equipment_kind import KYOMOU
        from game_data.equipment.equipment_series import allowed_series

        self.assertEqual([s.name for s in allowed_series(KYOMOU, 370)], ["s4_raid"])
        self.assertNotIn("s4_raid", [s.name for s in allowed_series(KYOMOU, 270)])

    def test_two_piece_ignores_defense_for_rush_and_flame_spin(self):
        without = Simulator(crimson_with_s4_raid(1))
        with_set = Simulator(crimson_with_s4_raid(2))
        rush = with_set.character.skill("burning_rush")
        cross = with_set.character.skill("burning_cross")
        for skill in (FinalStrike(), FlameSpin()):
            self.assertAlmostEqual(
                final_stat(with_set, skill).defense_ignore - final_stat(without, skill).defense_ignore, 0.30)
        self.assertAlmostEqual(
            final_stat(with_set, rush).defense_ignore - final_stat(without, rush).defense_ignore, 0.30)
        self.assertAlmostEqual(
            final_stat(with_set, cross).defense_ignore, final_stat(without, cross).defense_ignore)

    def test_four_piece_extends_ignition_while_active(self):
        sim = Simulator(crimson_with_s4_raid(4), expected_damage=True)
        run_actions(sim, [SkillAction("ignition")], until=2.0)
        buff = next(a for a in sim.state.active_modifiers if isinstance(a.modifier, Ignition.Buff))
        before = buff.expire_time
        seconds = 5.0 * (1 + sim.final_stat().fast)
        start_boiling(sim)
        after = next(a for a in sim.state.active_modifiers if isinstance(a.modifier, Ignition.Buff))
        self.assertIs(after.modifier, buff.modifier)
        self.assertAlmostEqual(after.expire_time - before, seconds)

    @staticmethod
    def _ignition_buff(sim):
        return next((a for a in sim.state.active_modifiers if isinstance(a.modifier, Ignition.Buff)), None)

    def _buff_length(self, pieces, boil_at=None):
        """イグニッションを0秒に押し、`boil_at` 秒に熱き戦意に入ったときの、バフの終わる時刻と延びる秒数。"""
        sim = Simulator(crimson_with_s4_raid(pieces), expected_damage=True)
        actions = [SkillAction("ignition")]
        if boil_at is not None:
            sim.gain_resource("crimson_gauge", 1e12)
            if boil_at == 0:
                start_boiling(sim)
            else:
                sim.schedule_periodic(boil_at, lambda s: start_boiling(s) or False)
        run_actions(sim, actions, until=2.0)
        return self._ignition_buff(sim).expire_time, 5.0 * (1 + sim.final_stat().fast)

    def test_four_piece_extends_an_ignition_used_while_boiling(self):
        plain, seconds = self._buff_length(4)
        for boil_at in (0, 0.2, 0.9, 1.5):       # 押す前から／押してからバフが付くまで／付いた後
            with self.subTest(boil_at=boil_at):
                self.assertAlmostEqual(self._buff_length(4, boil_at)[0], plain + seconds)
        without = self._buff_length(2)[0]
        self.assertAlmostEqual(self._buff_length(2, 0)[0], without)

    def test_four_piece_extends_an_ignition_whose_buff_comes_after_the_boiling(self):
        """熱き戦意の間に押せば、バフが付く前に熱き戦意が終わっても延びる。"""
        plain, seconds = self._buff_length(4)
        sim = Simulator(crimson_with_s4_raid(4), expected_damage=True)
        gauge = sim.state.resources.get("crimson_gauge")
        gauge.current = gauge.maximum * 0.01        # 0.5秒後の1回の減少で0になる
        start_boiling(sim)
        sim.schedule_periodic(0.7, lambda s: s.execute_action(SkillAction("ignition")) and False)
        run_actions(sim, [], until=3.0)
        self.assertFalse(crimson_boiling(sim.state))
        self.assertAlmostEqual(self._ignition_buff(sim).expire_time, plain + 0.7 + seconds)

    def test_four_piece_shortens_the_recast_when_the_boiling_ends(self):
        def remaining(pieces, boil):
            """熱き戦意の終わる前後の、イグニッションの残りリキャスト（表示）。"""
            sim = Simulator(crimson_with_s4_raid(pieces), expected_damage=True)
            ignition = sim.character.skill("ignition")
            run_actions(sim, [SkillAction("ignition")], until=20.0)
            self.assertIsNone(self._ignition_buff(sim))
            seen = [sim.state.recasts.displayed_remaining(ignition, sim.state.time)]
            if boil:
                start_boiling(sim)
                seen.append(sim.state.recasts.displayed_remaining(ignition, sim.state.time))
                notify_equipment(sim, "on_crimson_boiling_end")
            seen.append(sim.state.recasts.displayed_remaining(ignition, sim.state.time))
            return seen, 5.0 * (1 + sim.final_stat().fast)

        (before, entered, ended), seconds = remaining(4, True)
        self.assertAlmostEqual(entered, before)             # 入っただけでは縮まない
        self.assertAlmostEqual(entered - ended, seconds, places=6)
        (before, entered, ended), _ = remaining(2, True)
        self.assertAlmostEqual(ended, before)

    def test_the_end_of_the_boiling_is_notified_once(self):
        sim = Simulator(crimson_with_s4_raid(4), expected_damage=True)
        calls = []
        piece = next(m for m in sim.character.equipment_modifiers if hasattr(m, "on_crimson_boiling_end"))
        with mock.patch.object(type(piece), "on_crimson_boiling_end",
                               lambda self, simulator: calls.append(simulator.state.time)):
            gauge = sim.state.resources.get("crimson_gauge")
            gauge.current = gauge.maximum * 0.10    # 4% ずつ3回で0
            start_boiling(sim)
            sim.schedule_periodic(10.0, lambda s: False)
            run_actions(sim, [WaitAction(10.0), SkillAction("blazing_swing")], until=12.0)
        self.assertEqual(calls, [3.0])


class JapanesePreviewTest(unittest.TestCase):
    """日本版のアップデート予告で分かった変更。"""

    def test_rush_and_flame_spin_use_the_area_falloff(self):
        from engine.battle.target import area_falloff, Target, TargetState
        from game_data.seasons.s4 import SEASON_4
        from game_data.skills.twin_striker_crimson import BurningCross, BurningRush, FlameSpin
        for skill in (BurningRush(), FlameSpin()):
            self.assertEqual(SEASON_4.target_tag(skill), "area")
        self.assertEqual(SEASON_4.target_tag(BurningCross()), "single")
        state = TargetState(Target(max_hp=1e9, count=5))
        self.assertEqual(state.spread(100.0, FlameSpin(), tag="area"),
                         [100.0 * area_falloff(5)] * 5)

    def test_overlapping_flame_spins_both_deal_damage_in_s4(self):
        from engine.actions import Call
        from game_data.skills.twin_striker_crimson import FlameSpin, try_trigger_flame_spin

        def twice(simulator):
            try_trigger_flame_spin(simulator)
            try_trigger_flame_spin(simulator)

        sim = Simulator(crimson(), seed=0, expected_damage=True)
        sim.execute_action(Call(twice))
        sim.run()
        self.assertEqual(sim.result.skill_count["flame_spin"], 2 * len(FlameSpin.attacks))

    def test_at_most_three_flame_spins_exist_at_once_in_s4(self):
        """同時に存在できるのは3つまで。4つ目の発動は何も出さず、1つは発動から lifetime 秒で消える
        （S4炎舞3分320金の実測）。"""
        from engine.actions import Call
        from game_data.seasons.s4 import SEASON_4
        from game_data.skills.twin_striker_crimson import FlameSpin, try_trigger_flame_spin
        life = SEASON_4.flame_spin_lifetime

        def spins(fourth_delay):
            def three(simulator):
                for _ in range(3):
                    try_trigger_flame_spin(simulator)
                simulator.trigger_skill(FlameSpin(), delay=fourth_delay)
            sim = Simulator(crimson(), seed=0, expected_damage=True)
            sim.execute_action(Call(three))
            sim.run()
            return sim.result.skill_count["flame_spin"] / len(FlameSpin.attacks)

        self.assertEqual(SEASON_4.flame_spin_max_active, 3)
        self.assertEqual(spins(0.0), 3)
        self.assertEqual(spins(life - 0.01), 3)
        self.assertEqual(spins(life + 0.01), 4)

    def test_raging_flame_edge_counts_only_hp_loss(self):
        from game_data.abilities.twin_striker_crimson import RagingFlameEdge1
        from game_data.abilities.twin_striker_crimson import RagingFlameEdge1Stack
        from game_data.battle_helpers import count_active
        sim = Simulator(crimson(RagingFlameEdge1()), seed=0)
        gauge = sim.state.resources.get("crimson_gauge")
        sim.gain_resource("crimson_gauge", gauge.maximum)
        sim.spend_resource("crimson_gauge", gauge.maximum * 0.5)
        self.assertEqual(count_active(sim.state, RagingFlameEdge1Stack), 0)
        hp = sim.state.resources.get("hp")
        sim.spend_resource("hp", hp.maximum * 0.25)
        self.assertEqual(count_active(sim.state, RagingFlameEdge1Stack), 2)


class MeasuredTimingTest(unittest.TestCase):
    """S4炎舞3分320紫・S4アクス→スイングの実測に合わせたこと。"""

    def test_axe_recovery_is_shorter_but_the_hit_is_not(self):
        axe = crimson().skill("blaze_axe")
        self.assertIsInstance(axe, BlazeAxe)
        # 使用→ヒットは以前の実測のまま、後隙（ヒット→次の手）は以前の実測の基準0.496秒より短い
        self.assertAlmostEqual(BlazeAxe.attacks[0].at * BlazeAxe.cast_time, BlazeAxe._HIT_TIME)
        self.assertAlmostEqual(BlazeAxe.cast_time - BlazeAxe._HIT_TIME, AXE_RECOVERY)
        self.assertLess(AXE_RECOVERY, 0.496)

    def test_axe_frame_energy_arrives_at_the_hit(self):
        # 霊火+25 は発動の終わりではなくヒットの時点で入る（HPの回復と同じ。S4炎舞3分320紫の135.83秒のクロス）
        sim = Simulator(crimson(), expected_damage=True)
        energy = sim.state.resources.get("frame_energy")
        energy.current = 0
        axe = sim.character.skill("blaze_axe")
        timing = sim.timing.for_skill(sim, axe)
        hit_time = timing.use_delay + BlazeAxe.attacks[0].at * timing.activation_time
        cast_end = timing.use_delay + timing.activation_time
        self.assertLess(hit_time + 0.05, cast_end)
        run_actions(sim, [SkillAction("blaze_axe"), WaitAction(2.0)], until=hit_time - 0.01)
        self.assertAlmostEqual(energy.current, 0)
        sim.run(until=hit_time + 0.01)
        self.assertAlmostEqual(energy.current, BlazeAxe.FRAME_ENERGY)
        sim.run(until=cast_end + 0.1)
        self.assertAlmostEqual(energy.current, BlazeAxe.FRAME_ENERGY)

    def test_cross_recovery_is_shorter_but_the_first_hit_is_not(self):
        cross = crimson().skill("burning_cross")
        self.assertIsInstance(cross, BurningCross)
        # 使用→1ヒット目は以前の実測のまま、1ヒット目→次の手は以前の実測の基準0.230秒より短い
        self.assertAlmostEqual(BurningCross.attacks[0].at * BurningCross.cast_time, BurningCross._HIT_TIME)
        self.assertAlmostEqual(BurningCross.cast_time - BurningCross._HIT_TIME, CROSS_RECOVERY)
        self.assertLess(CROSS_RECOVERY, 0.230)
        self.assertEqual(BurningCross.attacks[1].at, 1.0)

    def test_cross_rush_adds_a_charge_to_the_s4_cross(self):
        sim = Simulator(crimson(CrossRush()), expected_damage=True)
        cross = sim.character.skill("burning_cross")
        self.assertEqual(sim.state.recasts.charges(cross, 0.0), 2)

    def test_rush_first_gap_is_longer_than_the_rest(self):
        from webapp.timeline import TimelineLog
        sim = Simulator(crimson(), expected_damage=True, debug_log=(log := TimelineLog()))
        rush = sim.character.skill("burning_rush")
        self.assertIsInstance(rush, BurningRush)
        timing = sim.timing.for_skill(sim, rush)
        run_actions(sim, [SkillAction("burning_rush"), WaitAction(3.0)], until=2.0)
        times = [t for t, skill, *_ in log.attacks if skill.name == "burning_rush"]
        self.assertGreater(len(times), 4)
        first, rest = times[1] - times[0], [b - a for a, b in zip(times[1:], times[2:])]
        self.assertAlmostEqual(first, timing.channel_interval + timing.channel_first_delay)
        self.assertGreater(timing.channel_first_delay, 0)
        for gap in rest:
            self.assertAlmostEqual(gap, timing.channel_interval)

    def test_rush_pays_from_the_second_hit_every_two_hits(self):
        # 1ヒット目は払わず、2・4・6…ヒット目で払う（1回の払いが2ヒットを買う。S3 は3ヒット目から）
        from webapp.timeline import TimelineLog
        sim = Simulator(crimson(), expected_damage=True, debug_log=(log := TimelineLog()))
        sim.state.resources.get("frame_energy").current = 150
        paid = []
        spend = sim.spend_resource

        def record(name, amount, source=None):
            if getattr(source, "name", None) == "burning_rush":
                paid.append(sim.state.time)
            return spend(name, amount, source)
        sim.spend_resource = record
        run_actions(sim, [SkillAction("burning_rush"), WaitAction(4.0)], until=3.5)
        times = [t for t, skill, *_ in log.attacks if skill.name == "burning_rush"]
        self.assertGreater(len(paid), 2)
        for k, t in enumerate(paid):
            self.assertAlmostEqual(t, times[1 + 2 * k])

    def test_frame_energy_doubles_from_the_end_of_the_ignition_cast(self):
        sim = Simulator(crimson(), expected_damage=True)
        ignition = sim.character.skill("ignition")
        cast_end = sim.timing.for_skill(sim, ignition).activation_time
        run_actions(sim, [SkillAction("ignition"), WaitAction(5.0)], until=cast_end + Ignition.BUFF_DELAY / 2)
        self.assertFalse(any(isinstance(a.modifier, Ignition.Buff) for a in sim.state.active_modifiers))
        self.assertAlmostEqual(final_stat(sim).frame_energy_up, Ignition.FRAME_ENERGY_UP)
        sim.run(until=cast_end + Ignition.BUFF_DELAY + 0.1)
        self.assertTrue(any(isinstance(a.modifier, Ignition.Buff) for a in sim.state.active_modifiers))
        self.assertAlmostEqual(final_stat(sim).frame_energy_up, Ignition.FRAME_ENERGY_UP)

    def test_ignition_duration_counts_from_the_end_of_the_cast(self):
        # バフは発動の終わりの BUFF_DELAY 秒後に付くが、消えるのは発動の終わり＋効果時間（延長が無ければ15秒）
        sim = Simulator(crimson(), expected_damage=True)
        ignition = sim.character.skill("ignition")
        cast_end = sim.timing.for_skill(sim, ignition).activation_time
        active = lambda: any(isinstance(a.modifier, Ignition.Buff) for a in sim.state.active_modifiers)
        run_actions(sim, [SkillAction("ignition"), WaitAction(30.0)], until=cast_end + ignition.duration - 0.05)
        self.assertTrue(active())
        sim.run(until=cast_end + ignition.duration + 0.05)
        self.assertFalse(active())

    def test_imagine_buff_arrives_after_the_press(self):
        # イマジンのアクティブのバフは押してから0.54秒後に付く（Season.imagine_buff_delay）
        from game_data.seasons.s4 import SEASON_4
        builder = CharacterBuilder(
            job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
        ).stat(BASE_STAT)
        builder.apply_factor_build(FactorBuild(pattern=NO_PSYCHOSCOPE, selections=()))
        for name in (*MASTERY, "muku_boss"):
            builder.skill(name)
        sim = Simulator(builder.build(), expected_damage=True)
        boss = sim.character.skill("muku_boss")
        delay = SEASON_4.imagine_buff_delay
        self.assertGreater(delay, 0)
        run_actions(sim, [SkillAction("muku_boss"), WaitAction(30.0)], until=delay - 0.05)
        self.assertIsNone(boss.active_buff(sim.state))
        sim.run(until=delay + 0.05)
        active = boss.active_buff(sim.state)
        self.assertIsNotNone(active)
        self.assertAlmostEqual(active.expire_time, delay + boss.duration)


class MeasuredMechanicsTest(unittest.TestCase):
    """S4炎舞3分320紫の実測に合わせた仕組み（炎舞連撃・紅蓮）。"""

    def test_flame_chain_keeps_only_the_last_rush(self):
        from game_data.abilities.twin_striker_crimson import FlameChain
        from game_data.battle_helpers import counter
        sim = Simulator(crimson(), expected_damage=True)
        rush = sim.character.skill("burning_rush")
        counter(sim.state, "_crimson_flame_chain").value = 0.5
        FlameChain().on_cast(rush, sim)
        self.assertEqual(counter(sim.state, "_crimson_flame_chain").value, 0.0)
        self.assertTrue(any(isinstance(node.ability, FlameChain) for node in TWIN_STRIKER_CRIMSON_ABILITY_TREE.nodes()))

    def test_eruption_carries_the_fixed_value_unscaled(self):
        # 倍率は発動元×(30%+会心確率)、固定値はそのまま（「30%+会心確率」を掛けない）
        from types import SimpleNamespace
        from unittest import mock
        from game_data.abilities.twin_striker_crimson import EruptionFlameDance
        from game_data.abilities import twin_striker_crimson as abilities
        sim = Simulator(crimson(), expected_damage=True)
        context = SimpleNamespace(skill=SimpleNamespace(name="burning_rush"),
                                  final_stat=SimpleNamespace(crit=0.2),
                                  attack=SimpleNamespace(ratio=2.1, fixed=600))
        with mock.patch.object(abilities, "trigger_eruptions") as trigger:
            EruptionFlameDance().on_hit(context, None, sim)
        _, _, ratio, carried, *_ = trigger.call_args.args
        self.assertAlmostEqual(ratio, 2.1 * 0.5)
        self.assertAlmostEqual(carried, 600)
        self.assertTrue(any(isinstance(node.ability, EruptionFlameDance) for node in TWIN_STRIKER_CRIMSON_ABILITY_TREE.nodes()))

    def test_max_souls_do_not_raise_the_gauge_conversion(self):
        sim = Simulator(crimson(), expected_damage=True)
        souls = sim.state.resources.get("frame_soul")
        souls.current = souls.maximum
        self.assertAlmostEqual(final_stat(sim).crimson_gauge_conversion(), CrimsonGaugeConversion.RATE)


class RotationCandidateTest(unittest.TestCase):
    """テンプレートのローテーションの候補（`scenarios/twin_striker_crimson.py`）。"""

    def test_boiling_condition_follows_the_state(self):
        from scenarios.rotation_conditions import compile_condition
        from scenarios.twin_striker_crimson import BOILING, CONDITIONS
        sim = Simulator(crimson(), expected_damage=True)
        boiling = compile_condition(BOILING, (), CONDITIONS)
        fill_gauge(sim)
        self.assertFalse(boiling(sim))
        run_actions(sim, [SkillAction("lava_impact")], until=1.0)
        self.assertTrue(boiling(sim))

    def test_vortex_on_full_gauge_boils_with_resolve(self):
        from scenarios.rotation_script import RotationScript
        from scenarios.twin_striker_crimson import GAUGE_FULL, rotation
        script = RotationScript((("if", GAUGE_FULL, ("press", "vortex_impact")),), loop_from=0)
        for gauge_full, expected in ((True, True), (False, False)):
            sim = Simulator(crimson(CrimsonResolve()), expected_damage=True)
            if gauge_full:
                fill_gauge(sim)
            sim.execute_action(rotation((), script))
            sim.run(until=1.0)
            self.assertEqual(crimson_boiling(sim.state), expected)

    def test_templates_have_the_boiling_candidates(self):
        from optimizer import presets
        from scenarios import twin_striker_crimson as crimson_scenario
        tpl = presets.TWIN_STRIKER_CRIMSON
        other = next(p for p in tpl.job.season.factor_patterns if p is not tpl.factor_pattern)
        rush_gauge_wait = (
            ("press", "burning_rush"), ("wait_until", ("resource_pct", "crimson_gauge", "<=", 0.3)),
        )
        for t in (tpl, presets.TWIN_STRIKER_CRIMSON_180,
                  presets.template(presets.pattern_template_name(tpl.name, other.id))):
            self.assertIn((("if", crimson_scenario.GAUGE_FULL, ("press", "vortex_impact")),), t.rotation_moves)
            self.assertIn(crimson_scenario.BOILING, t.rotation_conditions)
            # ラッシュはゲージを払わないので、ラッシュでゲージを減らすまで待つ手は無い
            self.assertNotIn(rush_gauge_wait, t.rotation_moves)


class LavaWhileDerivedTest(unittest.TestCase):
    """クリムゾンインパクトへ派生している間はラーヴァを使えない（ボタンが変わる。ゲーム内で確認）。"""

    def test_lava_is_blocked_until_crimson_is_used(self):
        from engine.actions import Call
        from game_data.abilities.twin_striker_crimson import (
            FallingFlameDanceFirst, crimson_impact_ready, use_crimson_impact,
        )
        from game_data.skills.twin_striker_crimson import LavaImpact
        sim = Simulator(crimson(FallingFlameDanceFirst()), expected_damage=True)
        lava = sim.character.skill("lava_impact")
        run_actions(sim, [SkillAction("lava_impact")], until=0.5)
        sim.state.recasts.reset(lava)
        run_actions(sim, [SkillAction("lava_impact")], until=1.5)
        self.assertTrue(crimson_impact_ready(sim.state))
        sim.state.recasts.reset(lava)
        self.assertFalse(lava.can_use(sim))
        run_actions(sim, [SkillAction("lava_impact")], until=2.5)
        self.assertTrue(crimson_impact_ready(sim.state))   # 押しても出ない
        run_actions(sim, [Call(use_crimson_impact)], until=4.0)
        self.assertFalse(crimson_impact_ready(sim.state))
        self.assertTrue(lava.can_use(sim))
        # 派生のアビリティが無ければ、いつでも使える
        plain = Simulator(crimson(), expected_damage=True)
        self.assertTrue(plain.character.skill("lava_impact").can_use(plain))
        self.assertIsInstance(lava, LavaImpact)


class GaugeIgnoresCritConversionTest(unittest.TestCase):
    """イゴレウスの「会心率60%を超えた分を会心ダメージへ」で増えた分は炎舞ゲージに入らない。"""

    class _Skill:
        always_crit = False
        can_crit = True
        flat_damage = None

    class _Stat:
        def __init__(self, crit, dmg_crit, delta):
            self.crit, self.dmg_crit, self.crit_excess_dmg_crit = crit, dmg_crit, delta

    def _keep(self, stat, critical, expected):
        context = dataclasses.make_dataclass("C", ["final_stat", "skill"])(stat, self._Skill())
        result = dataclasses.make_dataclass("R", ["critical"])(critical)
        simulator = dataclasses.make_dataclass("S", ["expected_damage"])(expected)
        return CrimsonGaugeConversion._without_crit_conversion(context, result, simulator)

    def test_without_conversion_the_gauge_is_unchanged(self):
        self.assertEqual(self._keep(self._Stat(0.9, 1.2, 0.0), True, False), 1.0)

    def test_a_critical_hit_drops_the_converted_part(self):
        # 会心ダメージ+120%（うち変換が+12%）の会心: 2.2 のうち 2.08 だけ数える
        self.assertAlmostEqual(self._keep(self._Stat(0.9, 1.2, 0.12), True, False), 2.08 / 2.2)
        self.assertEqual(self._keep(self._Stat(0.9, 1.2, 0.12), False, False), 1.0)

    def test_expected_mode_weights_by_the_crit_rate(self):
        # 会心率90%: 0.1 + 0.9×2.2 = 2.08 のうち 0.9×0.12 を除く
        self.assertAlmostEqual(self._keep(self._Stat(0.9, 1.2, 0.12), True, True), (2.08 - 0.108) / 2.08)

    def test_the_conversion_amount_is_recorded(self):
        # StatCalculator が dmg_crit へ足した量をそのまま持つ（イグニッション＋イゴレウスの効果中の実測のビルド）
        import json, os
        from engine.battle.active_modifier import ActiveModifier
        from optimizer.spec import build_character
        from webapp.builds import spec_from_json
        path = os.path.join(os.path.dirname(__file__), "..", "src", "ResoSim", "scenarios", "measured_builds",
                            "s4_crimson_3min_320_gold_genmu.json")
        with open(path, encoding="utf-8") as handle:
            character = build_character(spec_from_json(json.load(handle)))
        skills = {skill.name: skill for skill in character.skills}
        state = BattleState.from_character(character)
        stats = []
        for buffs in ((), ("ignition", "igoleus")):
            state.active_modifiers = [ActiveModifier(type(skills[name]).Buff(), 1e9) for name in buffs]
            stats.append(StatCalculator().build(DamageContext(
                character=character, skill=NO_SKILL, battle_state=state, attack=None)))
        plain, converted = stats
        self.assertEqual(plain.crit_excess_dmg_crit, 0)
        self.assertGreater(converted.crit_excess_dmg_crit, 0)
        threshold, rate, cap = converted.crit_excess_to_dmg_crit[0]
        self.assertAlmostEqual(converted.crit_excess_dmg_crit, min((converted.crit - threshold) * rate, cap))
