"""バトルイマジン（`src/ResoSim/game_data/imagines/`）の不変条件。

数値の正しさ（Wiki の値の転記）ではなく、データに依らず成り立つ性質を見る:
一覧と凸・レア度の扱い、名前（と凸つきの名前）で装備できること、どのイマジンも戦闘で
エラーなく動き期待値モードが seed に依存しないこと、エンジンに足した部品（攻撃の属性・
必ず会心・防御力/HP基準のダメージ・器用さの率など）の性質、最適化の候補の絞り込み。
"""

import dataclasses
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.actions import SkillAction, WaitAction
from engine.battle.target import Target, TargetState
from engine.damage_calculator import DamageCalculator
from engine.rotation.rotation import Rotation
from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.imagines.gold import (
    Denvel, GeniusCabbageKing, MukuBoss, StormGoblinKing, Tina,
)
from game_data.imagines.imagine import (
    DEFAULT_REFINE, RARITIES, REFINES, Imagine, ImagineProc,
)
from game_data.imagines.purple import (
    BlacklandFox, Dogolman, EmeraldHorn, MukuSmasher, MukuWarrior,
)
from game_data.imagines.registry import (
    IMAGINE_REGISTRY, imagine_names, imagines_of, split_refine,
)
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from model.damage_context import NO_SKILL, DamageContext
from scenarios.base_stat import BASE_STAT
from scenarios.rotation_script import refresh_imagines


CRIMSON_MASTERY = ("burning_rush", "lava_impact", "burning_cross", "ignition")


def crimson_builder():
    return CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    ).stat(BASE_STAT)


def crimson_character(*imagines):
    builder = crimson_builder()
    for imagine in imagines:
        builder.skill(imagine)
    for name in CRIMSON_MASTERY:
        builder.skill(name)
    return builder.build()


def crimson_rotation(imagines):
    """イマジンを入れ直しながら特殊攻撃・マスタリースキルを回す（約25秒）。"""
    actions = []
    for _ in range(4):
        actions += refresh_imagines(imagines)
        actions += [
            SkillAction("ignition"), SkillAction("lava_impact"), SkillAction("burning_cross"),
            SkillAction("blaze_axe"), SkillAction("blazing_swing", delay=1.2),
            SkillAction("blazing_swing", delay=1.2), SkillAction("blaze_axe", delay=1.2),
            WaitAction(2.0),
        ]
    return Rotation(actions)


def run(character, rotation, seed=0, expected_damage=True, until=30):
    simulator = Simulator(character, seed=seed, expected_damage=expected_damage)
    simulator.execute_action(rotation)
    simulator.run(until=until)
    return simulator


def final_stat(character, skill=NO_SKILL, active=()):
    simulator = Simulator(character)
    for buff, duration in active:
        simulator.buff_manager.add(buff, duration)
    context = DamageContext(
        battle_state=simulator.state, character=character, skill=skill, attack=None,
    )
    return StatCalculator().build(context), context


class ImagineRegistryTest(unittest.TestCase):

    def test_every_imagine_has_a_unique_name_rarity_and_display_name(self):
        names = [imagine.name for imagine in IMAGINE_REGISTRY]
        self.assertEqual(len(names), len(set(names)))
        for imagine in IMAGINE_REGISTRY:
            with self.subTest(imagine=imagine.name):
                self.assertIsNotNone(imagine.name)
                self.assertIn(imagine.rarity, RARITIES)
                self.assertTrue(imagine.display_name)
                self.assertEqual(imagine.skill_type, "imagine")

    def test_rarity_filter(self):
        self.assertEqual(imagines_of(None), IMAGINE_REGISTRY)
        purple = imagines_of("purple")
        self.assertTrue(purple)
        self.assertTrue(all(i.rarity == "purple" for i in purple))
        both = set(imagine_names(("gold", "humanoid")))
        self.assertEqual(
            both, {i.name for i in IMAGINE_REGISTRY if i.rarity in ("gold", "humanoid")},
        )
        with self.assertRaises(ValueError):
            imagines_of("rainbow")

    def test_gacha_gold_of_season_4_is_special_gold(self):
        """蝕花・幻花・陽炎＆月影・トナティウは金ではなく特殊金。"""
        special = set(imagine_names("humanoid"))
        self.assertLessEqual(
            {"eclipse_bloom_shade", "phantom_bloom_wreck", "moon_and_haze", "tonatiuh"}, special)

    def test_every_imagine_is_equippable_by_name(self):
        for imagine in IMAGINE_REGISTRY:
            with self.subTest(imagine=imagine.name):
                crimson_builder().skill(imagine.name)

    def test_break_values_are_kept_on_the_attacks(self):
        for imagine in IMAGINE_REGISTRY:
            for hit, attack in zip(imagine.HITS, imagine.attacks):
                self.assertEqual(attack.break_value, hit.break_value)
        # ムークボスは2ヒットに等分している（合計は一覧の値）
        self.assertEqual(sum(a.break_value for a in MukuBoss.attacks), 100)


class ImagineRefineTest(unittest.TestCase):
    """凸は数値だけのサブクラスで表す（名前は変わらない）。"""

    def test_default_refine_is_the_class_itself(self):
        self.assertIs(type(MukuBoss()), MukuBoss)
        self.assertIs(MukuBoss.at(DEFAULT_REFINE), MukuBoss)

    def test_refine_changes_numbers_but_not_the_name(self):
        zero = MukuBoss(0)
        self.assertIsInstance(zero, MukuBoss)
        self.assertEqual(zero.name, "muku_boss")
        self.assertEqual(zero.refine, 0)
        self.assertEqual(zero.charge_time, 90)
        self.assertAlmostEqual(sum(a.ratio for a in zero.attacks), 10.0)
        self.assertEqual(MukuBoss().charge_time, 60)
        self.assertAlmostEqual(sum(a.ratio for a in MukuBoss().attacks), 17.5)
        # 同じ凸は同じクラス（RecastManager は型で持つ）
        self.assertIs(type(MukuBoss(2)), type(MukuBoss(refine=2)))
        # バフの型は凸によらず共通
        self.assertIs(type(zero).Buff, MukuBoss.Buff)

    def test_every_imagine_can_be_built_at_every_refine(self):
        for imagine in IMAGINE_REGISTRY:
            for refine in range(REFINES):
                with self.subTest(imagine=imagine.name, refine=refine):
                    instance = imagine(refine)
                    self.assertEqual(instance.refine, refine)
                    self.assertEqual(instance.name, imagine.name)

    def test_invalid_refine_is_rejected(self):
        with self.assertRaises(ValueError):
            MukuBoss(6)
        with self.assertRaises(ValueError):
            MukuBoss(-1)

    def test_refine_in_the_name_string(self):
        self.assertEqual(split_refine("muku_boss:3"), ("muku_boss", 3))
        self.assertEqual(split_refine("muku_boss"), ("muku_boss", None))
        character = crimson_character("muku_boss:3", "emerald_horn")
        boss = character.skill("muku_boss")
        self.assertEqual(boss.refine, 3)
        # ローテーションの文字列は凸なしの名前で装備済みインスタンスに解決される
        simulator = run(character, crimson_rotation(("muku_boss", "emerald_horn")))
        self.assertGreater(simulator.result.skill_damage["muku_boss"], 0)

    def test_passive_grows_with_refine(self):
        low, _ = final_stat(crimson_character(MukuBoss(0), "emerald_horn"))
        high, _ = final_stat(crimson_character(MukuBoss(5), "emerald_horn"))
        self.assertAlmostEqual(high.dmg_crit - low.dmg_crit, 0.25 - 0.10)


class EveryImagineRunsTest(unittest.TestCase):
    """どのイマジンも戦闘でエラーなく動き、期待値モードの合計が seed に依存しない
    （`test_expected_damage_is_seed_independent` と同じ性質を全イマジンについて）。"""

    def test_crimson(self):
        for imagine in IMAGINE_REGISTRY:
            other = "emerald_horn" if imagine.name != "emerald_horn" else "muku_boss"
            with self.subTest(imagine=imagine.name):
                character = crimson_character(imagine.name, other)
                rotation = lambda: crimson_rotation((imagine.name, other))
                a = run(character, rotation(), seed=0).result.total_damage
                b = run(character, rotation(), seed=7).result.total_damage
                self.assertGreater(a, 0)
                self.assertAlmostEqual(a, b, delta=1e-6 * a)
                run(character, rotation(), seed=3, expected_damage=False)

    def test_battle_ends_without_a_time_limit(self):
        """周期で動く効果（落雷・燃焼・HPの減少）が、戦闘時間を決めないシナリオを終わらせなく
        しない（`PeriodicEvent` は他のイベントが残っている間だけ続く約束）。"""
        for imagine in IMAGINE_REGISTRY:
            other = "emerald_horn" if imagine.name != "emerald_horn" else "muku_boss"
            with self.subTest(imagine=imagine.name):
                character = crimson_character(imagine.name, other)
                simulator = run(
                    character, crimson_rotation((imagine.name, other)), until=10_000,
                    expected_damage=False,
                )
                self.assertTrue(simulator.events.empty())
                self.assertLess(simulator.state.time, 200)


class ImagineEffectTest(unittest.TestCase):

    def test_reusing_an_imagine_refreshes_its_buff(self):
        """チャージを2つ持つイマジンを続けて使っても、効果は重ならない。"""
        character = crimson_character("muku_boss", "emerald_horn")
        simulator = run(character, Rotation([
            SkillAction("muku_boss"), WaitAction(2), SkillAction("muku_boss"),
        ]), until=5)
        buffs = [
            a for a in simulator.state.active_modifiers
            if isinstance(a.modifier, MukuBoss.Buff)
        ]
        self.assertEqual(len(buffs), 1)
        self.assertEqual(simulator.result.skill_damage["muku_boss"] > 0, True)

    def test_imagine_without_buff_is_always_expired(self):
        character = crimson_character("iron_fang", "emerald_horn")
        fang = character.skill("iron_fang")
        simulator = Simulator(character)
        self.assertFalse(fang.effect_active(simulator.state))

    def test_always_crit_uses_critical_damage(self):
        character = crimson_character("muku_warrior", "emerald_horn")
        warrior = character.skill("muku_warrior")
        simulator = Simulator(character)
        context = DamageContext(
            battle_state=simulator.state, character=character, skill=warrior,
            attack=warrior.attacks[0],
        )
        StatCalculator().build(context)
        calculator = DamageCalculator()
        expected = calculator.expected_damage(context)
        luck = min(max(context.final_stat.luck, 0.0), 1.0)
        crit_only = (
            calculator._calculate_damage(context, True, False) * (1 - luck)
            + calculator._calculate_damage(context, True, True) * luck
        )
        self.assertAlmostEqual(expected, crit_only)
        self.assertTrue(calculator.calculate(context).critical)

    def test_other_element_bonus_only_applies_to_that_element(self):
        """ムークスマッシャーの雷属性ボーナスは雷属性の攻撃にだけ掛かる。"""
        with_bonus = crimson_character("muku_smasher", "emerald_horn")
        without = crimson_character("iron_fang", "emerald_horn")

        def damage(character, element):
            proc = ImagineProc("test_proc", 1.0, element=element)
            simulator = Simulator(character)
            context = DamageContext(
                battle_state=simulator.state, character=character, skill=proc,
                attack=proc.attacks[0],
            )
            StatCalculator().build(context)
            return DamageCalculator()._calculate_damage(context, False, False)

        self.assertGreater(damage(with_bonus, "thunder"), damage(without, "thunder"))
        self.assertAlmostEqual(damage(with_bonus, None), damage(without, None))
        self.assertAlmostEqual(damage(with_bonus, "fire"), damage(without, "fire"))

    def test_hp_scaling_is_proportional_to_max_hp(self):
        character = crimson_character("dogolman", "emerald_horn")
        dogolman = character.skill("dogolman")
        stat, context = final_stat(character, dogolman)
        context.attack = dataclasses.replace(dogolman.attacks[0], fixed=0)
        base = DamageCalculator()._calculate_damage(context, False, False)
        context.final_stat.hp *= 2
        self.assertAlmostEqual(DamageCalculator()._calculate_damage(context, False, False), 2 * base)

    def test_mastery_bonus_reaches_the_element_bonus(self):
        """器用さアップ（率）は器用さ→属性ボーナスの変換を通る。"""
        character = crimson_character("blackland_fox", "emerald_horn")
        fox = character.skill("blackland_fox")
        before, _ = final_stat(character)
        after, _ = final_stat(character, active=((BlacklandFox.Buff(fox), 20),))
        bonus = fox.value(BlacklandFox.ACTIVE[0][1])
        self.assertAlmostEqual(after.mastery - before.mastery, bonus)
        self.assertAlmostEqual(
            after.fire_element_bonus - before.fire_element_bonus,
            TWIN_STRIKER_CRIMSON.mastery_element_bonus_rate * bonus,
        )

    def test_endurance_up_raises_max_hp(self):
        plain, _ = final_stat(crimson_character("iron_fang", "emerald_horn"))
        tough, _ = final_stat(crimson_character("flame_ogre", "emerald_horn"))
        self.assertGreater(tough.hp, plain.hp)

    def test_scaling_remnant_passives_grow_with_refine(self):
        """蝕花の残影・幻花の残骸のパッシブは「1万ごとの率」も上限も凸で伸びる
        （幻花だけ1万ごとの率が無凸の値のままだった）。"""
        from game_data.imagines.new_s4 import EclipseBloomShade, PhantomBloomWreck
        for imagine in (EclipseBloomShade, PhantomBloomWreck):
            gains = []
            for refine in range(REFINES):
                for raw in (50_000, 1_000_000):   # 上限の手前と、上限
                    character = crimson_character(imagine(refine), "emerald_horn")
                    _, context = final_stat(character)
                    setattr(context.working_stat, imagine.RAW_FIELD, raw)
                    setattr(context.working_stat, imagine.BONUS_FIELD, 0.0)
                    character.skill(imagine.name).modify_raw(context)
                    gains.append(getattr(context.working_stat, imagine.BONUS_FIELD))
            with self.subTest(imagine=imagine.name):
                for refine, step in enumerate((1.0, 1.3, 1.6, 1.9, 2.2, 2.5)):
                    self.assertAlmostEqual(gains[2 * refine], 5 * 0.004 * step)
                    self.assertAlmostEqual(gains[2 * refine + 1], 0.06 * step)

    def test_boyce_extends_only_the_speed_bonus(self):
        """ボイスの延長で延びるのは攻撃速度・詠唱速度だけで、攻撃力アップは元の20秒で切れる。"""
        character = crimson_character("boyce", "emerald_horn")
        simulator = Simulator(character)
        boyce = character.skill("boyce")
        axe = character.skill("blaze_axe")
        plain, _ = final_stat(character)

        def stat():
            context = DamageContext(
                battle_state=simulator.state, character=character, skill=NO_SKILL, attack=None)
            return StatCalculator().build(context)

        simulator.buff_manager.refresh(type(boyce).Buff(boyce), boyce.duration)
        for _ in range(boyce.MAX_STACKS + 1):   # 上限まで＋延長1回
            boyce.on_cast(axe, simulator)
        simulator.state.time = boyce.duration - 0.1
        self.assertGreater(stat().atk, plain.atk)
        simulator.state.time = boyce.duration + 0.1
        self.assertAlmostEqual(stat().atk, plain.atk)
        self.assertGreater(stat().attack_speed, plain.attack_speed)
        self.assertAlmostEqual(
            boyce.active_buff(simulator.state).expire_time, boyce.duration + boyce.EXTENSION)

    def test_thunder_ogre_reduction_grows_with_refine(self):
        from game_data.imagines.gold import ThunderOgre
        self.assertEqual(
            [ThunderOgre(r).value(ThunderOgre.REDUCTION) for r in range(REFINES)],
            [0.5, 0.5, 0.5, 1.0, 1.0, 2.0])

    def test_igoleus_converts_the_final_crit_rate(self):
        """イゴレウスの「会心率60%を超えた分を会心ダメージへ」は、全部の効果を積んだ後の会心率で決まる
        （イゴレウスのバフが先に付いていて、イグニッションの会心が後から足されても入る）。"""
        from game_data.imagines.gold import Igoleus
        from game_data.skills.twin_striker_crimson import Ignition
        character = crimson_character("igoleus", "emerald_horn")
        igoleus = character.skill("igoleus")
        without, _ = final_stat(character, active=[(Ignition.Buff(), 15)])
        with_igoleus, _ = final_stat(character, active=[(Igoleus.Buff(igoleus), 20), (Ignition.Buff(), 15)])
        self.assertGreater(with_igoleus.crit, Igoleus.CRIT_THRESHOLD)
        expected = min((with_igoleus.crit - Igoleus.CRIT_THRESHOLD) * igoleus.value(Igoleus.CONVERSION),
                       igoleus.value(Igoleus.CONVERSION_CAP))
        self.assertAlmostEqual(with_igoleus.dmg_crit - without.dmg_crit, expected)

    def test_tina_shortens_recasts(self):
        character = crimson_character("tina", "emerald_horn")
        tina = character.skill("tina")
        _, context = final_stat(character)
        simulator = Simulator(character)
        base = simulator.timing.recast_speed(simulator, character.skill("lava_impact"))
        simulator.buff_manager.add(Tina.Buff(tina), 20)
        boosted = simulator.timing.recast_speed(simulator, character.skill("lava_impact"))
        self.assertAlmostEqual(boosted - base, 1.0)

    def test_genius_cabbage_king_averages_the_random_effect(self):
        """ランダムの効果は5つを1/5ずつ（足すだけの効果なので平均と同じ）。"""
        king = GeniusCabbageKing()
        passive = dict()
        for target, values in king.PASSIVE:
            passive[target] = passive.get(target, 0) + king.value(values)
        self.assertAlmostEqual(passive["versatility_raw"], 61600 / 5)
        self.assertAlmostEqual(passive["@main_stats"], 0.075 + 0.075 / 5)

    def test_denvel_drains_hp_while_active(self):
        character = crimson_character("denvel", "emerald_horn")
        simulator = run(character, Rotation([SkillAction("denvel"), WaitAction(25)]), until=25)
        self.assertGreater(simulator.result.resource_spent.get("hp", 0), 0)
        hp = simulator.state.resources.get("hp")
        # 0.2秒ごとに最大HPの0.1%を20秒 → 最大HPの約10%
        self.assertAlmostEqual(
            simulator.result.resource_spent["hp"] / hp.maximum, 0.10, delta=0.002,
        )

    def test_storm_goblin_king_rejects_unknown_plains(self):
        with self.assertRaises(ValueError):
            StormGoblinKing(plains=(("muku_boss", 5),))
        king = StormGoblinKing(plains=(("goblin_archer", 3),))
        self.assertEqual(king.plains, (("goblin_archer", 3),))


class ImagineTargetTest(unittest.TestCase):
    """複数の敵に関わる効果。"""

    def _run(self, *imagines, count=5, seed=0, allies=()):
        builder = crimson_builder()
        for name in imagines + CRIMSON_MASTERY:
            builder.skill(name)
        for ally in allies:
            builder.ally(ally)
        simulator = Simulator(builder.build(), seed=seed, expected_damage=True,
                              target=Target(max_hp=1e12, count=count))
        simulator.execute_action(crimson_rotation(imagines))
        simulator.run(until=30)
        return simulator

    def test_area_imagines_hit_everyone_equally(self):
        """範囲のイマジンは5体に71.9%ずつ、単体のイマジンは1体に100%・残りに38%。"""
        for name, factor in (("lolora", 5 * 3 ** -0.3), ("muku_warrior", 1 + 4 * 0.38)):
            with self.subTest(imagine=name):
                skill = crimson_character(name, "emerald_horn").skill(name)
                state = TargetState(Target(max_hp=1e12, count=5))
                self.assertAlmostEqual(sum(state.spread(1.0, skill)), factor)

    def test_eclipse_bonus_only_reaches_the_main_target(self):
        from game_data.imagines.new_s4 import EclipseBloomShade
        character = crimson_character("eclipse_bloom_shade", "emerald_horn")
        simulator = Simulator(character, target=Target(max_hp=1e12, count=3))
        shade = character.skill("eclipse_bloom_shade")
        context = DamageContext(battle_state=simulator.state, character=character,
                                skill=character.skill("burning_cross"), attack=None)
        StatCalculator().build(context)
        buff = EclipseBloomShade.Buff(shade)
        bonuses = [0.0] * 3
        buff.adjust_target_bonuses(context, bonuses, [0, 1, 2])
        self.assertEqual(bonuses, [0.0] * 3)      # 90%に届いていなければ変わらない
        shade.threshold_effect(context, buff)
        buff.adjust_target_bonuses(context, bonuses, [0, 1, 2])
        self.assertEqual(bonuses[0], 0.0)
        self.assertAlmostEqual(bonuses[1], -0.30)
        self.assertAlmostEqual(bonuses[2], -0.30)

    def test_moon_and_haze_luck_effect_crit_drops_every_30_hits(self):
        character = crimson_character("moon_and_haze", "goblin_archer")
        moon = character.skill("moon_and_haze")
        buff = type(moon).Buff(moon)
        proc = ImagineProc("x", 1.0, luck_effect=True)
        plain, _ = final_stat(character, skill=proc)
        for hits, expected in ((0, 0.70), (29, 0.70), (30, 0.595), (90, 0.385), (300, 0.385)):
            buff.hits = hits
            boosted, _ = final_stat(character, skill=proc, active=[(buff, 20)])
            self.assertAlmostEqual(boosted.crit - plain.crit, expected)
        other, _ = final_stat(character)
        same, _ = final_stat(character, active=[(buff, 20)])
        self.assertAlmostEqual(same.crit, other.crit)   # 幸運効果でない攻撃には乗らない

    def test_stream_shadow_dummy_returns_a_share_of_the_damage(self):
        """ダミーのダメージは、置いてある間の合計の6%を超えず、7回まで。"""
        simulator = self._run("stream_shadow", "emerald_horn", count=1)
        burst = simulator.result.skill_damage["stream_shadow_burst"]
        self.assertGreater(burst, 0)
        self.assertLess(burst, 0.06 * (simulator.result.total_damage - burst))

    def test_goblin_guard_defense_down_does_not_stack(self):
        """キングゴブリンの衛士とゴブリン衛士の防御力ダウンは、強い方だけが効く（付いた順によらない）。"""
        from game_data.imagines.gold import GoblinKing, _GuardDebuff
        from game_data.imagines.purple import GoblinGuard
        character = crimson_character("lolora", "emerald_horn")

        def down(*buffs):
            return final_stat(character, active=[(b, 10) for b in buffs])[0].defense_down

        for king, guard, expected in ((5, 5, 2000), (5, 0, 2000), (0, 5, 2000), (0, 0, 1000)):
            with self.subTest(king=king, guard=guard):
                a, b = _GuardDebuff(GoblinKing(king)), GoblinGuard.Buff(GoblinGuard(guard))
                self.assertAlmostEqual(down(a, b), expected)
                self.assertAlmostEqual(down(b, a), expected)
        self.assertAlmostEqual(down(_GuardDebuff(GoblinKing(5))), 2000)

    def test_party_imagines_reach_the_player(self):
        plain = self._run("lolora", "emerald_horn").result.total_damage
        for ally in ("imagine_valley_vanguard", "imagine_dream_host", "imagine_goblin_guard"):
            with self.subTest(ally=ally):
                boosted = self._run("lolora", "emerald_horn", allies=(ally,)).result.total_damage
                self.assertGreater(boosted, plain)


class ImagineOptimizerTest(unittest.TestCase):

    def test_candidates_follow_rarity_and_keep_the_start(self):
        from optimizer.optimizer import imagine_candidates, start_spec
        from optimizer.presets import PRESETS, TWIN_STRIKER_CRIMSON as TEMPLATE

        preset = dataclasses.replace(
            PRESETS["s4_twin_striker_crimson_320_3min"], imagine_rarities=("purple",),
            imagine_refines={"muku_boss": 3},
        )
        candidates = imagine_candidates(preset, TEMPLATE)
        names = {split_refine(c)[0] for c in candidates}
        self.assertIn("muku_boss", names)          # 出発点（金）は残る
        self.assertIn("muku_scout", names)
        self.assertNotIn("denvel", names)
        self.assertIn("muku_boss:3", candidates)
        start = start_spec(preset)
        self.assertIn("muku_boss:3", start.skills)
        self.assertEqual(
            tuple(split_refine(n)[0] for n in start.imagines), ("muku_boss", "muku_scout"),
        )

    def test_excluded_imagines_are_not_candidates_even_at_the_start(self):
        from optimizer.optimizer import imagine_candidates
        from optimizer.presets import PRESETS, TWIN_STRIKER_CRIMSON as TEMPLATE

        preset = dataclasses.replace(
            PRESETS["s4_twin_striker_crimson_320_3min"], imagine_rarities=None,
            imagine_excluded=("emerald_horn", "denvel"),
        )
        names = {split_refine(c)[0] for c in imagine_candidates(preset, TEMPLATE)}
        self.assertNotIn("emerald_horn", names)    # 出発点で装備していても外す
        self.assertNotIn("denvel", names)
        self.assertIn("muku_boss", names)

    def test_many_candidates_are_searched_one_slot_at_a_time(self):
        from optimizer.optimizer import IMAGINE_PAIR_LIMIT, Optimizer
        from optimizer.presets import PRESETS

        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        optimizer = Optimizer(preset, evaluator=None, log=lambda *_: None)
        self.assertGreater(
            len(optimizer.imagines) * (len(optimizer.imagines) - 1) // 2, IMAGINE_PAIR_LIMIT,
        )
        pairs = optimizer.imagine_pairs(preset.start)
        self.assertEqual(len(pairs), 1 + 2 * (len(optimizer.imagines) - 2))
        for pair in pairs:
            self.assertEqual(len(set(pair)), 2)
            self.assertTrue(set(pair) & set(preset.start.imagines))


if __name__ == "__main__":
    unittest.main()


class MukuScoutStackTest(unittest.TestCase):
    """ムークスカウトのパッシブ: 3秒間に10回のダメージで攻撃力+X%を1スタック（最大3・5秒）。"""

    class _Stat:
        luck = 0.0
        lucky_disabled = True

    class _Result:
        lucky = False

    def _hits(self, simulator, scout, times):
        context = type("Context", (), {"final_stat": self._Stat(), "battle_state": simulator.state})()
        for t in times:
            simulator.state.time = t
            scout.on_hit(context, self._Result(), simulator)

    def _simulator(self):
        from game_data.imagines.purple import MukuScout
        character = (
            CharacterBuilder(job=TWIN_STRIKER_CRIMSON, pattern=NO_PSYCHOSCOPE,
                             ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE)
            .stat(BASE_STAT).skill("muku_scout").build()
        )
        simulator = Simulator(character)
        scout = next(s for s in character.skills if isinstance(s, MukuScout))
        return simulator, scout

    def test_ten_hits_within_three_seconds_give_one_stack(self):
        simulator, scout = self._simulator()
        self._hits(simulator, scout, [i * 0.1 for i in range(9)])
        self.assertEqual(scout.stacks(simulator.state), 0)
        self._hits(simulator, scout, [0.9])
        self.assertEqual(scout.stacks(simulator.state), 1)

    def test_hits_spread_over_more_than_three_seconds_do_not_stack(self):
        simulator, scout = self._simulator()
        self._hits(simulator, scout, [i * 0.5 for i in range(10)])
        self.assertEqual(scout.stacks(simulator.state), 0)

    def test_stacks_cap_and_expire(self):
        simulator, scout = self._simulator()
        self._hits(simulator, scout, [i * 0.01 for i in range(50)])
        self.assertEqual(scout.stacks(simulator.state), scout.STACKS)
        simulator.state.time = 0.49 + scout.STACK_DURATION + 0.01
        self.assertEqual(scout.stacks(simulator.state), 0)


class LoloraTest(unittest.TestCase):
    """ロローラ（S4炎舞3分320紫の実測）: 5ヒット・基本の分は最後のヒットから20秒・スタックの分は最後のヒット＋20秒。"""

    def _run(self, until):
        from webapp.timeline import TimelineLog
        character = crimson_character("lolora")
        simulator = Simulator(character, expected_damage=True, debug_log=(log := TimelineLog()))
        simulator.execute_action(Rotation([SkillAction("lolora"), WaitAction(40.0)]))
        simulator.run(until=until)
        return simulator, log

    def _buffs(self, simulator):
        from game_data.imagines.gold import Lolora
        kinds = {type(a.modifier) for a in simulator.state.active_modifiers}
        return Lolora.Buff in kinds, Lolora.BaseBuff in kinds

    def test_five_hits_and_the_base_starts_at_the_last_hit(self):
        from game_data.imagines.gold import Lolora
        simulator, log = self._run(until=Lolora.FIRST_HIT + Lolora.HIT_OFFSETS[1] + 0.05)
        times = [t for t, skill, *_ in log.attacks if skill.name == "lolora"]
        self.assertEqual(len(times), 2)
        self.assertEqual(self._buffs(simulator), (True, False))   # 最後のヒットまで基本の分は付かない
        last = Lolora.FIRST_HIT + Lolora.HIT_OFFSETS[-1]
        simulator.run(until=last + 0.05)
        self.assertEqual(len([t for t, skill, *_ in log.attacks if skill.name == "lolora"]), len(Lolora.HIT_OFFSETS))
        self.assertEqual(self._buffs(simulator), (True, True))
        simulator.run(until=last + Lolora.DURATION + 0.05)
        self.assertEqual(self._buffs(simulator), (False, False))   # ダメージが無いので延長されず、どちらも切れる

    def test_own_hits_do_not_get_the_bonus(self):
        simulator, _ = self._run(until=3.0)
        lolora = simulator.character.skill("lolora")
        own = DamageContext(battle_state=simulator.state, character=simulator.character, skill=lolora, attack=None)
        other = DamageContext(battle_state=simulator.state, character=simulator.character,
                              skill=simulator.character.skill("burning_cross"), attack=None)
        StatCalculator().build(own)
        StatCalculator().build(other)
        self.assertAlmostEqual(own.final_stat.dmg_bonus, final_stat(simulator.character, skill=lolora)[0].dmg_bonus)
        cross = final_stat(simulator.character, skill=simulator.character.skill("burning_cross"))[0]
        self.assertGreater(other.final_stat.dmg_bonus, cross.dmg_bonus)
