"""最適化（`src/ResoSim/optimizer/`）の部品のテスト。

最適化そのもの（数十分かかる）は回さず、部品が満たすべき性質だけを見る:
候補の表し方（`BuildSpec`）が実物のビルドをそのまま再現すること、アビリティツリーの
組み立てが常に `CharacterBuilder` の受け付ける選択を作ること、影の評価が本来の経過を
変えないこと、装備の配分が検証を通ること。
"""

import unittest
from dataclasses import replace

import _bootstrap  # noqa: F401  (sys.path 設定)

from engine.simulator import Simulator
from game_data.character_builder import CharacterBuilder
from game_data.equipment.equipment_set import equipment_set
from game_data.equipment.equipment_slot import EquipmentSlot
from game_data.factors.factor_type import FactorType
from optimizer import battle
from optimizer.ability_tree import AbilityTree
from optimizer.equipment_search import (
    SERIES_STEPS, allocate_profiles, apply_moves, best_moves, contributions,
    options_by_slot, piece_options,
)
from optimizer.evaluator import Estimate, run_seeds, t_threshold
from optimizer.optimizer import Optimizer
from optimizer.presets import PRESETS, TWIN_STRIKER_CRIMSON, crimson_current
from optimizer.rotation_search import labeled_rotation_neighbors, rotation_neighbors, uses_any
from optimizer.spec import (
    build_character, build_rotation, build_scenario, factor_capacities, ordered_abilities,
)
from optimizer.stat_model import RateModel, allocations
from optimizer.stat_weights import (
    ShadowAttackResolver, inert_fields, run_shadow, run_shadow_python, timing_fields,
)
from scenarios import twin_striker_crimson as crimson


# 実物のビルドの装備レベル（レイド武器・虚妄は250、極は240）
CURRENT_LEVELS = {"raid": 250, "kyomou": 250, "kyoku": 240, "takumi": 240}
# 装備の候補を並べるときの上限（虚妄・レイド武器は270、極・匠は260）
LEVELS_270 = {"kyomou": 270, "raid": 270, "kyoku": 260, "takumi": 260}
JOB = TWIN_STRIKER_CRIMSON.job


def _current_spec():
    return crimson_current(CURRENT_LEVELS)


def _run(character, spec, resolver=None):
    simulator = Simulator(character, seed=0, expected_damage=True, sample_events=True)
    if resolver is not None:
        simulator.attack_resolver = resolver(simulator.attack_resolver)
    crimson.setup(simulator)
    simulator.execute_action(crimson.rotation(spec.imagines))
    simulator.run(until=60)
    return simulator


class BuildSpecTest(unittest.TestCase):

    def test_spec_reproduces_the_scenario(self):
        """候補の表し方で実物のビルドを書くと、シナリオと同じ結果になる。"""
        spec = _current_spec()
        self.assertEqual(
            build_character(spec).stat, crimson.build_character().stat,
        )
        expected = crimson.SCENARIO.run(seed=3, expected_damage=True).result.total_damage
        self.assertEqual(
            _run_one(spec, seed=3, sample_events=False), expected,
        )

    def test_spec_holds_the_same_content(self):
        """アビリティ・因子・スキルの中身が実物と同じ（並び順は違ってよい）。

        並び順が違うと `on_hit` の呼ばれる順が変わり、乱択モードでは乱数の消費順がずれて
        seed ごとの値は一致しない（分布は同じ）。期待値の1本道は上のテストで一致する。
        """
        spec = _current_spec()
        ours, theirs = build_character(spec), crimson.build_character()
        self.assertEqual(set(map(id, ours.abilities)), set(map(id, theirs.abilities)))
        self.assertEqual(
            sorted(f.name for f in ours.factors), sorted(f.name for f in theirs.factors),
        )
        self.assertEqual(
            sorted(s.name for s in ours.skills), sorted(s.name for s in theirs.skills),
        )

    def test_evaluator_matches_scenario_mean(self):
        """評価値は `Scenario.mean()` と同じ定義。"""
        spec = _current_spec()
        totals = run_seeds(spec, (0, 1))
        self.assertAlmostEqual(
            sum(totals) / 2, build_scenario(spec).mean(2).total_damage, places=3,
        )

    def test_stat_offsets_are_added_to_the_base_stat(self):
        spec = _current_spec()
        shifted = spec.with_(stat_offsets=(("crit_raw", 1000),))
        self.assertEqual(
            build_character(shifted).stat.crit_raw,
            build_character(spec).stat.crit_raw + 1000,
        )

    def test_factor_capacities_follow_the_branch_selection(self):
        # 夢幻アローレインの分岐C（最後）: 0 は特異点、1 は第六感の枠
        spec = _current_spec()
        self.assertEqual(factor_capacities(spec)[FactorType.SINGULARITY], 1)
        self.assertEqual(factor_capacities(spec)[FactorType.JOB], 2)
        sixth = spec.with_(factor_selections=spec.factor_selections[:-1] + (1,))
        self.assertNotIn(FactorType.SINGULARITY, factor_capacities(sixth))
        self.assertEqual(factor_capacities(sixth)[FactorType.JOB], 3)

    def test_fit_factors_matches_the_capacity(self):
        """分岐を変えて枠が減ったら、枠に収まる組だけが候補になる。"""
        optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                              log=lambda m: None)
        spec = _current_spec()
        # 分岐Cを第六感にすると特異点の枠が無くなる: 特異点の因子は外れ、空いた第六感の枠を埋めた組が候補になる
        sixth = spec.with_(factor_selections=spec.factor_selections[:-1] + (1,))
        variants = optimizer.fit_factors(sixth)
        self.assertTrue(variants)
        for variant in variants:
            self.assertFalse(any("singularity" in name for name in variant.factors))
            build_character(variant)             # 枠を超えていれば equip_factor が落ちる


def _run_one(spec, seed, sample_events):
    simulator = Simulator(
        build_character(spec), seed=seed, expected_damage=True, sample_events=sample_events,
    )
    crimson.setup(simulator)
    simulator.execute_action(crimson.rotation(spec.imagines))
    simulator.run(until=60, from_first_hit=True)
    return simulator.result.total_damage


class KeepGearTest(unittest.TestCase):
    """`Preset.keep_gear`（`--keep-gear`）: 装備の種別・品質・完成度を出発点のまま選ぶ。"""

    def test_options_keep_kind_quality_and_completeness(self):
        import dataclasses
        from optimizer.equipment_search import options_by_slot
        from optimizer.presets import PRESETS
        from optimizer.spec import template

        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        job = template(preset.start.template).job
        gear = list(preset.start.equipment)
        gear[1] = dataclasses.replace(gear[1], quality="purple", completeness=60, rare_stat=None)
        gear[2] = dataclasses.replace(gear[2], completeness=40)
        options = options_by_slot(job, preset.levels, preset.gem_grade, preset.gem_rarities, keep=tuple(gear))
        for current in gear:
            found = next(o for slot, o in options.items() if slot.value == current.slot)
            self.assertTrue(found)
            self.assertEqual({(o.kind, o.quality, o.completeness) for o in found},
                             {(current.kind, current.quality, current.completeness)})
        head = next(o for slot, o in options.items() if slot.value == "head")
        self.assertEqual({o.rare_stat for o in head}, {None})   # 紫はレアステータス無し
        for option in head[:5]:
            option.to_equipment().validate(job.main_stat, job.id)


class NoAutoAssistTest(unittest.TestCase):
    """`Preset.no_auto_assist`（`--no-auto-assist`）: ローテーションの最適化がオートアシストの手を新しく足さない。"""

    @staticmethod
    def _auto_steps(script):
        from optimizer.optimizer import _auto_assist_steps
        return _auto_assist_steps(script)

    def _neighbors(self, script, no_auto):
        import dataclasses
        preset = dataclasses.replace(PRESETS["s4_twin_striker_formless_320_3min"], no_auto_assist=no_auto)
        optimizer = Optimizer(preset, evaluator=None, log=lambda m: None)
        return optimizer._rotation_neighbors(script)

    def test_no_new_auto_assist_steps(self):
        from scenarios.rotation_script import RotationScript

        script = RotationScript(steps=(("press", "twin_rush"), ("press", "spiral_blow")), loop_from=0)
        added = lambda neighbors: [c for c in neighbors.values() if self._auto_steps(c)]
        self.assertTrue(added(self._neighbors(script, False)))     # 既定では足す候補がある
        self.assertFalse(added(self._neighbors(script, True)))

    def test_existing_auto_assist_step_is_kept(self):
        from optimizer.optimizer import _adds_auto_assist
        from scenarios.formless_auto_assist import AUTO_SKILLS
        from scenarios.rotation_script import RotationScript

        auto = ("auto_assist", AUTO_SKILLS)
        script = RotationScript(steps=(auto, ("press", "twin_rush")), loop_from=1)
        neighbors = self._neighbors(script, True)
        self.assertTrue(any(auto in c.steps for c in neighbors.values()))
        self.assertTrue(all(self._auto_steps(c) <= {auto} for c in neighbors.values()))
        plain = RotationScript(steps=(("press", "twin_rush"),), loop_from=0)
        self.assertTrue(_adds_auto_assist(script, plain))           # プールから乗り換えると足すことになる
        self.assertFalse(_adds_auto_assist(plain, script))
        nested = RotationScript(steps=(("if", ("formless_rank_s",), auto),), loop_from=0)
        self.assertTrue(_adds_auto_assist(nested, plain))           # 条件の中にあっても数える


class ConsumableSearchTest(unittest.TestCase):

    def test_candidates_pick_one_food_and_one_potion(self):
        """料理・薬のブロックは負けていない 料理2 × 薬2 の全組を候補にし、どれも組める。"""
        captured = {}

        class Capture(Optimizer):
            def _choose(self, label, current, candidates):
                captured["candidates"] = candidates
                return current

        optimizer = Capture(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                            log=lambda m: None)
        optimizer.optimize_consumables(_current_spec())
        candidates = captured["candidates"]
        self.assertEqual(len(candidates), 4)
        for _, candidate in candidates:     # (手のラベル, spec)
            character = build_character(candidate)
            self.assertEqual(
                sorted(c.category for c in character.consumables), ["food", "potion"],
            )


class AbilityTreeTest(unittest.TestCase):

    def setUp(self):
        self.pattern = TWIN_STRIKER_CRIMSON.ability_pattern
        self.tree = AbilityTree(self.pattern)
        self.current = frozenset(crimson.FIRST_HALF_ABILITIES + crimson.SECOND_HALF_ABILITIES)

    def _builder_accepts(self, selected):
        builder = CharacterBuilder(
            job=JOB, pattern=TWIN_STRIKER_CRIMSON.factor_pattern,
            ability_pattern=self.pattern,
        )
        builder.ability(*ordered_abilities(self.pattern, selected))
        return builder

    def test_current_selection_is_valid(self):
        self.assertTrue(self.tree.is_valid(self.current))
        self._builder_accepts(self.current)

    def test_complete_spends_every_point_and_keeps_the_named_nodes(self):
        named = self.tree.named(self.current)
        completed = self.tree.complete(named, lambda node_id: 0.0)
        self.assertEqual(len(completed), self.tree.budget)
        self.assertTrue(named <= completed)
        self.assertEqual(
            self._builder_accepts(completed).ability_points_spent,
            self.pattern.point_limit,
        )

    def test_every_named_node_can_be_reached_alone(self):
        for node_id in self.tree.named_nodes():
            completed = self.tree.complete({node_id}, lambda n: 0.0)
            self.assertIsNotNone(completed, node_id)
            self.assertIn(node_id, completed)
            self._builder_accepts(completed)

    def test_fill_prefers_valuable_stat_nodes(self):
        """数値ノードの点数で埋め方が変わる（筋力に点数を付ければ筋力が増える）。"""
        named = self.tree.named(self.current)

        def strength_only(node_id):
            ability = self.tree.nodes[node_id].ability
            return 1.0 if getattr(ability, "field", None) == "strength" else 0.0

        def count(selected):
            return sum(
                1 for n in selected
                if getattr(self.tree.nodes[n].ability, "field", None) == "strength"
            )

        plain = self.tree.complete(named, lambda n: 0.0)
        strong = self.tree.complete(named, strength_only)
        self.assertGreaterEqual(count(strong), count(plain))

    def test_merge_takes_the_more_valuable_parent(self):
        """同じ長さの道が2つある合流は、つなぐ順番ではなく数値ノードの点数で道を選ぶ。

        S4 のプリセットの出発点では、炎舞会心は 怒炎狂鋭・一 が先につながった時点で道をつなぐので、
        点数を見ずに耐久力3-2 を通っていた（火焔奥義の下の筋力3-1 の方が強い）。
        """
        from optimizer.presets import START_ABILITIES
        strength, endurance = "crimson_strength_3_1", "crimson_endurance_3_2"
        named = self.tree.named(START_ABILITIES)

        def by_field(weights):
            def value(node_id):
                ability = self.tree.nodes[node_id].ability
                return weights.get(getattr(ability, "field", None), 0.0) * getattr(ability, "amount", 0.0)
            return value

        for weights, chosen, other in (
            ({"strength": 1.0, "endurance": 0.01}, strength, endurance),
            ({"strength": 0.01, "endurance": 1.0}, endurance, strength),
        ):
            completed = self.tree.complete(named, by_field(weights))
            self.assertIn(chosen, completed)
            self.assertNotIn(other, completed)
            self.assertTrue(named <= completed)
            self._builder_accepts(completed)

    def test_forbidden_node_is_routed_around(self):
        """forbidden のノードは使わない。合流の先へは別の道を通り、無ければ None。"""
        named = self.tree.named(self.current)
        for node_id in named:
            completed = self.tree.complete(named - {node_id}, lambda n: 0.0, {node_id})
            if completed is not None:
                self.assertNotIn(node_id, completed)
                self._builder_accepts(completed)

    def test_dependents_are_unreachable_without_the_node(self):
        for node_id in self.tree.named_nodes():
            for dependent in self.tree.dependents(node_id):
                self.assertIsNone(
                    self.tree.complete({dependent}, lambda n: 0.0, {node_id}),
                    (node_id, dependent),
                )
                self.assertIn(dependent, self.tree.descendants(node_id))

    def test_without_reroutes_past_two_named_nodes_on_one_path(self):
        """道に名前付きノードが2つ並んでいても、`without` で1つを外せば道が別の系統へ替わる。

        墜炎ノ舞・弐式へ「クリムゾンインパクト［連撃］→炎舞エリア・迅速」の道を通る形（S4 のプリセットの出発点を、
        炎舞［集中］の道からこちらへ替えたもの）で見る。片方を外すだけの組み直しではもう片方が同じ道を要って何も変わらないが、
        `without` は［連撃］を道にも使わず、同じ長さの炎舞［集中］の道を通る（［集中］は通り道として入る）。
        """
        from optimizer.presets import START_ABILITIES
        combo, haste, focus = (
            "crimson_impact_combo", "crimson_flame_area_haste", "crimson_flame_focus",
        )
        named = self.tree.named(START_ABILITIES) - {focus} | {combo, haste}
        zero = lambda n: 0.0
        self.assertIn(combo, self.tree.complete(named - {combo}, zero))
        self.assertIn(haste, self.tree.complete(named - {haste}, zero))
        lost, nodes = self.tree.without(named, combo, zero)
        self.assertEqual(lost, {haste})
        self.assertNotIn(combo, nodes)
        self.assertNotIn(haste, nodes)
        self.assertIn(focus, nodes)
        self.assertTrue(named - {combo, haste} <= nodes)
        self.assertEqual(len(nodes), self.tree.budget)
        self._builder_accepts(nodes)

    def test_without_matches_complete_when_the_node_is_not_a_passage(self):
        named = self.tree.named(self.current)
        for node_id in named:
            plain = self.tree.complete(named - {node_id}, lambda n: 0.0, {node_id})
            if plain is not None:
                self.assertEqual(self.tree.without(named, node_id, lambda n: 0.0), (set(), plain))

    def test_too_many_named_nodes_do_not_fit(self):
        self.assertIsNone(self.tree.complete(self.tree.named_nodes(), lambda n: 0.0))


class ShadowTest(unittest.TestCase):

    def test_shadow_does_not_change_the_simulation(self):
        """影の評価を足しても、本来の経過（合計ダメージ）は変わらない。"""
        spec = _current_spec()
        plain = _run(build_character(spec), spec).result.total_damage

        character = build_character(spec)
        shadows = {
            "same": character,
            "crit": replace(character, stat=replace(
                character.stat, crit_raw=character.stat.crit_raw + 3000,
            )),
        }
        holder = {}

        def make(base):
            holder["resolver"] = ShadowAttackResolver(base, shadows)
            return holder["resolver"]

        simulator = _run(character, spec, resolver=make)
        resolver = holder["resolver"]
        self.assertEqual(simulator.result.total_damage, plain)
        self.assertAlmostEqual(resolver.base_total, plain, delta=plain * 1e-9)
        # 同じキャラクターの影は本来と一致し、会心を足した影は増える
        self.assertAlmostEqual(resolver.shadow_totals["same"], plain, delta=plain * 1e-9)
        self.assertGreater(resolver.shadow_totals["crit"], plain)

    def test_shadow_counts_every_target_that_was_hit(self):
        """複数の敵でも、影の値は当たった敵ぜんぶの合計で比べる（主対象1体ぶんだと重みが大きく負になる）。"""
        spec = _current_spec()
        deltas = (("crit_raw", 0.0), ("atk", 100.0))
        for conditions in ({"target": "dummies5"}, {"target": "enemy", "count": 4, "rank": "elite"}):
            with self.subTest(conditions):
                several = spec.with_(battle=battle.normalize(conditions))
                for run in (run_shadow_python, run_shadow):
                    base, shadow = run(several, range(1), deltas)
                    self.assertEqual(shadow["crit_raw"], base)     # 変化0の影は基準と一致する（重みは0）
                    self.assertGreater(shadow["atk"], base)
                    self.assertLess(shadow["atk"], base * 1.1)

    def test_field_classification(self):
        spec = _current_spec()
        deltas = {"endurance_gear": 1000, "versatility_raw": 1000, "fast_raw": 1000}
        self.assertEqual(inert_fields(spec, deltas), {"endurance_gear"})
        self.assertEqual(timing_fields(spec, deltas), {"fast_raw"})


class EquipmentSearchTest(unittest.TestCase):

    def test_every_option_validates(self):
        for slot in (EquipmentSlot.WEAPON, EquipmentSlot.HEAD, EquipmentSlot.RING):
            options = piece_options(slot, JOB, LEVELS_270)
            self.assertTrue(options)
            for option in options:
                option.to_equipment().validate(JOB.main_stat, JOB.id)

    def test_levels_follow_the_kind(self):
        """270装備: 虚妄・レイド武器は270、極・匠は260。"""
        for options in options_by_slot(JOB, LEVELS_270).values():
            for option in options:
                self.assertEqual(option.level, LEVELS_270[option.kind])

    def test_profiles_realize_their_series_steps(self):
        weights = {"crit_raw": 1e-5, "fast_raw": 2e-5, "atk_up": 0.5, "strength": 1e-4}
        profiles = allocate_profiles(options_by_slot(JOB, LEVELS_270), JOB, weights)
        self.assertIn((2, 4), profiles)
        for (genmu, kyoshoku), pieces in profiles.items():
            equipment_set(*(p.to_equipment() for p in pieces)).validate(
                JOB.main_stat, JOB.id,
            )
            self.assertEqual(len(pieces), len(EquipmentSlot))
            counts = {"genmu": 0, "kyoshoku": 0}
            for piece in pieces:
                if piece.series:
                    counts[piece.series] += 1
            steps = tuple(
                max(s for s in SERIES_STEPS if counts[name] >= s)
                for name in ("genmu", "kyoshoku")
            )
            self.assertEqual(steps, (genmu, kyoshoku))

    def test_moves_change_one_place_of_one_slot(self):
        """微調整の差し替えは、同じ種別なら1か所だけ違い、虚妄の種別とシリーズは変えない。"""
        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        weights = {"crit_raw": 1e-5, "fast_raw": 3e-5, "mastery_raw": 2e-5, "atk_up": 0.5}
        moves = best_moves(spec.equipment, options_by_slot(JOB, LEVELS_270), JOB, weights)
        self.assertTrue(moves)
        self.assertEqual([m[0] for m in moves], sorted((m[0] for m in moves), reverse=True))
        current = {p.slot: p for p in spec.equipment}
        for gain, slot, piece in moves:
            self.assertGreater(gain, 0)
            before = current[slot]
            if before.kind == "kyomou":
                self.assertEqual((piece.kind, piece.series), (before.kind, before.series))
            if piece.kind == before.kind:
                changed = sum(a != b for a, b in zip(before.sub_stats, piece.sub_stats))
                changed += piece.rare_stat != before.rare_stat
                changed += (piece.gem, piece.gem_grade) != (before.gem, before.gem_grade)
                self.assertEqual(changed, 1, slot)
        pieces = apply_moves(spec.equipment, moves)
        equipment_set(*(p.to_equipment() for p in pieces)).validate(JOB.main_stat, JOB.id)

    def test_allocation_takes_the_best_scoring_option(self):
        """シリーズの無い部位は、重みの点数が最大の選択肢そのものになる。"""
        weights = {"crit_raw": 1e-5, "fast_raw": 2e-5, "atk_up": 0.5, "strength": 1e-4}
        options = options_by_slot(JOB, LEVELS_270)
        pieces = next(iter(allocate_profiles(options, JOB, weights).values()))
        ring = next(p for p in pieces if p.slot == "ring")

        def score(piece):
            return sum(
                weights.get(f, 0.0) * v for f, v in contributions(piece, JOB).items()
            )

        self.assertAlmostEqual(
            score(ring), max(score(o) for o in options[EquipmentSlot.RING]),
        )


class RateModelTest(unittest.TestCase):
    """率の空間の予測（`optimizer/stat_model.py`）。"""

    WEIGHTS = {
        "crit_raw": 1e-5, "fast_raw": 2e-5, "mastery_raw": 1.5e-5, "versatility_raw": 1e-5,
        "atk_up": 0.5, "strength": 1e-4,
    }
    DELTAS = {"crit_raw": 3000, "fast_raw": 3000, "mastery_raw": 3000, "versatility_raw": 3000}

    def setUp(self):
        self.spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        self.model = RateModel(self.spec, self.WEIGHTS, self.DELTAS)

    def test_no_change_predicts_nothing(self):
        self.assertAlmostEqual(self.model.predict({}), 0.0)

    def test_measured_perturbation_is_reproduced(self):
        """重みを測った摂動そのものは、測った伸び（重み×摂動）どおりに予測される（割線）。"""
        for field, delta in self.DELTAS.items():
            self.assertAlmostEqual(
                self.model.predict({field: delta}), self.WEIGHTS[field] * delta, places=9,
            )

    def test_substats_have_diminishing_returns(self):
        """同じ量を2回足した伸びは、1回目の2倍より小さい。1次のフィールドはちょうど2倍。"""
        for field in self.DELTAS:
            once = self.model.predict({field: 3000})
            self.assertLess(self.model.predict({field: 6000}), 2 * once)
        self.assertAlmostEqual(
            self.model.predict({"strength": 200}), 2 * self.model.predict({"strength": 100}),
        )

    def test_allocations_are_valid_sets(self):
        """列挙した一式はどれも検証を通り、予測の高い順に並ぶ（選択肢を絞って速くしてある）。"""
        options = options_by_slot(JOB, LEVELS_270)
        current = {p.slot: p for p in self.spec.equipment}
        small = {}
        for slot, option_list in options.items():
            small[slot] = option_list[::40] + [
                replace(current[slot.value], series=None)
                if current[slot.value].series is None else current[slot.value]
            ]
        plans = allocations(self.spec, small, JOB, self.model, top=4)
        self.assertTrue(plans)
        gains = [gain for gain, _ in plans]
        self.assertEqual(gains, sorted(gains, reverse=True))
        for _, pieces in plans:
            self.assertEqual(len(pieces), len(EquipmentSlot))
            equipment_set(*(p.to_equipment() for p in pieces)).validate(
                JOB.main_stat, JOB.id,
            )


    def test_allocations_split_into_parts_match_one_pass(self):
        """部位を足す段を担当に分けて回しても（ワーカーで回すときの形）、1つで回したときと
        同じ一式が同じ順で出る。ビームとセット効果の段ごとの枠が効くように BEAM を小さくする。"""
        from unittest import mock
        from optimizer import stat_model
        options = options_by_slot(JOB, LEVELS_270)
        small = {slot: option_list[::12] for slot, option_list in options.items()}

        def in_process(fn, arguments):
            return [fn(*args) for args in arguments]

        for beam in (40, 400):
            with mock.patch.object(stat_model, "BEAM", beam), \
                    mock.patch.object(stat_model, "PARALLEL_MIN_WORK", 0):
                one = allocations(self.spec, small, JOB, self.model)
                for chunks in (2, 3, 5):
                    with self.subTest(beam=beam, chunks=chunks):
                        self.assertEqual(
                            allocations(
                                self.spec, small, JOB, self.model, map=in_process, chunks=chunks,
                            ),
                            one,
                        )


class RotationSearchTest(unittest.TestCase):

    def test_default_rotation_is_the_scenario_rotation(self):
        """出発点のローテーションはシナリオの標準ローテーションそのもの。"""
        spec = _current_spec()
        self.assertEqual(spec.rotation_script, crimson.ROTATION)
        self.assertEqual(spec.with_(rotation=None).rotation_script, crimson.ROTATION)
        simulator = Simulator(build_character(spec), seed=0, expected_damage=True)
        crimson.setup(simulator)
        simulator.execute_action(build_rotation(spec))
        simulator.run(until=60, from_first_hit=True)
        self.assertEqual(
            simulator.result.total_damage,
            crimson.SCENARIO.run(seed=0, expected_damage=True).result.total_damage,
        )

    def _neighbors(self):
        # 装備していないマスタリースキルに触れる手は、最適化と同じく候補から外す
        tpl = TWIN_STRIKER_CRIMSON
        unequipped = set(tpl.mastery_skills) - set(_current_spec().skills)
        moves = [
            m for m in tpl.rotation_moves
            if not any(uses_any(step, unequipped, tpl.rotation_step_skills) for step in m)
        ]
        targets = [t for t in tpl.rotation_wait_targets if t not in unequipped]
        return rotation_neighbors(crimson.ROTATION, moves, targets)

    def test_neighbors_are_distinct_valid_scripts(self):
        """近傍は重複せず、元のものを含まず、周回に押す手順を持ち、境目が範囲内。"""
        neighbors = self._neighbors()
        self.assertTrue(neighbors)
        self.assertEqual(len(neighbors), len(set(neighbors)))
        self.assertNotIn(crimson.ROTATION, neighbors)
        for script in neighbors:
            self.assertTrue(0 <= script.loop_from < len(script.steps))
            self.assertTrue(any(step[0] in ("press", "use") for step in script.cycle))
            for step in script.steps:
                if step[0] == "wait":
                    self.assertGreaterEqual(step[2], 0.0)

    def test_neighbors_keep_the_opening_when_inserting_into_the_cycle(self):
        """周回の中への挿入は開幕を変えない（境目の位置が挿入ぶんずれない）。"""
        for script in self._neighbors():
            if len(script.steps) > len(crimson.ROTATION.steps) and (
                script.opening == crimson.ROTATION.opening
            ):
                self.assertEqual(script.loop_from, crimson.ROTATION.loop_from)

    def test_every_neighbor_runs(self):
        """どの近傍もローテーションに組めて、戦闘が1分で終わる（数本だけ実際に回す）。"""
        spec = _current_spec()
        neighbors = self._neighbors()
        for script in neighbors:
            build_rotation(spec.with_(rotation=script))    # 組めない手順なら落ちる
        for script in neighbors[::max(1, len(neighbors) // 5)]:
            totals = run_seeds(spec.with_(rotation=script), (0,))
            self.assertGreater(totals[0], 0)

    def test_scripts_are_hashable_and_picklable(self):
        """候補はプロセスをまたいで送り、キャッシュのキーにする。"""
        import pickle

        spec = _current_spec().with_(rotation=self._neighbors()[0])
        self.assertEqual(pickle.loads(pickle.dumps(spec)), spec)
        self.assertEqual(hash(pickle.loads(pickle.dumps(spec))), hash(spec))

    def test_labels_survive_an_unrelated_change(self):
        """手のラベルは位置の番号ではなく前後の並びで決まるので、離れた場所を変えても
        同じ変更には同じラベルが付く（手の記憶が前の周回の測定を引き継げる前提）。"""
        tpl = TWIN_STRIKER_CRIMSON
        before = crimson.ROTATION
        # 最後の手順を消す（開幕の近くの変更には影響しない）
        after = replace(before, steps=before.steps[:-1])
        def labels(script):
            return {
                key: candidate for key, candidate in labeled_rotation_neighbors(
                    script, tpl.rotation_moves, tpl.rotation_wait_targets,
                )
            }
        old, new = labels(before), labels(after)
        # 開幕の2手目を消す手は、どちらでも同じラベル・同じ開幕になる
        removal = next(k for k in old if k[0] == "remove" and k[2] == before.steps[0:3])
        self.assertIn(removal, new)
        self.assertEqual(old[removal].opening, new[removal].opening)
        # ラベルは一意
        for script in (before, after):
            keys = [k for k, _ in labeled_rotation_neighbors(
                script, tpl.rotation_moves, tpl.rotation_wait_targets)]
            self.assertEqual(len(keys), len(set(keys)))

    def test_unknown_block_is_rejected(self):
        with self.assertRaises(ValueError):
            Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                      log=lambda m: None, blocks=("rotation", "nope"))


class BasicCancelMoveTest(unittest.TestCase):
    """通常攻撃キャンセルの手は、通常攻撃の使用に効果のあるビルド（ステータスハーモニー）でだけ試す。"""

    def _has_basic_cancel(self, spec):
        optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None, log=lambda m: None)
        neighbors = optimizer._rotation_neighbors(spec.rotation_script, spec)
        return any(key[0] == "insert" and any(step[0] == "basic_cancel" for step in key[2]) for key in neighbors)

    def test_only_with_stat_symphony(self):
        from scenarios import twin_striker_crimson_320_purple
        self.assertFalse(self._has_basic_cancel(PRESETS["s4_twin_striker_crimson_320_3min"].start))
        symphony = twin_striker_crimson_320_purple._spec()
        self.assertTrue(self._has_basic_cancel(symphony))


class MasterySwapTest(unittest.TestCase):
    """マスタリースキルの差し替え（`Optimizer.mastery_swaps`）。"""

    def setUp(self):
        self.optimizer = Optimizer(
            PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None, log=lambda m: None,
        )
        self.spec = _current_spec()
        self.swaps = self.optimizer.mastery_swaps(self.spec)
        self.tpl = TWIN_STRIKER_CRIMSON

    def test_every_swap_keeps_four_mastery_skills_and_never_touches_the_removed_one(self):
        self.assertTrue(self.swaps)
        for (_, removed, added, _, *_), spec in self.swaps:
            mastery = [n for n in spec.skills if n in self.tpl.mastery_skills]
            self.assertEqual(len(mastery), 4)
            self.assertIn(added, mastery)
            self.assertNotIn(removed, mastery)
            for step in spec.rotation_script.steps:
                self.assertFalse(uses_any(step, {removed}, self.tpl.rotation_step_skills), step)

    def test_every_added_skill_is_tried_in_place_of_every_equipped_one(self):
        equipped = [n for n in self.spec.skills if n in self.tpl.mastery_skills]
        pairs = {(key[1], key[2]) for key, _ in self.swaps}
        for removed in equipped:
            for added in set(self.tpl.mastery_skills) - set(equipped):
                self.assertIn((removed, added), pairs)

    def test_swaps_run(self):
        """差し替えた案はどれも組めて、数本は実際に戦闘が終わる。"""
        for _, spec in self.swaps:
            build_rotation(spec)
        for _, spec in self.swaps[::max(1, len(self.swaps) // 6)]:
            self.assertGreater(run_seeds(spec, (0,))[0], 0)

    def test_rotation_neighbors_only_touch_equipped_skills(self):
        _, spec = next(s for s in self.swaps if s[0][2] == "wrath_axe")
        unequipped = self.optimizer._unequipped(spec)
        self.assertNotIn("wrath_axe", unequipped)
        for script in self.optimizer._rotation_neighbors(spec.rotation_script, spec).values():
            for step in script.steps:
                self.assertFalse(uses_any(step, unequipped, self.tpl.rotation_step_skills), step)


    def test_waits_on_the_removed_skill_are_retargeted(self):
        """外したスキルを待っていた「待つ」は、差し替えた後に待てるスキルへ付け替えた案も作られる。"""
        waits = [step for step in self.spec.rotation_script.steps
                 if step[0] == "wait" and step[1] == "lava_impact"]
        self.assertTrue(waits)
        retargeted = {
            step[1]
            for key, spec in self.swaps if key[1] == "lava_impact" and key[2] == "burning_gear"
            for step in spec.rotation_script.steps if step[0] == "wait"
        }
        self.assertIn("burning_cross", retargeted)
        self.assertNotIn("lava_impact", retargeted)


class MasteryRetuneTest(unittest.TestCase):
    """差し替えた直後は悪くても、詰め直すと良くなる組を選ぶ（`Optimizer.optimize_mastery`）。"""

    def test_swap_that_wins_only_after_retuning_is_chosen(self):
        optimizer = Optimizer(
            PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None, log=lambda m: None,
            rotation_method="standard",
        )
        spec = _current_spec()

        def tuned(s, level):
            return s.with_(stat_offsets=(("retuned", level),))

        def level(s):
            return dict(s.stat_offsets).get("retuned", 0)

        def score(s):
            gear = "burning_gear" in s.skills and "lava_impact" not in s.skills
            if s.skills == spec.skills:
                return 100 + level(s)
            if level(s) == 0:
                return 40 if gear else 50   # 差し替えた直後はギアの方が悪い
            if level(s) == 1:
                return 80 if gear else 60
            return 110 if gear else 90

        class Evaluator(_StubEvaluator):
            def __init__(self):
                super().__init__({})

            def _estimate(self, s):
                values = tuple(score(s) + noise for noise in range(self.RUNS))
                return Estimate(sum(values) / self.RUNS, 2.0, self.RUNS, values)

            def ensure(self, specs, runs):
                pass

        optimizer.evaluator = Evaluator()
        optimizer._retune = lambda s, label, light=False: tuned(s, 1 if light else 2)
        chosen = optimizer.optimize_mastery(spec)
        self.assertIn("burning_gear", chosen.skills)
        self.assertNotIn("lava_impact", chosen.skills)
        self.assertEqual(level(chosen), 2)

        # 乗り換えた後は、戻す組（ギア→ラーヴァ）を詰め直さない（逆向きの差を覚えている）
        retuned = []
        optimizer._retune = lambda s, label, light=False: retuned.append(s) or tuned(s, 1 if light else 2)
        optimizer.optimize_mastery(chosen)
        self.assertFalse(any(
            "lava_impact" in s.skills and "burning_gear" not in s.skills
            and set(s.skills) - {"lava_impact"} == set(chosen.skills) - {"burning_gear"}
            for s in retuned
        ))


class MasteryMemoryTest(unittest.TestCase):
    """マスタリースキルの組の記憶と、詰め終わった今のビルドを詰め直さないこと（`optimize_mastery`）。"""

    def _setup(self, after_retune, current_retune_gain=0):
        optimizer = Optimizer(
            PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None, log=lambda m: None,
            rotation_method="standard",
        )
        spec = _current_spec()

        def level(s):
            return dict(s.stat_offsets).get("retuned", 0)

        def score(s):
            if s.skills == spec.skills:
                return 100 + (current_retune_gain if level(s) == 2 else 0)
            return {0: 50, 1: 60}.get(level(s), after_retune)

        class Evaluator(_StubEvaluator):
            def __init__(self):
                super().__init__({})

            def _estimate(self, s):
                values = tuple(score(s) + noise for noise in range(self.RUNS))
                return Estimate(sum(values) / self.RUNS, 2.0, self.RUNS, values)

            def ensure(self, specs, runs):
                pass

        calls = []

        def retune(s, label, light=False):
            calls.append((s, light))
            return s.with_(stat_offsets=(("retuned", 1 if light else 2),))

        optimizer.evaluator = Evaluator()
        optimizer._retune = retune
        return optimizer, spec, calls

    def test_clearly_worse_pairs_are_skipped_in_the_next_round(self):
        optimizer, spec, calls = self._setup(after_retune=90)
        self.assertEqual(optimizer.optimize_mastery(spec), spec.with_(stat_offsets=(("retuned", 2),)))
        # 軽く詰め直した結果が seed ごとにすべて同じ組は1つだけ本格的に詰め直す（＋今のビルド）
        self.assertEqual(sum(1 for _, light in calls if not light), 2)
        calls.clear()
        raced = len(optimizer.evaluator.raced)
        # 同じ文脈・同じ値なら、どの組も前に明らかに悪かったのでブロックごと省く
        self.assertEqual(optimizer.optimize_mastery(spec), spec)
        self.assertEqual(calls, [])
        self.assertEqual(len(optimizer.evaluator.raced), raced)
        # 記憶で飛ばした組は確認の周回の理由に数えない
        self.assertEqual(optimizer.skipped, 0)

    def test_memory_survives_the_retune_of_the_current_build(self):
        """詰め直しで今のビルドが大きく伸びても、次の周（詰め直したビルドから始まる）で記憶を使う。"""
        optimizer, spec, calls = self._setup(after_retune=90, current_retune_gain=10)
        chosen = optimizer.optimize_mastery(spec)
        self.assertEqual(chosen, spec.with_(stat_offsets=(("retuned", 2),)))
        calls.clear()
        self.assertEqual(optimizer.optimize_mastery(chosen), chosen)
        self.assertEqual(calls, [])

    def test_memory_is_not_used_when_the_context_changes(self):
        optimizer, spec, calls = self._setup(after_retune=90)
        optimizer.optimize_mastery(spec)
        calls.clear()
        other = spec.with_(skills=tuple(reversed(spec.imagines)) + spec.skills[len(spec.imagines):])
        optimizer.optimize_mastery(other)
        self.assertTrue(calls)

    def test_close_pairs_are_measured_again(self):
        """詰め直した後の差が明らかに悪いとまでは言えない組は、次の周も測り直す。"""
        optimizer, spec, calls = self._setup(after_retune=99.9)
        optimizer.optimize_mastery(spec)
        calls.clear()
        optimizer.optimize_mastery(spec)
        self.assertTrue(calls)

    def test_tuned_build_is_not_retuned(self):
        optimizer, spec, calls = self._setup(after_retune=90)
        optimizer._tuned = spec
        optimizer.optimize_mastery(spec)
        self.assertNotIn((spec, False), calls)
        self.assertTrue(any(not light for _, light in calls))


class SteepRotationTest(unittest.TestCase):
    """`optimize_rotation(steep=...)` は、手数を使い切っても大きく登っているあいだは続ける。"""

    def test_climbing_continues_while_each_move_gains_enough(self):
        optimizer = Optimizer(
            PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None, log=lambda m: None,
        )
        gains = iter([0.05, 0.04, 0.03, 0.02, 0.005, 0.02, 0.02])
        calls = []

        def choose(label, current, candidates, stages=None, keep=None):
            calls.append(label)
            optimizer.history.append((label, next(gains), 0.001))
            return current.with_(stat_offsets=(("step", len(calls)),))

        optimizer._seed_rotation = lambda s: s
        optimizer._rotation_neighbors = lambda script, spec=None: {}
        optimizer._choose = choose
        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        optimizer.optimize_rotation(spec, max_iterations=3, prune=False, steep=0.01, steep_cap=8)
        # 3手（5%・4%・3%）の後、3%・2% は1%以上なので続け、0.5% の後で止まる
        self.assertEqual(len(calls), 5)
        calls.clear()
        optimizer.history.clear()
        gains = iter([0.05, 0.04, 0.03, 0.02])
        optimizer.optimize_rotation(spec, max_iterations=3, prune=False)
        self.assertEqual(len(calls), 3)


class DeadWeightTest(unittest.TestCase):
    """効いていないアビリティ・映痕の判定（`optimizer/dead_weight.py`）。"""

    def test_abilities_and_imprints_for_an_unequipped_skill_are_dead(self):
        from optimizer.dead_weight import dead_weight
        from optimizer.evaluator import Evaluator

        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        spec = preset.start
        self.assertNotIn("lava_impact", spec.skills)
        imprints = list(spec.imprints)
        index = next(i for i, text in enumerate(imprints) if text.startswith("ts_flame_spin"))
        imprints[index] = "ts_lava_impact:0.1"
        spec = spec.with_(imprints=tuple(imprints))
        optimizer = Optimizer(preset, evaluator=None, log=lambda m: None)
        named = optimizer.tree.named(spec.abilities)
        self.assertIn("crimson_falling_flame_dance_first", named)
        self.assertIn("crimson_eruption", named)
        with Evaluator(workers=1) as evaluator:
            dead, dead_imprints = dead_weight(
                evaluator, spec, {"crimson_falling_flame_dance_first", "crimson_eruption"},
            )
        # ラーヴァを装備していなければクリムゾンインパクトは出ないので、墜炎ノ舞・初式は効かない
        self.assertEqual(dead, {"crimson_falling_flame_dance_first"})
        self.assertEqual(dead_imprints, ["ts_lava_impact:0.1"])


class _StubEvaluator:
    """候補ごとに決めた値を返すだけの評価（レースの中身は見ない）。

    seed ごとの揺れはどの候補にも同じ量が乗る（＝差の標準誤差は0）ので、
    手の記憶が「明らかに悪い」と判定する境目をそのまま試せる。
    手数を差し引く目的（既定の手法 `concise`）は持たないので、手法は `standard` で使う。
    """

    RUNS = 8

    def __init__(self, scores):
        self.scores = scores
        self.raced = []
        self.simulations = 0

    def _estimate(self, spec):
        score = self.scores[spec]
        values = tuple(score + noise for noise in range(self.RUNS))
        return Estimate(sum(values) / self.RUNS, 2.0, self.RUNS, values)

    def estimate(self, spec, runs):
        return self._estimate(spec)

    def race(self, candidates, stages, keep=None, measured=None):
        self.raced.append(list(candidates))
        estimates = {spec: self._estimate(spec) for spec in candidates}
        if measured is not None:
            measured.update(estimates)
        return sorted(estimates.items(), key=lambda item: -item[1].mean)


class RotationPruneTest(unittest.TestCase):
    """結果を変えない手は取り除かれ、取り除いた後も seed ごとの合計は変わらない。"""

    def test_idle_step_is_removed(self):
        from optimizer.evaluator import Evaluator

        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        script = spec.rotation_script
        # 開幕のイグニッションの直後に、リキャスト中で必ず空振りする「即押し」を足す
        index = script.steps.index(("use", "ignition")) + 1
        padded = spec.with_(rotation=script.replace_steps(
            script.steps[:index] + (("use", "ignition"),) + script.steps[index:],
            script.loop_from + (1 if index <= script.loop_from else 0),
        ))
        with Evaluator(workers=1) as evaluator:
            optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=evaluator,
                                  log=lambda m: None)
            pruned = optimizer.prune_rotation(padded, runs=2)
            # 足した空振りの即押しは抜ける（開幕のイグニッションが1つに戻る）
            opening = pruned.rotation_script.steps[:pruned.rotation_script.loop_from]
            self.assertEqual(opening.count(("use", "ignition")), 1)
            # 抜くと良くなる手も一緒に抜けることがあるので、一致ではなく「悪くならない」を見る
            for after, before in zip(evaluator.estimate(pruned, 2).values,
                                     evaluator.estimate(padded, 2).values):
                self.assertGreaterEqual(after, before * (1 - 1e-9))


class _StepValueEvaluator:
    """手ごとの効き（合計への割合）を決め打ちにした評価器。seed ごとの揺れは全候補で共通。"""

    def __init__(self, effects):
        self.effects = effects

    def ensure(self, specs, runs):
        pass

    def estimate(self, spec, runs):
        value = 1 + sum(self.effects.get(step, 0.0) for step in spec.rotation_script.steps)
        values = tuple(value * (1 + 0.03 * ((seed * 7) % 5 - 2)) for seed in range(runs))
        mean = sum(values) / runs
        stdev = (sum((v - mean) ** 2 for v in values) / (runs - 1)) ** 0.5
        return Estimate(mean=mean, stdev=stdev, runs=runs, values=values)


class RotationPruneMarginTest(unittest.TestCase):
    """わずかしか効かない手は取り除かれ、`PRUNE_MARGIN` を超えて効く手は残る。
    1手ずつは小さな損でも、取り除く前からの合計の損は `PRUNE_MARGIN` に収まる。"""

    def test_negligible_steps_are_removed_but_useful_ones_kept(self):
        from optimizer.optimizer import PRUNE_MARGIN

        tiny = PRUNE_MARGIN * 0.4
        effects = {
            ("press", "blazing_swing"): tiny,     # 3つ置く。全部抜くと合計の損が上限を超える
            ("press", "blaze_axe"): PRUNE_MARGIN * 3,
        }
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        steps = (
            ("press", "blazing_swing"), ("press", "blaze_axe"), ("press", "blazing_swing"),
            ("press", "burning_rush"), ("press", "blazing_swing"),
        )
        spec = preset.start.with_(rotation=preset.start.rotation_script.replace_steps(steps, 2))
        optimizer = Optimizer(preset, evaluator=_StepValueEvaluator(effects), log=lambda m: None)

        script = optimizer.prune_rotation(spec, runs=16).rotation_script
        pruned = script.steps

        self.assertIn(("press", "blaze_axe"), pruned)
        self.assertNotIn(("press", "burning_rush"), pruned)   # 効き0の手は抜ける
        self.assertTrue(script.cycle, "周回を空にしない")
        swings = pruned.count(("press", "blazing_swing"))
        self.assertEqual(swings, 1, f"合計の損を上限に収めつつ、抜ける分だけ抜く: {pruned}")

    def test_gain_of_one_removal_does_not_hide_the_loss_of_another(self):
        """抜くと良くなる手を抜いても、その得で別の手の（許容を超える）損を帳消しにしない。"""
        from optimizer.optimizer import PRUNE_MARGIN

        effects = {
            ("press", "blaze_axe"): -PRUNE_MARGIN * 10,     # 抜くと良くなる
            ("press", "blazing_swing"): PRUNE_MARGIN * 2,   # 抜くと許容を超えて悪くなる
        }
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        steps = (
            ("press", "blaze_axe"), ("press", "blazing_swing"),
            ("press", "burning_rush"), ("press", "burning_cross"),
        )
        spec = preset.start.with_(rotation=preset.start.rotation_script.replace_steps(steps, 2))
        optimizer = Optimizer(preset, evaluator=_StepValueEvaluator(effects), log=lambda m: None)

        pruned = optimizer.prune_rotation(spec, runs=16).rotation_script.steps

        self.assertNotIn(("press", "blaze_axe"), pruned)
        self.assertIn(("press", "blazing_swing"), pruned)


class RotationPruneConditionTest(unittest.TestCase):
    """手順は要るが条件が効いていない `if` は条件だけ外れ、効いている条件は残る。"""

    def test_negligible_condition_is_unwrapped(self):
        from optimizer.optimizer import PRUNE_MARGIN

        always = ("resource_pct", "hp", ">=", 0.0)
        idle_guard = ("if", always, ("press", "blaze_axe"))
        useful_guard = ("if", always, ("press", "burning_cross"))
        effects = {
            idle_guard: PRUNE_MARGIN * 3, ("press", "blaze_axe"): PRUNE_MARGIN * 3,   # 条件の有無で同じ
            useful_guard: PRUNE_MARGIN * 3,                                            # 条件を外すと損
            ("press", "burning_rush"): PRUNE_MARGIN * 3,
        }
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        steps = (("press", "burning_rush"), idle_guard, useful_guard, ("press", "burning_rush"))
        spec = preset.start.with_(rotation=preset.start.rotation_script.replace_steps(steps, 1))
        optimizer = Optimizer(preset, evaluator=_StepValueEvaluator(effects), log=lambda m: None)

        pruned = optimizer.prune_rotation(spec, runs=16).rotation_script.steps

        self.assertIn(("press", "blaze_axe"), pruned)
        self.assertNotIn(idle_guard, pruned)
        self.assertIn(useful_guard, pruned)


class DeadRotationStepTest(unittest.TestCase):
    """一度も出ない押す/即押しの手（リキャスト中の2回目のイグニッションなど）は、差に関係なく抜かれる。"""

    STEPS = (("use", "ignition"), ("use", "ignition"), ("press", "burning_rush"))

    def _spec(self):
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        return preset, preset.start.with_(
            rotation=preset.start.rotation_script.replace_steps(self.STEPS, 2),
        )

    def test_probe_finds_the_step_that_never_fires(self):
        from scenarios.rotation_script import probe_steps

        _, spec = self._spec()
        with probe_steps() as fired:
            run_seeds(spec, range(2))
        self.assertIn(0, fired)
        self.assertNotIn(1, fired, "リキャスト中の2回目のイグニッションが出たことになっている")
        self.assertIn(2, fired)

    def test_dead_step_is_removed_even_if_removing_it_looks_harmful(self):
        from optimizer.optimizer import PRUNE_MARGIN

        preset, spec = self._spec()
        # 評価器の上では、イグニッションの手を抜くと大きく損をする（統計の判定では抜けない）
        effects = {("use", "ignition"): PRUNE_MARGIN * 20}
        optimizer = Optimizer(preset, evaluator=_StepValueEvaluator(effects), log=lambda m: None)

        pruned = optimizer.prune_rotation(spec, runs=16, probe_runs=2).rotation_script.steps

        self.assertEqual(pruned.count(("use", "ignition")), 1)
        self.assertIn(("press", "burning_rush"), pruned)

    def test_dead_press_is_removed(self):
        """一度も出ない「押す」は抜く（出ないなら待たずに飛ばすので、待ちとしても働かない）。"""
        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        steps = (("use", "ignition"), ("press", "burning_cross"), ("press", "burning_rush"))
        spec = preset.start.with_(rotation=preset.start.rotation_script.replace_steps(steps, 2))
        optimizer = Optimizer(preset, evaluator=_StepValueEvaluator({}), log=lambda m: None)
        optimizer._dead_steps = lambda spec, runs: [1]

        fixed = optimizer.replace_dead_steps(spec, probe_runs=2).rotation_script

        self.assertEqual(fixed.steps, (("use", "ignition"), ("press", "burning_rush")))
        self.assertEqual(fixed.loop_from, 1)

    def test_fixed_dead_step_is_not_put_back_by_the_neighbors(self):
        """直した手を同じ前後の間へ戻す近傍は作らない（周の終わりに抜いた手を次の周でまた足さない）。"""
        preset, spec = self._spec()
        optimizer = Optimizer(preset, evaluator=_StepValueEvaluator({}), log=lambda m: None)
        before = set(optimizer._rotation_neighbors(spec.rotation_script.replace_steps(
            (("use", "ignition"), ("press", "burning_rush")), 1)).values())

        fixed = optimizer.replace_dead_steps(spec, probe_runs=2).rotation_script
        after = set(optimizer._rotation_neighbors(fixed).values())

        restored = fixed.replace_steps(
            (("use", "ignition"), ("use", "ignition"), ("press", "burning_rush")), fixed.loop_from + 1,
        )
        self.assertIn(restored.steps, {s.steps for s in before}, "直す前は近傍に入っていた")
        self.assertNotIn(restored.steps, {s.steps for s in after})
        self.assertTrue(after, "ほかの近傍は残る")
        # 今の手順にすでにある並びは、近傍を除く理由にしない
        self.assertTrue(optimizer._rotation_neighbors(spec.rotation_script))


class RotationPoolTest(unittest.TestCase):
    """ローテーションの出発点は、手持ちのローテーションのうち有意に良いものに選び直される。"""

    def test_better_rotation_in_the_pool_is_adopted(self):
        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        script = spec.rotation_script
        better = script.replace_steps(script.steps + (("imagines",),))
        worse = script.replace_steps(script.steps + (("press", "blaze_axe"),))
        scores = {
            spec: 1000.0, spec.with_(rotation=better): 1100.0, spec.with_(rotation=worse): 900.0,
        }
        evaluator = _StubEvaluator(scores)
        optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=evaluator,
                              log=lambda m: None, rotation_pool=(better, worse, script),
                              rotation_method="standard")
        self.assertEqual(optimizer._seed_rotation(spec).rotation_script, better)
        # 手持ちが今のものだけなら測らない
        optimizer.rotation_pool = [script]
        self.assertIs(optimizer._seed_rotation(spec), spec)

    def test_adopted_rotation_is_remembered(self):
        optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                              log=lambda m: None)
        script = PRESETS["s4_twin_striker_crimson_320_3min"].start.rotation_script
        optimizer._remember_rotation(script)
        optimizer._remember_rotation(script)
        self.assertEqual(optimizer.rotation_pool, [script])


class MoveMemoryTest(unittest.TestCase):
    """手の記憶: 前に明らかに悪かった手は測らず、確認の周回では全件を測る。"""

    def _optimizer(self, scores):
        evaluator = _StubEvaluator(scores)
        optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=evaluator,
                              log=lambda m: None, rotation_method="standard")
        return optimizer, evaluator

    def test_clearly_worse_moves_are_skipped_until_verification(self):
        current, bad, close = "current", "bad", "close"
        optimizer, evaluator = self._optimizer({current: 1000.0, bad: 900.0, close: 999.0})
        candidates = [(("bad",), bad), (("close",), close)]

        optimizer._choose("test", current, candidates)
        self.assertEqual(set(evaluator.raced[-1]), {current, bad, close})

        # 2回目: 10%悪かった手は飛ばし、SKIP_MARGIN より小さい差（0.1%）しか悪くなかった手は測り直す
        optimizer._choose("test", current, candidates)
        self.assertEqual(set(evaluator.raced[-1]), {current, close})
        self.assertEqual(optimizer.skipped, 1)

        # 確認の周回では全件
        optimizer.filtering = False
        optimizer._choose("test", current, candidates)
        self.assertEqual(set(evaluator.raced[-1]), {current, bad, close})

    def test_unlabeled_candidates_are_always_measured(self):
        current, bad = "current", "bad"
        optimizer, evaluator = self._optimizer({current: 1000.0, bad: 500.0})
        optimizer._choose("test", current, [bad])
        optimizer._choose("test", current, [bad])
        self.assertEqual(set(evaluator.raced[-1]), {current, bad})

    def test_verification_round_runs_even_at_the_round_limit(self):
        """記憶で手を飛ばした周で変化が無くなったら、周回の上限に達していても
        全件の確認の周回を1回回してから終える。"""
        seen = []

        class Recording(Optimizer):
            def _block(self, spec):
                seen.append(self.filtering)
                if self.filtering:
                    self.skipped += 1      # 記憶で何かを飛ばした
                return spec

            optimize_consumables = _block

        optimizer = Recording(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=_StubEvaluator({}),
                              log=lambda m: None, blocks=("consumables",), max_rounds=1)
        optimizer.run()
        self.assertEqual(seen, [True, False])

    def test_a_labeled_move_can_be_reapplied_after_another_change(self):
        """良い手をまとめて採用するとき（`combine=True`）、ラベルで引いた手は別の場所を
        変えた後の手順の列にも同じ変更として当たる。"""
        tpl = TWIN_STRIKER_CRIMSON
        optimizer = Optimizer(PRESETS["s4_twin_striker_crimson_320_3min"], evaluator=None,
                              log=lambda m: None, combine=True)
        script = crimson.ROTATION
        neighbors = labeled_rotation_neighbors(
            script, tpl.rotation_moves, tpl.rotation_wait_targets)
        # 開幕の先頭の手を消す手と、周回の最後の手を消す手（離れているので独立）
        first = next(k for k, _ in neighbors if k[0] == "remove" and k[1] == "opening")
        last = [k for k, _ in neighbors if k[0] == "remove" and k[1] == "cycle"][-1]
        both = optimizer._apply_rotation_moves(script, (first, last))
        self.assertIsNotNone(both)
        self.assertEqual(len(both.steps), len(script.steps) - 2)
        self.assertEqual(both, optimizer._apply_rotation_moves(script, (last, first)))

    def test_t_threshold_is_wider_with_fewer_runs(self):
        """少ない本数では標準誤差の推定がぶれるので、足切りの幅を広げる。"""
        self.assertGreater(t_threshold(2.0, 8), t_threshold(2.0, 32))
        self.assertGreater(t_threshold(2.0, 32), t_threshold(2.0, 128))
        self.assertAlmostEqual(t_threshold(2.0, 10_000), 2.0, places=2)
        # 自由度7・片側97.7%の t 分布の値
        self.assertAlmostEqual(t_threshold(2.0, 8), 2.43, places=2)


class SpecHashTest(unittest.TestCase):

    def test_remembered_hash_stays_in_the_process(self):
        """覚えたハッシュは、変えたビルドにも pickle にも付いて行かない（文字列のハッシュはプロセスごとに違う）。"""
        import pickle

        spec = PRESETS["s4_twin_striker_crimson_320_3min"].start
        hash(spec)
        self.assertNotIn("_hash", spec.with_(consumables=()).__dict__)
        loaded = pickle.loads(pickle.dumps(spec))
        self.assertNotIn("_hash", loaded.__dict__)
        self.assertEqual((loaded, hash(loaded)), (spec, hash(spec)))


if __name__ == "__main__":
    unittest.main()


class RotationPoolFileTest(unittest.TestCase):
    """ローテーションのファイル（`optimizer/rotation_pool.py`）の読み書き。"""

    def test_round_trip_and_limit(self):
        import tempfile
        from pathlib import Path
        from optimizer.rotation_pool import load_pool, save_pool

        script = PRESETS["s4_twin_striker_crimson_320_3min"].start.rotation_script
        variants = [
            script.replace_steps(script.steps + (("wait", "ignition", i),)) for i in range(5)
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pool.json"
            self.assertEqual(load_pool(path), [])
            save_pool(path, variants[:3])
            self.assertEqual(load_pool(path), variants[:3])
            # 重複は後ろへ寄せ、上限を超えたら古いものから捨てる
            merged = save_pool(path, [variants[0], variants[3], variants[4]], limit=4)
            self.assertEqual(merged, [variants[2], variants[0], variants[3], variants[4]])
            self.assertEqual(load_pool(path), merged)


class ObjectiveTest(unittest.TestCase):
    """最適化の目的（`optimizer/objective.py`）。"""

    def _evaluator(self, values):
        from optimizer.evaluator import Evaluator
        evaluator = Evaluator(workers=1)
        for spec, totals in values.items():
            evaluator._cache[spec] = dict(enumerate(totals))
        return evaluator

    def test_tail_transform_averages_to_the_tail_mean(self):
        """seed ごとの値に直したものの平均は、下位の平均にちょうど一致する。平均の目的は値を変えない。"""
        import random
        import statistics
        from optimizer.objective import MEAN, tail, tail_mean
        rng = random.Random(0)
        values = [rng.gauss(100, 5) for _ in range(64)]
        for fraction in (0.1, 0.2, 0.05):
            self.assertAlmostEqual(
                statistics.mean(tail(fraction).transform(values)), tail_mean(values, fraction),
            )
        self.assertEqual(MEAN.transform(values), tuple(values))

    def test_tail_race_prefers_the_smaller_downside_with_the_same_mean(self):
        """平均が同じなら下振れの小さい方が勝ち、平均が明らかに低い候補は下振れが小さくても落ちる。"""
        from optimizer.objective import tail
        runs = 64
        spread = [(-1) ** i * (10 if i % 8 == 0 else 1) for i in range(runs)]
        values = {
            "current": [1000 + d for d in spread],
            "steady": [1000 + d / 10 for d in spread],           # 平均は同じ・下振れが小さい
            "low": [900 + d / 100 for d in spread],              # 下振れは最も小さいが平均が10%低い
        }
        evaluator = self._evaluator(values)
        ranked = evaluator.race(
            list(values), stages=(runs,), keep=(), objective=tail(), baseline="current",
        )
        self.assertEqual([spec for spec, _ in ranked], ["steady", "current"])
        self.assertEqual(
            [spec for spec, _ in evaluator.race(list(values), stages=(runs,), keep=())][0], "current",
        )

    def test_tail_race_stages_need_more_runs(self):
        from optimizer.objective import MEAN, tail
        stages, keep = (4, 8, 32, 128), (None, 12, 4)
        self.assertEqual(MEAN.race_stages(stages, keep), (stages, keep))
        self.assertEqual(tail().race_stages(stages, keep), ((32, 128, 512), (12, 4)))
        self.assertEqual(tail().race_stages((2, 4), (12,)), ((16,), ()))


class ImprintMovesTest(unittest.TestCase):
    """映痕の候補（`Optimizer.imprint_moves`）: 同じ種類どうしで、品質を保ち、どれも組める。"""

    def test_moves_keep_category_and_quality_and_build(self):
        from game_data.imprints.imprint import parse_imprint
        from optimizer.spec import build_character

        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        optimizer = Optimizer(preset, evaluator=None, log=lambda m: None)
        spec = preset.start
        self.assertTrue(spec.imprints)

        def summary(imprints):
            parsed = [parse_imprint(i) for i in imprints]
            return (sorted(i.effect.category for i in parsed),
                    sorted(round(i.value / i.effect.max_value, 4) for i in parsed))

        moves = optimizer.imprint_moves(spec)
        self.assertTrue(moves)
        names = {key[2] for key, _ in moves}
        self.assertNotIn("magic_defense", names)          # 効かないものは候補にしない
        self.assertNotIn("element_atk_ice", names)        # ジョブの属性と違う属性攻撃力
        self.assertIn("ts_burning_cross", names)
        for key, candidate in moves:
            self.assertEqual(summary(candidate.imprints), summary(spec.imprints), key)
        # 同じものを全部替える手もある
        self.assertTrue(any(key[3] == "all" for key, _ in moves))
        for _, candidate in moves[:: max(1, len(moves) // 10)]:
            build_character(candidate)                     # 回路に収まる
