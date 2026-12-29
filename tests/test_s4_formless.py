"""双炎型（Twin Striker Formless・S4）の振る舞い（数値ではなく形を見る。数値の大半は仮）。

- 双炎ランクは**直前と違う**特殊攻撃/マスタリースキルで上がり、Sで止まり、最後の更新から10秒で消える。
  ラースアクス・クリムゾンブロウの続きの段は同じスキルとして数える
- ランク1段ごとにツインラッシュ・ラースアクス・アクススパイラルのリキャスト速度+2%（他のスキルには効かない）
- アビリティ「クリムゾンブロウ」で、ランクを6回獲得するかバーニングギアでスパイラルブロウがクリムゾンブロウへ
  派生し、派生している間はスパイラルブロウを押せない。クリムゾンブロウの後に熾炎（火属性ボーナス+10%）
- イラプションはアビリティが決めた発動元からだけ出る（［破攻］で通常攻撃・特殊攻撃、［極意］でマスタリースキル）。
  幸運の一撃は「イラプション・破」で出るようになり、そのイラプションだけの幸運の一撃倍率が乗る。
  ［幸運］で確率が上がり、会心確率が半分になる
- 炎斧の契約・炎輪回帰・霊火回帰・双炎・幸運/筋力
- S4 で変わったもの: 無上の戦域（器用さ1%につき火属性ボーナス+0.26%）・幸運の連刃（イラプションにも防御無視35%）
- 幻影因子（第六感X2・X3、特異点X1・X2）と双炎型のセット効果（S3 のレイド装備・S4 のレイド装備）。
  炎舞のセット効果は双炎型では働かない
"""


import math
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.actions import Call, SkillAction, WaitAction
from engine.rotation.rotation import Rotation
from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from game_data.abilities.twin_striker_formless import (
    CrimsonBlowDerive,
    EruptionBreakLuck,
    EruptionLuck,
    FormlessStrengthSoul,
    FlameAxePact,
    FlameWheelReturn,
    SpiritFireReturn,
)
from game_data.ability_patterns.twin_striker_formless import TWIN_STRIKER_FORMLESS_ABILITY_TREE
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.job_passives.twin_striker_formless import (
    FormlessRank,
    FormlessRankBuff,
    eruption_chances,
    formless_rank,
)
from game_data.abilities.twin_striker_crimson import ERUPTION_STAGE_CHANCES
from game_data.battle_helpers import count_active, equipped_skill
from game_data.jobs.twin_striker_formless import TWIN_STRIKER_FORMLESS
from game_data.skills.twin_striker_formless import crimson_blow_ready, use_crimson_blow
from model.damage_context import DamageContext
from scenarios.base_stat import BASE_STAT
from scenarios.twin_striker_formless import SCENARIO, press_wrath_axe_follow_up


MASTERY = ("twin_rush", "wrath_axe", "axe_spiral", "burning_gear")


def tree_selection(*names, unlock=True):
    """名前のノードへ届く最小の選択（前から順に選べる並び）。後半のノードがあれば、解放に足りるまで
    前半の数値ノード（耐久力を優先。ほかのステータスに触れない）を足す。"""
    from game_data.ability_patterns.ability_node import FIRST_HALF
    from optimizer.ability_tree import AbilityTree
    tree = AbilityTree(TWIN_STRIKER_FORMLESS_ABILITY_TREE)
    selected = set()
    for name in names:
        selected.update(tree._path(name, selected))
    if unlock and any(tree.section(n) != FIRST_HALF for n in selected):
        while tree._first_count(selected) < tree.unlock:
            candidates = sorted(
                (tree.is_named(n), getattr(tree.nodes[n].ability, "field", "") != "endurance", n)
                for n in tree.addable(selected) if tree.section(n) == FIRST_HALF
            )
            selected.add(candidates[0][2])
    roots = {r.id for r in TWIN_STRIKER_FORMLESS_ABILITY_TREE.roots}
    order, done = [], set()
    for half in (True, False):
        pending = sorted(n for n in selected if (tree.section(n) == FIRST_HALF) == half)
        while pending:
            node = next(
                n for n in pending
                if n in roots or any(p in done for p in tree.parents[n])
            )
            order.append(node)
            done.add(node)
            pending.remove(node)
    return order


def character(*abilities):
    builder = CharacterBuilder(
        job=TWIN_STRIKER_FORMLESS,
        pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
    ).stat(BASE_STAT)
    for name in MASTERY:
        builder.skill(name)
    if abilities:
        builder.ability(*tree_selection(*abilities))
    return builder.build()


def simulator(*abilities, **kwargs):
    return Simulator(character(*abilities), seed=0, **kwargs)


FORMLESS = TWIN_STRIKER_FORMLESS.id
CRIMSON = "twin_striker_crimson"


def gear_character(series, level, *abilities, pieces=("head", "body", "arms", "legs")):
    """レイド装備（種別 `kyomou`）を `pieces` に着けた双炎型（ほかの部位は空）。"""
    from game_data.equipment.equipment import make_equipment
    from game_data.equipment.equipment_set import equipment_set
    builder = CharacterBuilder(
        job=TWIN_STRIKER_FORMLESS,
        pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
    ).stat(BASE_STAT)
    builder.equipment(equipment_set(*(
        make_equipment(slot, level, ("crit",), kind="kyomou", series=series) for slot in pieces
    )))
    for name in MASTERY:
        builder.skill(name)
    if abilities:
        builder.ability(*tree_selection(*abilities))
    return builder.build()


def genmu_character(*abilities):
    """幻夢（S3 のレイド装備）4部位の双炎型。"""
    return gear_character("genmu", 270, *abilities)


def run(actions, abilities=(), until=None, **kwargs):
    sim = simulator(*abilities, **kwargs)
    sim.execute_action(Rotation(list(actions)))
    sim.run(until=until)
    return sim


class RankTracker:
    """ランクが上がった時点のランクを記録する（FormlessRank._gain の後で読む）。"""

    def __init__(self, sim):
        self.ranks = []
        original = FormlessRank._gain

        def gain(rank_self, simulator, *args, **kwargs):
            original(rank_self, simulator, *args, **kwargs)
            if simulator is sim:
                self.ranks.append(formless_rank(simulator.state))

        self._original = original
        FormlessRank._gain = gain

    def close(self):
        FormlessRank._gain = self._original


class RankTest(unittest.TestCase):
    def ranks_after(self, actions):
        sim = simulator()
        tracker = RankTracker(sim)
        try:
            sim.execute_action(Rotation(list(actions)))
            sim.run()
        finally:
            tracker.close()
        return sim, tracker.ranks

    def test_different_skills_raise_the_rank_and_it_caps_at_s(self):
        _, ranks = self.ranks_after([
            SkillAction("spiral_blow"), SkillAction("twin_rush"),
            SkillAction("spiral_blow", delay=2.0), SkillAction("twin_rush"),
            SkillAction("spiral_blow", delay=2.0), SkillAction("axe_spiral"),
            SkillAction("burning_gear"), SkillAction("wrath_axe"),
        ])
        # ツインラッシュは2チャージなので3回目は別のスキルにする。ランクが無い状態の最初のスキルでは獲得しない
        self.assertEqual(ranks, [1, 2, 3, 4, 5, 6, 6])

    def test_the_first_skill_without_rank_does_not_raise_the_rank(self):
        _, ranks = self.ranks_after([SkillAction("spiral_blow")])
        self.assertEqual(ranks, [])
        # ランクが消えた後の最初のスキルも同じ
        _, ranks = self.ranks_after([
            SkillAction("spiral_blow"), SkillAction("twin_rush"),
            WaitAction(FormlessRank.DURATION + 1), SkillAction("axe_spiral"), SkillAction("wrath_axe"),
        ])
        self.assertEqual(ranks, [1, 1])

    def test_the_same_skill_does_not_raise_the_rank(self):
        _, ranks = self.ranks_after([
            SkillAction("spiral_blow"), SkillAction("twin_rush"), SkillAction("twin_rush"),
        ])
        self.assertEqual(ranks, [1])

    def test_wrath_axe_follow_ups_count_as_the_same_skill(self):
        follow = Call(press_wrath_axe_follow_up)
        _, ranks = self.ranks_after([SkillAction("spiral_blow"), SkillAction("wrath_axe"), follow, follow, follow])
        self.assertEqual(ranks, [1])

    def test_axe_spiral_cancelled_before_its_first_hit_still_gains_a_rank(self):
        # アクススパイラルは1ヒット目より前でもほかのスキルで中止でき、ヒットが無くても獲得する
        sim = run([SkillAction("spiral_blow"), SkillAction("axe_spiral"),
                   SkillAction("twin_rush", delay=0.05, interrupt=True)], until=2)
        self.assertEqual(sim.result.skill_count.get("axe_spiral", 0), 0)
        self.assertGreater(sim.result.skill_count.get("twin_rush", 0), 0)
        # スパイラル（覚えるだけ）→ アクススパイラル（1）→ ツインラッシュ（2）
        self.assertEqual(formless_rank(sim.state), 2)
        # 1ヒット目のスタミナは払わない
        self.assertEqual(sim.state.resources.get("stamina").current,
                         sim.state.resources.get("stamina").maximum)

    def test_the_rank_expires(self):
        sim = run([SkillAction("spiral_blow"), SkillAction("twin_rush"),
                   WaitAction(FormlessRank.DURATION + 1)])
        self.assertEqual(formless_rank(sim.state), 0)

    def test_rank_speeds_up_only_the_three_skills(self):
        sim = simulator()
        sim.buff_manager.refresh(FormlessRankBuff(6), FormlessRank.DURATION)
        for name in ("twin_rush", "wrath_axe", "axe_spiral"):
            self.assertAlmostEqual(
                sim.final_stat(equipped_skill(sim.character, name)).recast_speed,
                simulator().final_stat(equipped_skill(sim.character, name)).recast_speed + 0.12,
            )
        gear = equipped_skill(sim.character, "burning_gear")
        self.assertAlmostEqual(
            sim.final_stat(gear).recast_speed, simulator().final_stat(gear).recast_speed
        )


class CrimsonBlowTest(unittest.TestCase):
    def test_burning_gear_derives_crimson_blow(self):
        sim = run([SkillAction("burning_gear")], ("crimson_blow",))
        self.assertTrue(crimson_blow_ready(sim.state))
        self.assertFalse(crimson_blow_ready(run([SkillAction("burning_gear")]).state))

    def test_six_rank_gains_derive_crimson_blow(self):
        sim = run([
            SkillAction("spiral_blow"), SkillAction("twin_rush"),
            SkillAction("spiral_blow", delay=2.0), SkillAction("twin_rush"),
            SkillAction("spiral_blow", delay=2.0), SkillAction("axe_spiral"),
        ], ("crimson_blow",))
        self.assertFalse(crimson_blow_ready(sim.state))
        sim = run([
            SkillAction("spiral_blow"), SkillAction("twin_rush"),
            SkillAction("spiral_blow", delay=2.0), SkillAction("twin_rush"),
            SkillAction("spiral_blow", delay=2.0), SkillAction("axe_spiral"),
            SkillAction("wrath_axe"),
        ], ("crimson_blow",))
        self.assertTrue(crimson_blow_ready(sim.state))

    def test_crimson_blow_counts_as_spiral_blow_for_the_rank(self):
        # クリムゾンブロウ（派生）はスパイラルブロウと同じスキル: スパイラルブロウ → クリムゾンブロウでは獲得しない
        from game_data.abilities.twin_striker_formless import RANK_GAINS_KEY
        from game_data.battle_helpers import counter
        follow = Call(use_crimson_blow)
        sim = run([SkillAction("burning_gear"), SkillAction("spiral_blow", delay=0.6), SkillAction("twin_rush"),
                   follow, follow], ("crimson_blow",), until=4)
        # ギア（派生）→ スパイラルのボタン＝クリムゾン1段目（1）→ ツインラッシュ（2）→ クリムゾン2段目（3）→ もう押せない
        self.assertEqual(counter(sim.state, RANK_GAINS_KEY).value, 3)

    def test_axe_tap_gains_rank_without_stamina(self):
        # アクススパイラルを1ヒット目より前に止めると、スタミナを払わずに双炎ランクを得る（ゲーム内で確認）
        from game_data.abilities.twin_striker_formless import RANK_GAINS_KEY
        from game_data.battle_helpers import counter
        from scenarios.twin_striker_formless import axe_tap
        sim = run([Call(axe_tap)], ("crimson_blow",), until=1)
        self.assertEqual(sim.result.skill_damage.get("axe_spiral", 0), 0)
        self.assertGreater(sim.result.skill_damage.get("twin_rush", 0) + sim.result.skill_damage.get("spiral_blow", 0), 0)
        stamina = sim.state.resources.get("stamina")
        self.assertEqual(stamina.current, stamina.maximum)
        # ランクの無い状態の最初のスキル（アクススパイラル）は覚えるだけで、止めたスキルで獲得する
        self.assertEqual(counter(sim.state, RANK_GAINS_KEY).value, 1)

    def test_spiral_blow_button_fires_crimson_blow_while_derived(self):
        # 派生している間はスパイラルブロウのボタンでクリムゾンブロウ1段目が出る（リキャスト中でも。押し直しはしない）
        sim = run([SkillAction("spiral_blow"), SkillAction("burning_gear"), SkillAction("spiral_blow")],
                  ("crimson_blow",), until=3)
        damage = sim.result.skill_damage
        self.assertGreater(damage.get("crimson_blow", 0), 0)
        self.assertEqual(sim.result.skill_damage.get("crimson_blow_2", 0), 0)
        self.assertFalse(crimson_blow_ready(sim.state))

    def test_burning_gear_derives_at_the_end_of_its_activation(self):
        sim = simulator("crimson_blow")
        gear = equipped_skill(sim.character, "burning_gear")
        sim.execute_action(Rotation([SkillAction("burning_gear")]))
        timing = sim.timing.for_skill(sim, gear)
        sim.run(until=timing.activation_time / 2)
        self.assertFalse(crimson_blow_ready(sim.state))
        sim.run(until=timing.activation_time + 0.01)
        self.assertTrue(crimson_blow_ready(sim.state))

    def test_spiral_blow_is_replaced_until_crimson_blow_is_used(self):
        sim = run([SkillAction("burning_gear"), SkillAction("spiral_blow"),
                   Call(use_crimson_blow), SkillAction("spiral_blow", delay=2.5)], ("crimson_blow",))
        # クリムゾンブロウ1段目は1ヒット、スパイラルブロウは2ヒット
        self.assertEqual(sim.result.skill_count.get("crimson_blow", 0), 1)
        self.assertEqual(sim.result.skill_count.get("spiral_blow", 0), 2)
        self.assertFalse(crimson_blow_ready(sim.state))

    def test_spiral_blow_two_hits_two_souls(self):
        sim = run([SkillAction("spiral_blow")])
        self.assertEqual(sim.result.skill_count.get("spiral_blow", 0), 2)
        self.assertEqual(sim.state.resources.get("frame_soul").current, 2)

    def test_crimson_blow_second_stage(self):
        follow = Call(use_crimson_blow)
        sim = run([SkillAction("burning_gear"), follow, follow], ("crimson_blow",))
        self.assertEqual(sim.result.skill_count.get("crimson_blow", 0), 1)
        self.assertEqual(sim.result.skill_count.get("crimson_blow_2", 0), 1)
        # 炎魂は1段ごとに1つ（バーニングギアは炎魂を得ない）
        self.assertEqual(sim.state.resources.get("frame_soul").current, 2)
        # 4秒を過ぎると2段目は押せない
        sim = run([SkillAction("burning_gear"), follow, WaitAction(4.5), follow], ("crimson_blow",))
        self.assertEqual(sim.result.skill_count.get("crimson_blow_2", 0), 0)

    def test_derive_while_second_stage_is_pressable_is_lost(self):
        # 1段目の後に派生しても、押すと2段目が出て、その派生は消える
        from game_data.skills.twin_striker_formless import arm_crimson_blow
        follow = Call(use_crimson_blow)
        derive = Call(lambda sim: arm_crimson_blow(sim.state))
        sim = run([SkillAction("burning_gear"), follow, derive, follow, follow], ("crimson_blow",), until=3.5)
        self.assertEqual(sim.result.skill_count.get("crimson_blow", 0), 1)
        self.assertEqual(sim.result.skill_count.get("crimson_blow_2", 0), 1)
        self.assertFalse(crimson_blow_ready(sim.state))

    def test_derive_while_second_stage_is_pressable_expires_with_the_window(self):
        # 1段目の後（2段目を押せる4秒の間）に派生し、2段目を押さずに4秒が過ぎると派生も消える
        from game_data.skills.twin_striker_formless import arm_crimson_blow
        follow = Call(use_crimson_blow)
        derive = Call(lambda sim: arm_crimson_blow(sim.state))
        sim = run([SkillAction("burning_gear"), follow, derive], ("crimson_blow",), until=3.0)
        self.assertTrue(crimson_blow_ready(sim.state))
        sim = run([SkillAction("burning_gear"), follow, derive, WaitAction(4.5),
                   SkillAction("spiral_blow")], ("crimson_blow",))
        self.assertFalse(crimson_blow_ready(sim.state))
        self.assertEqual(sim.result.skill_count.get("spiral_blow", 0), 2)
        # 窓の外で派生したものは残る
        sim = run([SkillAction("burning_gear"), follow, WaitAction(4.5), derive, WaitAction(4.5)],
                  ("crimson_blow",))
        self.assertTrue(crimson_blow_ready(sim.state))

    def test_blazing_swing_stages_follow_the_measured_timeline(self):
        from game_data.skills.twin_striker_common import SWING_MEASURED_AT as MEASURED_AT_SKILLS
        sim = simulator()
        speed = 1 + sim.final_stat().general_attack_speed
        times = []
        original = sim.attack_resolver.resolve
        def resolve(simulator_, skill, attack):
            times.append(simulator_.state.time)
            return original(simulator_, skill, attack)
        sim.attack_resolver.resolve = resolve
        sim.execute_action(Rotation([SkillAction("blazing_swing")] * 4))
        sim.run()
        # 実測（攻撃速度40.78%）の秒を、このビルドの攻撃速度に直したもの
        expected = [t * MEASURED_AT_SKILLS / speed for t in (0.26, 0.50, 0.75, 1.07, 1.31, 1.48, 2.09)]
        self.assertEqual(len(times), 7)
        for got, want in zip(times, expected):
            self.assertAlmostEqual(got, want, places=6)
        self.assertEqual(sim.state.resources.get("frame_soul").current, 5)

    def test_energy_reflux_deals_one_damage(self):
        builder = CharacterBuilder(
            job=TWIN_STRIKER_FORMLESS, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
        ).stat(BASE_STAT).skill("energy_reflux")
        sim = Simulator(builder.build(), seed=0)
        sim.execute_action(Rotation([SkillAction("energy_reflux")]))
        sim.run()
        self.assertEqual(sim.result.skill_damage.get("energy_reflux"), 1)

    def test_crimson_blow_second_stage_does_not_raise_rank(self):
        follow = Call(use_crimson_blow)
        sim = simulator("crimson_blow")
        tracker = RankTracker(sim)
        try:
            sim.execute_action(Rotation([SkillAction("burning_gear"), follow, follow]))
            sim.run(until=2)
        finally:
            tracker.close()
        # バーニングギア（ランクが無い状態の最初のスキルなので獲得しない）・1段目の1回だけ
        self.assertEqual(tracker.ranks, [1])

    def test_crimson_blow_grants_blaze(self):
        sim = run([SkillAction("burning_gear"), Call(use_crimson_blow)], ("crimson_blow",), until=1.0)
        self.assertEqual(count_active(sim.state, CrimsonBlowDerive.Blaze), 1)
        plain = simulator("crimson_blow").final_stat()
        self.assertAlmostEqual(
            sim.final_stat().fire_element_bonus,
            plain.fire_element_bonus + CrimsonBlowDerive.Blaze.FIRE_BONUS,
        )


    def test_crimson_blow_second_stage_refreshes_blaze(self):
        def blaze_started(actions):
            sim = run(actions, ("crimson_blow",), until=3.0)
            (entry,) = [a for a in sim.state.active_modifiers
                        if isinstance(a.modifier, CrimsonBlowDerive.Blaze)]
            return entry.expire_time - CrimsonBlowDerive.BLAZE_DURATION

        first = blaze_started([SkillAction("burning_gear"), Call(use_crimson_blow)])
        second = blaze_started([SkillAction("burning_gear"), Call(use_crimson_blow), Call(use_crimson_blow)])
        self.assertGreater(second, first + 0.3)

class EruptionTest(unittest.TestCase):
    def eruptions(self, actions, abilities=()):
        sim = run(actions, abilities, expected_damage=True)
        return sim.result.skill_damage.get("eruption", 0)

    def test_mastery_skills_erupt_only_with_mastery(self):
        self.assertEqual(self.eruptions([SkillAction("twin_rush")]), 0)
        self.assertGreater(self.eruptions([SkillAction("twin_rush")], ("eruption_mastery",)), 0)

    def test_special_attacks_erupt_only_with_break(self):
        self.assertEqual(self.eruptions([SkillAction("spiral_blow")]), 0)
        self.assertGreater(self.eruptions([SkillAction("spiral_blow")], ("eruption_break",)), 0)

    def test_wrath_axe_hits_roll_alike(self):
        """ラースアクスもツインラッシュも、どのヒットも同じ確率で抽選する（特異点X1 の実測で2ヒット目も半分でなかった）。"""
        def weights(skill):
            sim = simulator("eruption_mastery", expected_damage=True)
            seen = []
            original = sim.trigger_skill

            def trigger(triggered, *args, **kwargs):
                if triggered.name == "eruption":
                    seen.append(triggered.damage_weight)
                return original(triggered, *args, **kwargs)

            sim.trigger_skill = trigger
            sim.execute_action(Rotation([SkillAction(skill)]))
            sim.run()
            return seen

        first, second = weights("wrath_axe")
        self.assertGreater(first, 0)
        self.assertAlmostEqual(second, first)
        first, second = weights("twin_rush")
        self.assertAlmostEqual(second, first)

    def test_eruption_is_lucky_only_with_break(self):
        def lucky_disabled(abilities):
            sim = simulator(*abilities)
            from game_data.skills.twin_striker_crimson import Eruption
            return sim.final_stat(Eruption(ratio=1.0)).lucky_disabled

        self.assertTrue(lucky_disabled(()))
        self.assertTrue(lucky_disabled(("eruption_break",)))
        self.assertFalse(lucky_disabled(("eruption_break_luck",)))

    def test_break_luck_multiplier_applies_to_every_skill(self):
        """イラプション・破の幸運の一撃倍率はステータス画面の値に入る（イラプション以外にも乗る。ゲーム内で確認）。"""
        from game_data.skills.twin_striker_crimson import Eruption
        with_break, without = simulator("eruption_break_luck"), simulator()
        for skill in (Eruption(ratio=1.0), equipped_skill(with_break.character, "spiral_blow"), None):
            stat = with_break.final_stat(skill) if skill is not None else with_break.final_stat()
            base = without.final_stat(skill) if skill is not None else without.final_stat()
            self.assertAlmostEqual(
                stat.dmg_luck - base.dmg_luck,
                EruptionBreakLuck.LUCK_DMG + EruptionBreakLuck.LUCK_DMG_PER_LUCK * stat.luck,
            )
            self.assertEqual(stat.skill_dmg_luck, 0)

    def test_luck_raises_the_chances_and_halves_crit(self):
        sim = simulator("eruption_luck")
        luck = sim.final_stat().luck
        chances = eruption_chances(sim)
        for base, chance, rate in zip(ERUPTION_STAGE_CHANCES, chances, EruptionLuck.STAGE_BONUS_PER_LUCK):
            self.assertAlmostEqual(chance, base + luck * rate)
        self.assertEqual(eruption_chances(simulator()), ERUPTION_STAGE_CHANCES)

        from game_data.skills.twin_striker_crimson import Eruption
        self.assertAlmostEqual(
            sim.final_stat(Eruption(ratio=1.0)).crit,
            simulator().final_stat(Eruption(ratio=1.0)).crit * EruptionLuck.CRIT_RATE,
        )


class AbilityTest(unittest.TestCase):
    def test_flame_axe_pact_boosts_the_next_mastery_skill_once(self):
        def axe_damage(abilities, actions):
            sim = run(actions, abilities, expected_damage=True)
            return sim.result.skill_damage.get("axe_spiral", 0)

        actions = [SkillAction("twin_rush"), SkillAction("axe_spiral"), WaitAction(3)]
        self.assertNotAlmostEqual(
            axe_damage(("flame_axe_pact",), actions), axe_damage((), actions), places=0,
        )

        sim = run([SkillAction("twin_rush"), SkillAction("axe_spiral")], ("flame_axe_pact",))
        skill = equipped_skill(sim.character, "axe_spiral")
        boosted = sim.final_stat(skill)
        plain = simulator().final_stat(skill)
        self.assertAlmostEqual(boosted.final_dmg_bonus, plain.final_dmg_bonus + FlameAxePact.FINAL_DMG_BONUS)
        self.assertAlmostEqual(boosted.crit, plain.crit * FlameAxePact.CRIT_RATE)

    def test_flame_wheel_return_cuts_the_longest_recast(self):
        # ラースアクスのリキャストは続きの段の受付時間が過ぎてから始まるので、その後で獲得する
        actions = [SkillAction("wrath_axe"), SkillAction("twin_rush", delay=6.0)]
        with_ability = run(actions, ("flame_wheel_return",))
        without = run(actions)
        axe = equipped_skill(without.character, "wrath_axe")
        now = without.state.time
        self.assertAlmostEqual(
            without.state.recasts.displayed_remaining(axe, now)
            - with_ability.state.recasts.displayed_remaining(axe, now),
            FlameWheelReturn.REDUCTION,   # ラースアクスはランクの無い状態の最初のスキルなので、ツインラッシュの1回だけ
            places=6,
        )

    def test_flame_wheel_return_ignores_a_usable_twin_rush(self):
        # ツインラッシュはチャージが1つ残っていれば残り0とみなすので、短くならない
        actions = [SkillAction("twin_rush"), SkillAction("spiral_blow", delay=1.0)]
        with_ability = run(actions, ("flame_wheel_return",))
        without = run(actions)
        rush = equipped_skill(without.character, "twin_rush")
        now = without.state.time
        self.assertEqual(without.state.recasts.charges(rush, now), 1)
        self.assertAlmostEqual(
            without.state.recasts.displayed_charge_remaining(rush, now),
            with_ability.state.recasts.displayed_charge_remaining(rush, now),
            places=6,
        )

    def test_spirit_fire_return_recovers_lost_frame_energy(self):
        def energy_after(abilities):
            sim = simulator(*abilities)
            sim.state.resources.get("frame_energy").current = 50
            sim.execute_action(Rotation([SkillAction("twin_rush")]))
            sim.run()
            return sim.state.resources.get("frame_energy").current

        lost = energy_after(("spirit_fire_return",)) - energy_after(())
        maximum = simulator().state.resources.get("frame_energy").maximum
        self.assertGreater(lost, 0)
        self.assertLessEqual(lost, (maximum - 50) * SpiritFireReturn.RATE * 1.5 + 1e-9)


class RankScalingAbilityTest(unittest.TestCase):
    def test_lucky_soul_does_not_scale_the_luck_multiplier_with_the_rank(self):
        """ステータス画面: ランクS・炎魂5・連撃3スタックで 197.42%（ランクの分は入っていない）。"""
        sim = simulator("formless_lucky_soul")
        base = sim.final_stat().dmg_luck
        sim.buff_manager.refresh(FormlessRankBuff(6), FormlessRank.DURATION)
        self.assertAlmostEqual(sim.final_stat().dmg_luck, base)

    def test_souls_add_the_luck_multiplier_without_the_strength_boost(self):
        """炎魂5個で幸運の一撃倍率+8%（108.42%→116.42%。筋力による+50%は掛からない）。"""
        from game_data.job_passives.twin_striker_common import TwinStrikerCommonPassive
        from engine.simulator import Simulator
        sim = Simulator(SCENARIO.build(), seed=0)
        base = sim.final_stat().dmg_luck
        sim.state.resources.get("frame_soul").current = 5
        self.assertAlmostEqual(
            sim.final_stat().dmg_luck - base, 5 * TwinStrikerCommonPassive.SOUL_DMG_LUCK)

    def test_strength_soul(self):
        from model.damage_context import DamageContext, NO_SKILL
        sim = simulator("formless_strength_soul")

        def strength_up():
            context = DamageContext(battle_state=sim.state, character=sim.character, skill=NO_SKILL)
            StatCalculator().build_working(context)
            return context.working_stat.strength_up

        base = strength_up()
        sim.buff_manager.refresh(FormlessRankBuff(6), FormlessRank.DURATION)
        self.assertAlmostEqual(strength_up() - base, 6 * FormlessStrengthSoul.STRENGTH_UP_PER_RANK)


class SetBonusTest(unittest.TestCase):
    def test_formless_set_bonuses_are_registered(self):
        from game_data.equipment.equipment_series import (
            GENMU, KYOSHOKU, FormlessGenmuFourPiece, FormlessGenmuTwoPiece,
            FormlessKyoshokuFourPiece, FormlessKyoshokuTwoPiece,
        )
        for series, two, four in ((GENMU, FormlessGenmuTwoPiece, FormlessGenmuFourPiece),
                                  (KYOSHOKU, FormlessKyoshokuTwoPiece, FormlessKyoshokuFourPiece)):
            types = {type(m) for m in series.active_bonuses(4, FORMLESS)}
            self.assertIn(two, types)
            self.assertIn(four, types)
            self.assertNotIn(four, {type(m) for m in series.active_bonuses(3, FORMLESS)})
            # 炎舞では双炎型のセット効果は働かない
            self.assertFalse(types & {type(m) for m in series.active_bonuses(4, CRIMSON)})

    def test_genmu_four_piece_boosts_eruption_after_axe_spiral(self):
        from game_data.equipment.equipment_series import FormlessGenmuFourPiece
        from game_data.skills.twin_striker_crimson import Eruption
        sim = simulator()
        before = sim.final_stat(Eruption(ratio=1.0)).skill_dmg_bonus
        sim.buff_manager.refresh(FormlessGenmuFourPiece.Buff(), FormlessGenmuFourPiece.DURATION)
        self.assertAlmostEqual(
            sim.final_stat(Eruption(ratio=1.0)).skill_dmg_bonus - before,
            FormlessGenmuFourPiece.DAMAGE_UP,
        )

    def test_genmu_four_piece_applies_within_the_same_axe_spiral(self):
        """実測: 火属性攻撃力243・ランク無しで、1回目と+13%の付いた2回目のイラプションが同じ 23348。"""
        from unittest.mock import patch

        from engine.damage_calculator import DamageCalculator
        from game_data.equipment.equipment_series import FormlessGenmuFourPiece
        character = genmu_character("eruption_mastery")
        original = DamageCalculator._calculate_damage
        bonuses = []

        def record(calculator, context, *args, **kwargs):
            if context.skill.name == "eruption":
                bonuses.append(context.final_stat.skill_dmg_bonus)
            return original(calculator, context, *args, **kwargs)

        for seed in range(32):
            sim = Simulator(character, seed=seed)
            with patch.object(DamageCalculator, "_calculate_damage", record):
                sim.execute_action(Rotation([SkillAction("axe_spiral")]))
                sim.run()
            if bonuses:
                break
        self.assertTrue(bonuses)
        self.assertEqual({round(b, 6) for b in bonuses}, {FormlessGenmuFourPiece.DAMAGE_UP})

    def test_crimson_set_bonuses_do_not_apply_to_formless(self):
        from game_data.equipment.equipment_series import (
            FormlessGenmuFourPiece, FormlessGenmuTwoPiece, GenmuFourPiece, GenmuTwoPiece,
        )
        types = {type(m) for m in genmu_character().equipment_modifiers}
        self.assertEqual(types, {FormlessGenmuTwoPiece, FormlessGenmuFourPiece})
        self.assertFalse(types & {GenmuTwoPiece, GenmuFourPiece})

    def test_kyoshoku_two_piece_fire_attack_stays_after_rank_expires(self):
        """ゲームでは一度ランクを獲得すると、ランクが消えた後も火属性攻撃力が残る（実測）。"""
        from game_data.equipment.equipment_series import FormlessKyoshokuTwoPiece
        from model.damage_context import NO_SKILL

        def gain(sim):
            context = DamageContext(battle_state=sim.state, character=sim.character, skill=NO_SKILL)
            StatCalculator().build_working(context)
            context.final_stat = sim.final_stat()
            before = context.final_stat.atk_fire_element
            FormlessKyoshokuTwoPiece().modify_final(context)
            return context.final_stat.atk_fire_element - before

        sim = simulator()
        self.assertEqual(gain(sim), 0)   # ランクを一度も獲得していない
        FormlessRank()._gain(sim)
        self.assertGreater(gain(sim), 0)
        for active in list(sim.state.active_modifiers):
            if isinstance(active.modifier, FormlessRankBuff):
                sim.buff_manager.remove(active)
        self.assertEqual(formless_rank(sim.state), 0)
        self.assertGreater(gain(sim), 0)

    def test_kyoshoku_four_piece_scales_fire_attack_with_rank(self):
        from game_data.equipment.equipment_series import FormlessKyoshokuFourPiece
        from model.damage_context import NO_SKILL
        sim = simulator()
        context = DamageContext(battle_state=sim.state, character=sim.character, skill=NO_SKILL)
        StatCalculator().build_working(context)
        working = context.working_stat
        working.atk_fire_element_up = 0
        FormlessKyoshokuFourPiece().modify_raw(context)
        self.assertEqual(working.atk_fire_element_up, 0)   # ランク0では乗らない
        sim.buff_manager.refresh(FormlessRankBuff(6), FormlessRank.DURATION)
        before = working.atk_fire_element_up
        FormlessKyoshokuFourPiece().modify_raw(context)
        self.assertAlmostEqual(working.atk_fire_element_up - before, 0.6)


class AbilityTreeTest(unittest.TestCase):
    def test_tree_shape(self):
        from game_data.ability_patterns.ability_node import FIRST_HALF
        nodes = list(TWIN_STRIKER_FORMLESS_ABILITY_TREE.nodes())
        self.assertEqual(len(nodes), 59)
        self.assertEqual(sum(n.section == FIRST_HALF for n in nodes), 30)

    def test_merges(self):
        parents = TWIN_STRIKER_FORMLESS_ABILITY_TREE.find_parents
        for node, expected in (
            ("flare_burst_inferno", {"formless_endurance_5", "formless_endurance_6"}),
            ("formless_strength_3", {"formless_endurance_2", "formless_endurance_crimson_blow"}),
            ("burn_attack", {"formless_strength_burn_attack", "formless_strength_supreme"}),
            ("formless_strength_11", {"eruption_flame", "eruption_lucky"}),
        ):
            self.assertEqual({p.id for p in parents(node)}, expected, node)

    def test_second_half_needs_the_first_half(self):
        builder = CharacterBuilder(
            job=TWIN_STRIKER_FORMLESS, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
        )
        with self.assertRaises(ValueError):
            builder.ability(*tree_selection("eruption_mastery", unlock=False))

    def test_scenario_selection_is_full(self):
        from scenarios.twin_striker_formless import ABILITIES
        self.assertEqual(len(ABILITIES), 70 - 31)


class OniBiAndFlareBurstTest(unittest.TestCase):
    """鬼火・狂炎・フレアバースト・流星火（skills/twin_striker_formless_effects.py）。"""

    def test_oni_bi_caps_at_ten_and_overflow_hits(self):
        from game_data.skills.twin_striker_formless_effects import apply_oni_bi, oni_bi_interval, oni_bi_stacks
        sim = simulator()
        apply_oni_bi(sim, 12)
        self.assertEqual(oni_bi_stacks(sim.state), 10)
        sim.run()
        # 上限に届いた付与の即時ダメージ（スタック数によらず1回）と、付いた瞬間から期限（10秒）の前まで間隔ごとのダメージ
        ticks = math.ceil(10 / oni_bi_interval(sim) - 1e-9)
        self.assertEqual(sim.result.skill_count.get("oni_bi", 0), 1 + ticks)

    def test_oni_bi_immediate_hit_once_per_application_from_the_tenth_stack(self):
        from game_data.skills.twin_striker_formless_effects import apply_oni_bi
        sim = simulator()
        hits = []
        original = sim.trigger_skill
        sim.trigger_skill = lambda skill, delay=0: (hits.append(skill.attacks[0].ratio / 0.35), original(skill, delay))
        apply_oni_bi(sim, 8)
        self.assertEqual([round(h) for h in hits], [8])       # 2秒ごとのダメージの1回目は付いた瞬間
        apply_oni_bi(sim, 1)
        self.assertEqual(len(hits), 1)                        # 9スタックではまだ出ない
        apply_oni_bi(sim, 1)
        apply_oni_bi(sim, 3)
        self.assertEqual([round(h) for h in hits], [8, 1, 1])

    def test_twelve_kyouen_trigger_flare_burst(self):
        from game_data.skills.twin_striker_formless_effects import add_kyouen, kyouen_stacks
        sim = simulator()
        add_kyouen(sim, 11)
        self.assertEqual(kyouen_stacks(sim.state), 11)
        add_kyouen(sim, 1)
        self.assertEqual(kyouen_stacks(sim.state), 0)
        sim.run()
        self.assertEqual(sim.result.skill_count.get("flare_burst", 0), 1)

    def test_flare_burst_luck_scales_with_oni_bi(self):
        from game_data.skills.twin_striker_formless_effects import apply_oni_bi, trigger_flare_burst
        sim = simulator("flare_burst_luck")
        apply_oni_bi(sim, 4)
        events = []
        original = sim.trigger_skill
        sim.trigger_skill = lambda skill, delay=0: (events.append(skill), original(skill, delay))
        trigger_flare_burst(sim)
        self.assertAlmostEqual(events[-1].damage_up, 4 * 0.05)

    def test_double_inferno_applies_three_stacks_per_hit(self):
        from game_data.skills.twin_striker_formless_effects import oni_bi_stacks
        for until in (0.8, 0.95, 1.1):
            sim = run([SkillAction("axe_spiral")], ("double_inferno",), until=until)
            hits = sim.result.skill_count.get("axe_spiral", 0)
            self.assertGreater(hits, 0)
            self.assertEqual(oni_bi_stacks(sim.state), min(10, 3 * hits), (until, hits))

    def test_inferno_stacks_per_cast_and_per_spin(self):
        from game_data.skills.twin_striker_formless_effects import oni_bi_stacks
        for actions, expected in (
            ([SkillAction("twin_rush")], lambda hits: hits),
            ([SkillAction("wrath_axe")], lambda hits: hits),
            ([SkillAction("axe_spiral")], lambda hits: hits),   # S4 は1ヒットにつき1つ（烈焔）
        ):
            sim = simulator("inferno")
            sim.buff_manager.refresh(CrimsonBlowDerive.Blaze(), CrimsonBlowDerive.BLAZE_DURATION)
            sim.execute_action(Rotation(actions))
            sim.run(until=0.9)
            name = actions[0].skill
            hits = sim.result.skill_count.get(name, 0)
            self.assertGreater(hits, 0)
            self.assertEqual(oni_bi_stacks(sim.state), expected(hits), name)

    def test_kyouen_all_expire_ten_seconds_after_last_update(self):
        from game_data.skills.twin_striker_formless_effects import add_kyouen, kyouen_stacks
        sim = simulator()
        seen = []
        add_kyouen(sim, 3)
        sim.execute_action(Rotation([WaitAction(8), Call(lambda s: add_kyouen(s, 1)), WaitAction(9.9),
                                     Call(lambda s: seen.append(kyouen_stacks(s.state))), WaitAction(0.2),
                                     Call(lambda s: seen.append(kyouen_stacks(s.state)))]))
        sim.run()
        # 1回目の付与から10秒を過ぎても、更新から10秒までは4スタック残り、過ぎると全部消える
        self.assertEqual(seen, [4, 0])

    def test_flare_burst_waits_for_its_cooldown(self):
        from game_data.skills.twin_striker_formless_effects import (
            FLARE_BURST_COOLDOWN, add_kyouen, kyouen_stacks,
        )
        sim = simulator()
        add_kyouen(sim, 12)
        add_kyouen(sim, 12)    # クールダウン中: 12に達しても出ない
        self.assertEqual(kyouen_stacks(sim.state), 12)
        sim.execute_action(Rotation([
            WaitAction(FLARE_BURST_COOLDOWN + 0.1), Call(lambda s: add_kyouen(s, 1)),
        ]))
        sim.run()
        self.assertEqual(sim.result.skill_count.get("flare_burst", 0), 2)

    def test_meteor_only_at_rank_s(self):
        from game_data.job_passives.twin_striker_formless import RANK_S
        sim = run([SkillAction("wrath_axe")], ("hellfire_meteor",))
        self.assertEqual(sim.result.skill_count.get("hellfire_meteor", 0), 0)
        sim = simulator("hellfire_meteor")
        sim.buff_manager.refresh(FormlessRankBuff(RANK_S - 1), FormlessRank.DURATION)
        sim.execute_action(Rotation([SkillAction("wrath_axe")]))
        sim.run()
        self.assertEqual(sim.result.skill_count.get("hellfire_meteor", 0), 1)


class LateAbilityTest(unittest.TestCase):
    def test_formless_combo_stacks_every_five_mastery_hits(self):
        from game_data.abilities.twin_striker_formless import FormlessCombo
        follow = Call(press_wrath_axe_follow_up)
        sim = run([SkillAction("wrath_axe"), follow, follow, follow], ("formless_combo",), until=2.0)
        hits = sum(sim.result.skill_count.get(n, 0)
                   for n in ("wrath_axe", "wrath_axe_2", "wrath_axe_3", "wrath_axe_4"))
        self.assertEqual(count_active(sim.state, FormlessCombo.Stack),
                         min(FormlessCombo.MAX_STACKS, hits // FormlessCombo.HITS_PER_STACK))

    def test_eruption_combo_and_lucky(self):
        from game_data.abilities.twin_striker_formless import EruptionCombo, EruptionLucky
        from game_data.skills.twin_striker_crimson import Eruption
        sim = simulator("eruption_combo", "eruption_lucky")
        base = simulator().final_stat(Eruption(ratio=1.0))
        sim.buff_manager.refresh(FormlessRankBuff(6), FormlessRank.DURATION)
        stat = sim.final_stat(Eruption(ratio=1.0))
        self.assertAlmostEqual(stat.skill_dmg_bonus - base.skill_dmg_bonus, 6 * EruptionCombo.DAMAGE_PER_RANK)
        self.assertAlmostEqual(stat.luck - base.luck, EruptionLucky.LUCK)

    def test_supreme_battlefield_and_ending_flame(self):
        from game_data.abilities.twin_striker_formless import EndingFlame, SupremeBattlefield
        plain = simulator().final_stat()
        stat = simulator("supreme_battlefield").final_stat()
        self.assertAlmostEqual(stat.fire_element_bonus - plain.fire_element_bonus,
                               SupremeBattlefield.FIRE_BONUS_PER_MASTERY * stat.mastery, places=6)
        sim = run([SkillAction("vortex_impact")], ("ending_flame",), until=1.0)
        self.assertEqual(count_active(sim.state, EndingFlame.Buff), 1)


class GearAbilityTest(unittest.TestCase):
    def gear(self, sim):
        from game_data.skills.twin_striker_common import BurningGear
        sim.buff_manager.refresh(BurningGear.Buff(), 15)

    def test_jakumetsu_hellfire_only_during_gear(self):
        from game_data.abilities.twin_striker_formless import JakumetsuHellfire
        sim = simulator("jakumetsu_hellfire")
        axe = equipped_skill(sim.character, "axe_spiral")
        before = sim.final_stat(axe).skill_dmg_bonus
        self.gear(sim)
        self.assertAlmostEqual(sim.final_stat(axe).skill_dmg_bonus - before, JakumetsuHellfire.DAMAGE_UP)

    def test_burn_acceleration_extends_gear_then_cuts_recast(self):
        from game_data.abilities.twin_striker_formless import BurnAcceleration
        from game_data.skills.twin_striker_common import BurningGear
        ability = BurnAcceleration()
        sim = simulator("burn_acceleration")
        self.gear(sim)
        for _ in range(12):
            ability.on_formless_rank_gain(1, sim)
        active = next(a for a in sim.state.active_modifiers if isinstance(a.modifier, BurningGear.Buff))
        # 延長は累計が5秒を超えるまで0.5秒ずつ＝最後の1回で5.5秒（実測のギアのバフ20.5秒）
        self.assertAlmostEqual(active.expire_time - sim.state.time, 15 + BurnAcceleration.MAX_EXTENSION + BurnAcceleration.STEP)

    def test_lucky_blade_and_eruption_flame(self):
        from game_data.abilities.twin_striker_formless import EruptionFlame, LuckyBlade
        from game_data.skills.twin_striker_crimson import Eruption
        sim = simulator("lucky_blade", "eruption_flame")
        plain = simulator()
        axe = equipped_skill(sim.character, "axe_spiral")
        self.assertAlmostEqual(sim.final_stat(axe).defense_ignore - plain.final_stat(axe).defense_ignore,
                               LuckyBlade.DEFENSE_IGNORE)
        self.assertAlmostEqual(
            sim.final_stat(Eruption(ratio=1.0)).fire_element_bonus
            - plain.final_stat(Eruption(ratio=1.0)).fire_element_bonus,
            EruptionFlame.FIRE_BONUS,
        )

    def test_starfire_caps_at_ten_stacks(self):
        from game_data.abilities.twin_striker_formless import Starfire
        sim = run([SkillAction("axe_spiral")], ("starfire",), until=2.0)
        hits = sim.result.skill_count.get("axe_spiral", 0)
        self.assertEqual(count_active(sim.state, Starfire.Stack), min(Starfire.MAX_STACKS, hits))

    def test_energy_reflux_restores_half_stamina(self):
        from game_data.skills.twin_striker_formless import EnergyReflux
        builder = CharacterBuilder(
            job=TWIN_STRIKER_FORMLESS, pattern=NO_PSYCHOSCOPE,
            ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
        ).stat(BASE_STAT)
        sim = Simulator(builder.skill("energy_reflux").build(), seed=0)
        stamina = sim.state.resources.get("stamina")
        stamina.current = 0
        sim.execute_action(Rotation([SkillAction("energy_reflux")]))
        sim.run()
        self.assertGreaterEqual(stamina.current, stamina.maximum * EnergyReflux.STAMINA_RATE)


class ScenarioTest(unittest.TestCase):
    def test_expected_mode_is_seed_independent(self):
        a = SCENARIO.run(seed=1, expected_damage=True).result.total_damage
        b = SCENARIO.run(seed=2, expected_damage=True).result.total_damage
        self.assertEqual(a, b)

    def test_every_mechanism_appears(self):
        damage = SCENARIO.run(seed=0).result.skill_damage
        for name in ("spiral_blow", "crimson_blow", "eruption", "twin_rush",
                     "wrath_axe", "wrath_axe_4", "axe_spiral",
                     "oni_bi", "flare_burst", "hellfire_meteor"):
            self.assertGreater(damage.get(name, 0), 0, name)


# ----------------------------------------------------------------
# S4 で変わったもの・足したもの
# ----------------------------------------------------------------

def factor_character(*factors, abilities=("eruption_mastery",)):
    """幻影因子を着けた双炎型（枠は因子の種類ごとに足す）。"""
    from game_data.factors.factor_type import FactorType
    builder = CharacterBuilder(
        job=TWIN_STRIKER_FORMLESS,
        pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
    ).stat(BASE_STAT)
    for name in MASTERY:
        builder.skill(name)
    if abilities:
        builder.ability(*tree_selection(*abilities))
    for factor_type in (FactorType.JOB, FactorType.SINGULARITY, FactorType.JOB_STASIS, FactorType.STASIS):
        builder.factor_capacity(factor_type, 4)
    for name in factors:
        builder.equip_factor(name)
    return builder.build()


class EruptionCapture:
    """`trigger_eruptions` に渡った値を記録する（発動はそのまま）。"""

    def __init__(self):
        from unittest.mock import patch
        import game_data.job_passives.twin_striker_formless as passive
        self.calls = []
        original = passive.trigger_eruptions

        def record(simulator, context, ratio, fixed, chances, *args, **kwargs):
            self.calls.append((context.skill.name, context.attack, ratio, fixed, chances))
            return original(simulator, context, ratio, fixed, chances, *args, **kwargs)

        self._patch = patch.object(passive, "trigger_eruptions", record)

    def __enter__(self):
        self._patch.__enter__()
        return self

    def __exit__(self, *exc):
        return self._patch.__exit__(*exc)


class S4EruptionTest(unittest.TestCase):
    def test_source_fixed_value_is_not_scaled(self):
        """発動元の倍率は 30%＋器用さ を掛け、固定値はそのまま乗る（S4 の炎舞の実測に合わせた。仮）。"""
        sim = simulator("eruption_mastery")
        with EruptionCapture() as capture:
            sim.execute_action(Rotation([SkillAction("twin_rush")]))
            sim.run()
        self.assertTrue(capture.calls)
        mastery = sim.final_stat().mastery
        for name, attack, ratio, fixed, _ in capture.calls:
            self.assertEqual(fixed, attack.fixed, name)
            self.assertAlmostEqual(ratio, attack.ratio * (FormlessRank.ERUPTION_BASE_RATIO + mastery), places=9)

    def test_singularity_x1_doubles_only_wrath_axe_chances(self):
        follow = Call(press_wrath_axe_follow_up)
        actions = [SkillAction("wrath_axe"), follow, follow, follow, SkillAction("twin_rush")]

        def chances(factors):
            sim = Simulator(factor_character(*factors), seed=0)
            with EruptionCapture() as capture:
                sim.execute_action(Rotation(list(actions)))
                sim.run()
            return {name: c for name, _, _, _, c in capture.calls}

        plain = chances(())
        doubled = chances(("twin_striker_s4_singularity_x1_g3",))
        for name in ("wrath_axe", "wrath_axe_2", "wrath_axe_3", "wrath_axe_4"):
            self.assertIn(name, doubled)
            for before, after in zip(plain[name], doubled[name]):
                self.assertAlmostEqual(after, before * 2)
        self.assertEqual(plain["twin_rush"], doubled["twin_rush"])

    def test_sixth_sense_x2_adds_the_meteor_as_a_source(self):
        from game_data.job_passives.twin_striker_formless import eruption_sources
        self.assertNotIn("hellfire_meteor", eruption_sources(factor_character()))
        self.assertIn(
            "hellfire_meteor", eruption_sources(factor_character("twin_striker_s4_sixth_x2_g3")))

    def test_sixth_sense_x3_summons_a_meteor_per_twin_rush_hit(self):
        def meteors(factors):
            sim = Simulator(factor_character(*factors), seed=0)
            sim.execute_action(Rotation([SkillAction("twin_rush")]))
            sim.run()
            self.assertEqual(sim.result.skill_count.get("twin_rush", 0), 2)
            return sim.result.skill_count.get("hellfire_meteor", 0)

        self.assertEqual(meteors(()), 0)
        # 1ヒットに1つ（2ヒットで2つ。S4双炎型の測定で X3 の流星火68回＝ツインラッシュ68ヒット）
        self.assertEqual(meteors(("twin_striker_s4_sixth_x3_g3",)), 2)

    def test_singularity_x2_adds_seasonal_damage_to_oni_bi(self):
        from game_data.skills.twin_striker_formless_effects import OniBi
        plain = Simulator(factor_character(), seed=0)
        sim = Simulator(factor_character("twin_striker_s4_singularity_x2_g3"), seed=0)
        stat = sim.final_stat(OniBi())
        self.assertAlmostEqual(
            stat.dmg_genmou - plain.final_stat(OniBi()).dmg_genmou, 2 * stat.luck + 2 * stat.mastery)

    def test_singularity_x2_scales_axe_spiral_hits_and_its_eruptions(self):
        """特異点X2 を着けているとアクススパイラルの1ヒット（とそこから出るイラプション）は 4/7（実測。鬼火は変わらない）。"""
        from game_data.factors.twin_striker import SingularityX2
        from game_data.skills.twin_striker_formless_effects import OniBi
        plain = Simulator(factor_character(), seed=0)
        sim = Simulator(factor_character("twin_striker_s4_singularity_x2_g3"), seed=0)
        axe = equipped_skill(sim.character, "axe_spiral")
        self.assertAlmostEqual(
            sim.final_stat(axe).damage_multiplier,
            plain.final_stat(equipped_skill(plain.character, "axe_spiral")).damage_multiplier * 4 / 7)
        self.assertEqual(sim.final_stat(OniBi()).damage_multiplier, plain.final_stat(OniBi()).damage_multiplier)

        def eruption_ratios(factors):
            sim = Simulator(factor_character(*factors), seed=0, expected_damage=True)
            ratios = []
            original = sim.trigger_skill

            def trigger(triggered, *args, **kwargs):
                if triggered.name == "eruption" and getattr(triggered, "source_skill", None) == "axe_spiral":
                    ratios.append(triggered.attacks[0].ratio)
                return original(triggered, *args, **kwargs)

            sim.trigger_skill = trigger
            sim.execute_action(Rotation([SkillAction("axe_spiral")]))
            sim.run(until=1.0)
            return ratios

        with_x2 = eruption_ratios(("twin_striker_s4_singularity_x2_g3",))
        without = eruption_ratios(())
        self.assertTrue(with_x2 and without)
        self.assertAlmostEqual(with_x2[0] / without[0], SingularityX2.AXE_SPIRAL_HIT_SHARE, places=3)


class S4AbilityTest(unittest.TestCase):
    def test_supreme_battlefield_value(self):
        from game_data.abilities.twin_striker_formless import SupremeBattlefield
        self.assertEqual(SupremeBattlefield.FIRE_BONUS_PER_MASTERY, 0.26)

    def test_lucky_blade_also_ignores_defense_for_eruption(self):
        from game_data.abilities.twin_striker_formless import LuckyBlade
        from game_data.skills.twin_striker_crimson import Eruption
        sim, plain = simulator("lucky_blade"), simulator()
        self.assertAlmostEqual(
            sim.final_stat(Eruption(ratio=1.0)).defense_ignore
            - plain.final_stat(Eruption(ratio=1.0)).defense_ignore,
            LuckyBlade.DEFENSE_IGNORE,
        )
        swing = equipped_skill(sim.character, "blazing_swing")
        self.assertEqual(sim.final_stat(swing).defense_ignore, plain.final_stat(swing).defense_ignore)

    def test_imprints_name_the_formless_skills(self):
        from game_data.imprints.imprint import IMPRINT_EFFECTS
        targets = {e.name: getattr(e, "target", None) for e in IMPRINT_EFFECTS}
        self.assertEqual(targets["ts_meteor_fire"], "hellfire_meteor")
        self.assertEqual(targets["ts_onibi"], "oni_bi")


def s4_raid_character(*abilities):
    """S4 のレイド防具（370）4部位の双炎型。"""
    return gear_character("s4_raid", 370, *abilities)


class S4SetBonusTest(unittest.TestCase):
    def test_only_the_formless_bonuses_apply(self):
        from game_data.equipment.equipment_series import S4FormlessFourPiece, S4FormlessTwoPiece
        self.assertEqual({type(m) for m in s4_raid_character().equipment_modifiers},
                         {S4FormlessTwoPiece, S4FormlessFourPiece})

    def test_two_piece_ultimate_grants_rank_s_and_attack(self):
        from game_data.equipment.equipment_series import S4FormlessTwoPiece
        sim = Simulator(s4_raid_character(), seed=0)
        sim.execute_action(Rotation([SkillAction("vortex_impact")]))
        sim.run(until=0.1)
        self.assertEqual(formless_rank(sim.state), FormlessRank.MAX_RANK)
        self.assertEqual(count_active(sim.state, S4FormlessTwoPiece.Buff), 1)

    def test_four_piece_cuts_gear_recast_after_gear_ends(self):
        from game_data.equipment.equipment_series import S4FormlessFourPiece
        from game_data.skills.twin_striker_common import BurningGear

        def remaining_after(character, gains):
            sim = Simulator(character, seed=0)
            gear = equipped_skill(sim.character, "burning_gear")
            seen = {}

            def gain_ranks(s):
                rank = next(p for p in s.character.job.passives if isinstance(p, FormlessRank))
                for _ in range(gains):
                    rank._gain(s, 1)

            def during(s):
                seen["during"] = s.state.recasts.displayed_remaining(gear, s.state.time)

            def after(s):
                seen["after"] = s.state.recasts.displayed_remaining(gear, s.state.time)

            sim.execute_action(Rotation([
                SkillAction("burning_gear"), WaitAction(1), Call(gain_ranks), Call(during),
                WaitAction(BurningGear.duration + 5),
                Call(after),
            ]))
            sim.run()
            return seen

        plain = remaining_after(genmu_character(), 3)
        some = remaining_after(s4_raid_character(), 3)
        many = remaining_after(s4_raid_character(), 20)
        # バーニングギアの効果中は縮まず、終わった後にまとめて縮む
        self.assertAlmostEqual(some["during"], plain["during"])
        self.assertAlmostEqual(plain["after"] - some["after"], 3 * S4FormlessFourPiece.STEP, places=6)
        self.assertAlmostEqual(plain["after"] - many["after"], S4FormlessFourPiece.MAX_CUT, places=6)


class OptimizerWeightTest(unittest.TestCase):
    def test_mastery_weight_is_simulated(self):
        """イラプションの倍率（30%＋器用さ）は発動の時点で決まるので、器用さの重みは影の評価では測れない。"""
        from optimizer.presets import TWIN_STRIKER_FORMLESS, crimson_start, formless_start
        from optimizer.stat_weights import timing_fields
        deltas = {"mastery_raw": 1000, "luck_raw": 1000, "versatility_raw": 1000}
        self.assertEqual(timing_fields(formless_start(TWIN_STRIKER_FORMLESS.name), deltas), {"mastery_raw"})
        # 炎舞は変わらない
        self.assertEqual(timing_fields(crimson_start(), deltas), set())


class EquipmentTablesTest(unittest.TestCase):
    def test_every_weapon_kind_can_be_built(self):
        """S2 の蒼海（武器改造が型で決まる）・暁光・レイド武器・極の武器を双炎型で組める。"""
        from game_data.equipment import tables
        from game_data.equipment.equipment import make_equipment
        from game_data.equipment.equipment_set import equipment_set
        mods = tuple(m.name for m in tables.fixed_weapon_mods("soukai", 180, FORMLESS))
        for weapon in (
            make_equipment("weapon", 180, kind="soukai", mods=mods),
            make_equipment("weapon", 370, kind="raid", rare_stat="raid_luck_damage_up"),
            make_equipment("weapon", 320, ("luck", "mastery", "luck"), rare_stat="weapon_atk_up"),
        ):
            with self.subTest(kind=weapon.kind.name):
                builder = CharacterBuilder(
                    job=TWIN_STRIKER_FORMLESS, pattern=NO_PSYCHOSCOPE,
                    ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
                ).stat(BASE_STAT)
                builder.equipment(equipment_set(weapon)).build()


class SixthSenseX1LuckTest(unittest.TestCase):
    def test_guaranteed_crit_does_not_reach_the_lucky_strike(self):
        """第六感X1 はイラプション本体だけを必ず会心にし、幸運の一撃の会心率（会心率＋lucky_crit）は変えない。"""
        from types import SimpleNamespace
        from game_data.factors.twin_striker import SixthSenseX1
        stat = SimpleNamespace(crit=0.16, lucky_crit=-0.4)
        SixthSenseX1.modify_final(None, SimpleNamespace(skill=SimpleNamespace(name="eruption"), final_stat=stat))
        self.assertEqual(stat.crit, 1.0)
        self.assertAlmostEqual(stat.crit + stat.lucky_crit, 0.16 - 0.4)


class FiveTargetsTest(unittest.TestCase):
    """かかし5体の実測から決めた当たり方。"""

    def _hits(self, scenario):
        from engine import attack_resolver
        hits = {}
        original = attack_resolver.AttackResolver.resolve

        def resolve(resolver, simulator, skill, attack):
            result = original(resolver, simulator, skill, attack)
            hits.setdefault(skill.name, []).append((attack, result))
            return result

        attack_resolver.AttackResolver.resolve = resolve
        try:
            scenario.run(seed=0)
        finally:
            attack_resolver.AttackResolver.resolve = original
        return hits

    def test_reach_and_flare_burst_bonus(self):
        from dataclasses import replace
        from scenarios.twin_striker_formless_auto_flare_burst_luck_5dummies import SCENARIO as luck
        from scenarios.twin_striker_formless_auto_eruption_luck_5dummies import SCENARIO as plain
        hits = self._hits(replace(luck, duration=60))
        counts = {name: {len(r.target_damages) for _, r in rows} for name, rows in hits.items()}
        self.assertEqual(counts["oni_bi"], {1})
        self.assertEqual(counts["crimson_blow_2"], {1})
        self.assertEqual(counts["crimson_blow"], {5})
        self.assertEqual([counts[f"wrath_axe{s}"] for s in ("", "_2", "_3", "_4")], [{1, 3}, {5}, {3}, {5}])
        first, second = (hits["wrath_axe"][i][1] for i in (0, 1))
        self.assertEqual((len(first.target_damages), len(second.target_damages)), (1, 3))

        def ratio(rows):
            damages = rows[-1][1].target_damages
            return damages[1] / damages[0]

        # フレアバースト［幸運］の上乗せは鬼火の付いた主対象だけに乗るので、ほかの敵は単体タグの 0.38倍より低い
        self.assertAlmostEqual(ratio(hits["flare_burst"]), 0.276, delta=0.01)
        self.assertAlmostEqual(ratio(self._hits(replace(plain, duration=60))["flare_burst"]), 0.38, delta=0.01)


class LuckySoulTest(unittest.TestCase):
    def test_rank_raises_only_the_lucky_strike(self):
        """双炎・幸運はランク1段階につき、幸運の一撃のダメージの汎用の区分にだけ+2%。"""
        from types import SimpleNamespace
        from game_data.abilities.twin_striker_formless import FormlessLuckySoul
        sim = simulator()
        for rank in (0, 3):
            if rank:
                sim.buff_manager.add(FormlessRankBuff(rank), 10)
            stat = SimpleNamespace(lucky_dmg_bonus=0.0)
            FormlessLuckySoul().modify_final(SimpleNamespace(final_stat=stat, battle_state=sim.state))
            self.assertAlmostEqual(stat.lucky_dmg_bonus, 0.02 * rank)
