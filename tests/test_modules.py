"""モジュール個体（`src/ResoSim/game_data/modules/module_item.py`）と価値表の部品の不変条件。

品質ごとの枠の規則（金3枠 10/10/5・紫2枠・青1枠、極は金の1枠目だけ、効果の重複なし、
装備は5個まで）、略称での読み込み、効果ごとの合計への集約、リンク効果の数の上書き、
物理/魔法ダメージのコアがジョブの攻撃の種類でだけ乗ること。
"""

import dataclasses
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.battle.battle_state import BattleState
from engine.stat_calculator import StatCalculator
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.character_builder import CharacterBuilder
from game_data.factor_patterns.registry import NO_PSYCHOSCOPE
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.modules.module import ModuleLinkBonus
from game_data.modules.module_item import (
    BLUE,
    GOLD,
    PURPLE,
    ModuleItem,
    module_totals,
    parse_module_item,
)
from model.damage_context import NO_SKILL, DamageContext
from optimizer.module_values import with_core
from scenarios.base_stat import BASE_STAT

# 魔法・氷のジョブ（攻撃の種類・属性で行き先が変わることを確かめるための、炎舞を書き換えたもの）
MAGIC_JOB = dataclasses.replace(
    TWIN_STRIKER_CRIMSON, id="test_magic_ice", damage_type="magic", main_stat="intellect", element="ice",
)


def _builder(job, tree):
    return CharacterBuilder(job=job, pattern=NO_PSYCHOSCOPE, ability_pattern=tree).stat(BASE_STAT)


def _final(character):
    context = DamageContext(
        character=character, skill=NO_SKILL, attack=None,
        battle_state=BattleState.from_character(character),
    )
    StatCalculator().build(context)
    return context.final_stat


class ModuleItemTest(unittest.TestCase):
    def test_quality_follows_the_number_of_slots(self):
        self.assertEqual(parse_module_item("極ダメ10 会心2 筋力5").quality, GOLD)
        self.assertEqual(parse_module_item("会心8 筋力6").quality, PURPLE)
        self.assertEqual(parse_module_item("会心10").quality, BLUE)

    def test_aliases_resolve_to_the_same_core(self):
        for spec in ("集中・攻撃速度", "攻撃速度", "攻速", "attack_speed_focus"):
            self.assertEqual(
                parse_module_item(f"{spec}9").cores, (("attack_speed_focus", 9),)
            )
        self.assertEqual(parse_module_item("筋力強化4").cores, (("strength_boost", 4),))
        self.assertEqual(parse_module_item("極ダメージ増強4 筋力1 会心1").cores[0][0], "kiwami_damage_amp")

    def test_slot_caps(self):
        parse_module_item("会心10 筋力10 攻速5")
        parse_module_item("会心10 筋力10")
        with self.assertRaises(ValueError):
            parse_module_item("会心10 筋力10 攻速6")     # 金の3枠目は5まで
        with self.assertRaises(ValueError):
            parse_module_item("会心11")
        with self.assertRaises(ValueError):
            parse_module_item("会心0 筋力3")

    def test_kiwami_only_in_the_first_slot_of_gold(self):
        with self.assertRaises(ValueError):
            parse_module_item("会心10 極ダメ2 筋力5")
        with self.assertRaises(ValueError):
            parse_module_item("極ダメ10 筋力5")           # 紫には出ない
        with self.assertRaises(ValueError):
            parse_module_item("極ダメ10")                 # 青にも出ない

    def test_no_duplicate_core_in_one_module(self):
        with self.assertRaises(ValueError):
            parse_module_item("会心10 会心2 筋力5")

    def test_slot_count(self):
        with self.assertRaises(ValueError):
            ModuleItem(())
        with self.assertRaises(ValueError):
            parse_module_item("会心1 筋力1 攻速1 詠唱1")

    def test_unknown_name(self):
        with self.assertRaises(ValueError):
            parse_module_item("何か10")

    def test_totals_add_the_same_core_across_modules(self):
        items = (
            parse_module_item("極ダメ10 会心2 筋力5"),
            parse_module_item("会心8 筋力6"),
        )
        self.assertEqual(
            module_totals(items),
            (("kiwami_damage_amp", 10), ("crit_focus", 10), ("strength_boost", 11)),
        )

    def test_at_most_five_modules(self):
        item = parse_module_item("会心1")
        module_totals((item,) * 5)
        with self.assertRaises(ValueError):
            module_totals((item,) * 6)

    def test_scenario_modules_match_the_items(self):
        from scenarios.twin_striker_crimson import MODULE_ITEMS, MODULES

        self.assertEqual(MODULES, module_totals(MODULE_ITEMS))
        self.assertEqual(
            sum(level for _, level in MODULES),
            sum(item.link_level for item in MODULE_ITEMS),
        )


class InventoryTest(unittest.TestCase):
    """ゲームの書き出し（`game_data/modules/inventory.py`）の読み込み。"""

    def _entry(self, quality, *attributes):
        return {
            "uuid": 1, "quality": quality,
            "attributes": [{"id": i, "name_en": "", "value": v} for i, v in attributes],
        }

    def test_reads_cores_in_slot_order(self):
        from game_data.modules.inventory import item_from_export

        item = item_from_export(self._entry(4, (2104, 10), (1409, 2), (1110, 5)))
        self.assertEqual(item.cores, parse_module_item("極ダメ10 会心2 筋力5").cores)
        self.assertEqual(item.label, "#1")

    def test_quality_must_match_the_slots(self):
        from game_data.modules.inventory import item_from_export

        with self.assertRaises(ValueError):
            item_from_export(self._entry(4, (1409, 8), (1110, 6)))

    def test_unknown_id(self):
        from game_data.modules.inventory import item_from_export

        with self.assertRaises(ValueError):
            item_from_export(self._entry(3, (9999, 8), (1110, 6)))

    def test_save_data_uses_mod_parts_for_slot_order(self):
        from game_data.modules.inventory import read_inventory

        data = {"ModulesPackage": {"Items": {"13366": {
            "Uuid": 13366, "Quality": 4, "Count": 1,
            "ModPartLevel": {"Levels": {"1409": 5, "1410": 7, "2405": 7}},
            "ModNewAttr": {"ModParts": [2405, 1410, 1409], "UpgradeRecords": []},
        }}}, "Mod": {"ModSlots": {"1": 13366}}}
        (raw, item), = read_inventory(data)[0]
        self.assertEqual(item.cores, parse_module_item("極HP吸収7 幸運7 会心5").cores)
        self.assertEqual(item.label, "#13366")

    def test_trimmed_save_data_without_mod_parts(self):
        """`ModParts` が無ければ極を先に、残りはリンクレベルの高い順（品質の規則を満たす並び）。"""
        from game_data.modules.inventory import read_inventory

        data = {"Items": {"7": {"ModPartLevel": {"Levels": {"1409": 5, "1410": 9, "2104": 3}}}}}
        (_raw, item), = read_inventory(data)[0]
        self.assertEqual(item.cores, parse_module_item("極ダメ3 幸運9 会心5").cores)
        self.assertEqual(item.label, "#7")

    def test_minimal_form_round_trips(self):
        from game_data.modules.inventory import minimal_json, read_inventory

        legacy = {"modules": [self._entry(4, (2104, 10), (1409, 2), (1110, 5)),
                              self._entry(3, (2205, 8), (1110, 6))]}
        kept, errors = read_inventory(legacy)
        self.assertEqual(len(kept), 1)          # 極は紫に付かない
        self.assertEqual(len(errors), 1)
        minimal = minimal_json(raw for raw, _item in kept)
        self.assertEqual(minimal, {"modules": {"1": [[2104, 10], [1409, 2], [1110, 5]]}})
        self.assertEqual([i for _r, i in read_inventory(minimal)[0]], [i for _r, i in kept])

    def test_minimal_form_by_name(self):
        """最小構成は効果を名前でも書け、1個を「名前＋リンクレベル」の文字列でも書ける。"""
        from game_data.modules.inventory import minimal_json, named_json, read_inventory

        expected = parse_module_item("極HP吸収7 幸運7 会心5").cores
        for data in (
            {"modules": {"1": [["極・HP吸収", 7], ["集中・幸運", 7], ["会心", 5]]}},
            {"modules": {"1": "極HP吸収7 集中・幸運7 会心5"}},
            {"modules": ["極HP吸収7 幸運7 会心5"]},
        ):
            (raw, item), = read_inventory(data)[0]
            self.assertEqual(item.cores, expected)
            self.assertEqual(raw.uuid, "1")
            self.assertEqual(minimal_json([raw]), {"modules": {"1": [[2405, 7], [1410, 7], [1409, 5]]}})
            self.assertEqual(read_inventory(named_json([raw]))[0][0][1].cores, expected)
        kept, errors = read_inventory({"modules": ["極ダメ10 知らない3", "攻撃速度9 会心6"]})
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(errors), 1)

    def test_unknown_shape(self):
        from game_data.modules.inventory import read_inventory

        with self.assertRaises(ValueError):
            read_inventory({"foo": 1})

    def test_game_ids_name_existing_cores(self):
        from game_data.modules.inventory import GAME_IDS
        from game_data.modules.registry import MODULE_REGISTRY

        names = {core.name for core in MODULE_REGISTRY}
        self.assertLessEqual(set(GAME_IDS.values()), names)


class ModuleSearchTest(unittest.TestCase):
    """価値表の点数で手持ちから一式を選ぶ（`optimizer/module_search.py`）。"""

    def _table(self):
        from optimizer.module_values import CoreValues, Gain, ModuleValueTable

        def core(name, *values):
            return CoreValues(name, tuple(Gain(v, 0) for v in values))

        return ModuleValueTable(
            base_modules=(), base_links=0, base_mean=1.0, runs=1, link=Gain(0.0001, 0),
            cores=(
                core("crit_focus", 0.001, 0.002, 0.003, 0.004, 0.03, 0.05),
                core("strength_boost", 0.001, 0.002, 0.003, 0.004, 0.02, 0.04),
                CoreValues("intellect_boost", ()),
            ),
        )

    def test_finds_the_combo_that_reaches_level_six(self):
        from optimizer.module_search import search

        items = [parse_module_item(t, str(i)) for i, t in enumerate((
            "会心10 筋力10", "会心10 筋力10", "知力10 筋力10",
            "会心5 知力10", "会心1", "筋力1", "知力10 会心3",
        ))]
        (best, *_) = search(self._table(), items, top=3, beam=50)
        self.assertEqual(dict(best.totals)["crit_focus"] >= 20, True)
        self.assertEqual(dict(best.totals)["strength_boost"] >= 20, True)
        self.assertEqual(len(best.items), 5)
        self.assertEqual(len({id(item) for item in best.items}), 5)

    def test_score_matches_the_table(self):
        from optimizer.module_search import combo_score

        table = self._table()
        items = (parse_module_item("会心10 筋力10"), parse_module_item("会心10 知力10"))
        # 会心20 → Lv6 0.05、筋力10 → Lv3 0.003、知力は効果なし、リンク合計40
        self.assertAlmostEqual(combo_score(table, items), 0.05 + 0.003 + 40 * 0.0001)

    def test_prune_keeps_enough_copies(self):
        from optimizer.module_search import ComboScorer, prune

        items = [parse_module_item("会心10 筋力10") for _ in range(7)] + [parse_module_item("会心5")]
        kept = prune(items, ComboScorer(self._table()))
        # 同じもの7個のうち、ほかの5個以上に負けるのは後ろの2個。会心5 は7個に負ける
        self.assertEqual(len(kept), 5)

    def test_grow_matches_the_plain_search(self):
        """合計を整数にまとめて1個ずつ足す段が、合計のタプルをそのまま足す素直な書き方と同じ状態を残すこと。"""
        from optimizer.module_search import ComboScorer, _grow

        scorer = ComboScorer(self._table())
        items = [parse_module_item(f"会心{a} 筋力{b}") for a in range(1, 11) for b in (1, 4, 7, 10)]
        items += [parse_module_item("知力10"), parse_module_item("会心7")]
        vectors, links_of = [scorer.vector(i) for i in items], [i.link_level for i in items]
        for beam in (20, 100_000):
            states = plain = {scorer.empty(): (frozenset(), 0)}
            for _ in range(4):
                best = {}
                for totals, (used, links) in plain.items():
                    for index, vector in enumerate(vectors):
                        if index in used:
                            continue
                        key, new = scorer.add(totals, vector), links + links_of[index]
                        if key not in best or new > best[key][1]:
                            best[key] = (used | {index}, new)
                plain = dict(sorted(best.items(), key=lambda kv: scorer.smooth(kv[0], kv[1][1]), reverse=True)[:beam])
                states = _grow(scorer, states, vectors, links_of, beam)
                self.assertEqual(list(states.items()), list(plain.items()))


class LinkTotalOverrideTest(unittest.TestCase):
    def _link(self, character):
        return [m for m in character.modules if isinstance(m, ModuleLinkBonus)]

    def test_override_replaces_the_sum(self):
        builder = _builder(TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_ABILITY_TREE)
        builder.module("crit_focus", 20).module_link_total(50)
        (link,) = self._link(builder.build())
        self.assertEqual(link.total_link_level, 50)

    def test_override_without_cores_still_gives_the_link_effect(self):
        builder = _builder(TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_ABILITY_TREE)
        (link,) = self._link(builder.module_link_total(10).build())
        self.assertEqual(link.bonus, 20)

    def test_with_core(self):
        base = (("a", 1), ("b", 2))
        self.assertEqual(with_core(base, "a", 5), (("a", 5), ("b", 2)))
        self.assertEqual(with_core(base, "a", 0), (("b", 2),))
        self.assertEqual(with_core(base, "c", 3), (("a", 1), ("b", 2), ("c", 3)))


class DamageTypeCoreTest(unittest.TestCase):
    """敏捷強化の「物理ダメージ」・知力強化の「魔法ダメージ」は合う攻撃の種類のジョブにだけ乗る。"""

    def _dmg_bonus(self, job, tree, core):
        with_core_ = _final(_builder(job, tree).module(core, 20).module_link_total(0).build())
        without = _final(_builder(job, tree).build())
        return with_core_.dmg_bonus - without.dmg_bonus

    def test_physical_job(self):
        self.assertAlmostEqual(
            self._dmg_bonus(TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_ABILITY_TREE, "agility_boost"),
            0.06,
        )
        self.assertEqual(
            self._dmg_bonus(TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_ABILITY_TREE, "intellect_boost"),
            0,
        )

    def test_magic_job(self):
        self.assertAlmostEqual(
            self._dmg_bonus(MAGIC_JOB, TWIN_STRIKER_CRIMSON_ABILITY_TREE, "intellect_boost"),
            0.06,
        )
        self.assertEqual(
            self._dmg_bonus(MAGIC_JOB, TWIN_STRIKER_CRIMSON_ABILITY_TREE, "agility_boost"),
            0,
        )


class AdaptabilityUptimeTest(unittest.TestCase):
    """極・適応力の攻撃力+%は、戦闘の状況の稼働率を掛けた分だけ乗る（ほかの効果は変わらない）。"""

    def _working(self, *allies):
        builder = _builder(TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_ABILITY_TREE)
        builder.module("kiwami_adaptability", 20).module_link_total(0)
        for ally in allies:
            builder.ally(ally)
        character = builder.build()
        context = DamageContext(
            character=character, skill=NO_SKILL, attack=None,
            battle_state=BattleState.from_character(character),
        )
        StatCalculator().build(context)
        return context.working_stat

    def test_uptime(self):
        idle = self._working()
        attacking = self._working("dummy_attacking")
        real = self._working("real_combat")
        real_30 = self._working("real_combat:adaptability=0.3")
        self.assertAlmostEqual(idle.atk_up - attacking.atk_up, 0.10)
        self.assertAlmostEqual(real.atk_up - attacking.atk_up, 0.05)
        self.assertAlmostEqual(real_30.atk_up - attacking.atk_up, 0.03)
        # 攻撃力の固定値・筋力は状況に依らない
        self.assertEqual(idle.atk, attacking.atk)
        self.assertEqual(idle.strength, attacking.strength)


class HighestPrimaryRateTest(unittest.TestCase):
    """「最も高い率に+X」（極・HP変動）は全部の効果を積んだ後に行き先が決まり、
    ファストなら速度、器用さなら属性ボーナス、幸運なら幸運ダメージまで届く。"""

    def _final(self, *allies):
        builder = _builder(TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_ABILITY_TREE)
        builder.module("kiwami_hp_wave", 20).module_link_total(0)
        for ally in allies:
            builder.ally(ally)
        return _final(builder.build())

    def test_hp_changing_keeps_hp_wave_active_and_reaches_derived_values(self):
        job = TWIN_STRIKER_CRIMSON
        before = self._final()
        after = self._final("real_combat")
        name = before.highest_primary_name()
        self.assertAlmostEqual(getattr(after, name) - getattr(before, name), 0.10)
        if name == "fast":
            self.assertGreater(after.attack_speed, before.attack_speed)
            self.assertAlmostEqual(
                after.general_attack_speed - before.general_attack_speed,
                after.attack_speed - before.attack_speed,
            )
        elif name == "mastery":
            self.assertAlmostEqual(
                after.fire_element_bonus - before.fire_element_bonus,
                0.10 * job.mastery_element_bonus_rate,
            )

    def _hp_wave_sim(self, *allies):
        from engine.simulator import Simulator

        builder = _builder(TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_ABILITY_TREE)
        builder.module("kiwami_hp_wave", 20).module_link_total(0)
        for ally in allies:
            builder.ally(ally)
        return Simulator(builder.build(), expected_damage=True)

    @staticmethod
    def _boost(field, amount):
        from model.modifier import Modifier

        class Boost(Modifier):
            def modify_active_final(self, context):
                setattr(context.final_stat, field, getattr(context.final_stat, field) + amount)

        return Boost()

    def _rates(self, sim):
        from game_data.battle_helpers import primary_rates
        return primary_rates(sim)[0]

    def test_hp_wave_destination_is_fixed_until_it_is_attached_again(self):
        """極・HP変動の行き先は付いた時点で決まり、ほかの率が追い越しても、切れて付き直すまで動かない。"""
        from game_data.modules.power_cores import HpWaveStack, KiwamiHpWave

        sim = self._hp_wave_sim()
        sim.buff_manager.add(self._boost("mastery", 0.30), 100)
        base = self._rates(sim)
        sim.gain_resource("hp", 1)                      # 満タンなので増えない＝付かない
        self.assertEqual(self._rates(sim), base)
        sim.spend_resource("hp", 1)
        self.assertAlmostEqual(self._rates(sim)["mastery"], base["mastery"] + 0.10)
        sim.buff_manager.add(self._boost("fast", base["mastery"] - base["fast"] + 0.05), 100)
        sim.spend_resource("hp", 1)                     # 付いている間は付け直さない
        rates = self._rates(sim)
        self.assertAlmostEqual(rates["mastery"], base["mastery"] + 0.10)
        self.assertAlmostEqual(rates["fast"], base["mastery"] + 0.05)
        wave = next(a for a in sim.state.active_modifiers if isinstance(a.modifier, HpWaveStack))
        sim.buff_manager.remove(wave)
        sim.spend_resource("hp", 1)                     # 自分の+10%を含まない率で比べる
        rates = self._rates(sim)
        self.assertAlmostEqual(rates["mastery"], base["mastery"])
        self.assertAlmostEqual(rates["fast"], base["mastery"] + 0.15)
        self.assertEqual(KiwamiHpWave.DURATION, 5)

    def test_hp_wave_in_constant_hp_change_moves_every_duration(self):
        """HPが常に変化する状況では、行き先を効果時間ごとに決め直す。"""
        sim = self._hp_wave_sim("real_combat")
        sim.buff_manager.add(self._boost("mastery", 0.30), 100)
        wave = next(m for m in sim.character.modules if m.name == "kiwami_hp_wave")
        wave._retarget(sim)
        before = self._rates(sim)
        sim.buff_manager.add(self._boost("fast", before["mastery"] - before["fast"] - 0.05), 100)
        sim.state.time = 4.9
        wave._retarget(sim)
        self.assertAlmostEqual(self._rates(sim)["mastery"], before["mastery"])
        sim.state.time = 5.0
        wave._retarget(sim)
        rates = self._rates(sim)
        self.assertAlmostEqual(rates["mastery"], before["mastery"] - 0.10)
        self.assertAlmostEqual(rates["fast"], before["mastery"] + 0.05)

    def test_hp_wave_uptime_fills_only_the_time_without_own_buff(self):
        """補う割合は、自分のHPの動きで付いていない間だけ、割合を掛けた量で足す。"""
        from game_data.modules.power_cores import HpWaveStack

        sim = self._hp_wave_sim("dummy_attacking:hp_wave=0.4")
        sim.buff_manager.add(self._boost("mastery", 0.30), 100)
        wave = next(m for m in sim.character.modules if m.name == "kiwami_hp_wave")
        base = self._rates(self._hp_wave_sim())["mastery"] + 0.30
        wave._retarget(sim)
        self.assertAlmostEqual(self._rates(sim)["mastery"], base + 0.04)
        sim.spend_resource("hp", 1)                     # 自分の分が付くと、重ならずに全部の量
        self.assertAlmostEqual(self._rates(sim)["mastery"], base + 0.10)
        own = next(a for a in sim.state.active_modifiers if isinstance(a.modifier, HpWaveStack))
        sim.buff_manager.remove(own)
        self.assertAlmostEqual(self._rates(sim)["mastery"], base + 0.04)

    @staticmethod
    def _stat(**rates):
        from model.final_stat import FinalStat

        values = dict(
            atk_magic=0, atk_refinement=0, atk_all_element=0, crit=0, fast=0, luck=0,
            mastery=0, versatility=0, dmg_crit=0, dmg_luck=0,
        )
        values.update(rates)
        return FinalStat(**values)

    def test_fast_route_reaches_attack_and_chant_speed(self):
        from model.working_stat import WorkingStat

        job = TWIN_STRIKER_CRIMSON
        stat = self._stat(fast=0.5, crit=0.3)
        stat.add_to_highest_primary(0.1)
        StatCalculator._apply_highest_primary_rate(stat, job, WorkingStat(atk_magic=0, atk_refinement=0, atk_all_element=0, atk_magic_up=0))
        self.assertAlmostEqual(stat.fast, 0.6)
        self.assertAlmostEqual(stat.attack_speed, 0.1 * job.fast_to_attack_speed)
        self.assertAlmostEqual(stat.general_attack_speed, 0.1 * job.fast_to_attack_speed)
        self.assertAlmostEqual(stat.chant_speed, 0.1 * job.fast_to_chant_speed)

    def test_mastery_route_reaches_the_job_element(self):
        from model.working_stat import WorkingStat

        stat = self._stat(mastery=0.5, crit=0.3)
        stat.add_to_highest_primary(0.1)
        StatCalculator._apply_highest_primary_rate(stat, MAGIC_JOB, WorkingStat(atk_magic=0, atk_refinement=0, atk_all_element=0, atk_magic_up=0))
        self.assertAlmostEqual(stat.ice_element_bonus, 0.1 * MAGIC_JOB.mastery_element_bonus_rate)
        self.assertEqual(stat.fire_element_bonus, 0)


if __name__ == "__main__":
    unittest.main()
