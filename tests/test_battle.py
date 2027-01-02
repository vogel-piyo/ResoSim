"""戦闘の条件（`optimizer/battle.py`・`BuildSpec.battle`）と、精鋭以上かの判定（`Target.elite`）のテスト。

- 空の条件はテンプレートのまま（戦闘時間・対象・合計がビット単位で同じ）
- 条件の確かめと文字列からの読み込み、対象の組み立て（かかしは祈り強度の補正なし・精鋭以上）
- 戦闘の状況（かかしの維持の設定・実戦）が味方のバフとして載り、自分で書いた状況が優先されること
- 精鋭以上でない敵には「精鋭以上へ」の効果（焚攻・精鋭打撃・料理）が乗らないこと
- 最適化のブロック: イマジンと心相儀の分岐を片方だけ回すと、もう片方は動かないこと
"""

import os
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)
from optimizer import battle
from optimizer.evaluator import run_seeds, run_seeds_python
from optimizer.presets import PRESETS
from optimizer.spec import build_character, build_scenario, template


def preset_spec(name=None):
    """プリセットの出発点。名前を省くと、炎舞のプリセットの出発点を1分間のテンプレートで（テストを軽くするため）。"""
    if name is None:
        return PRESETS["s4_twin_striker_crimson_320_3min"].start.with_(template="s4_twin_striker_crimson")
    return PRESETS[name].start


class BattleSettingsTest(unittest.TestCase):

    def test_empty_settings_keep_the_template(self):
        spec = preset_spec()
        tpl = template(spec.template)
        scenario = build_scenario(spec)
        self.assertEqual(scenario.duration, tpl.duration)
        self.assertIs(scenario.target, tpl.target)
        self.assertEqual(battle.normalize({}), ())
        self.assertEqual(battle.normalize({"target": "template", "duration": ""}), ())
        explicit = spec.with_(battle=battle.normalize({"duration": tpl.duration}))
        self.assertEqual(run_seeds(spec, [0]), run_seeds(explicit, [0]))

    def test_parse_and_normalize(self):
        settings = dict(battle.parse("duration=90, target=enemy, rank=elite, max_hp=2e8, count=3"))
        self.assertEqual(settings["duration"], 90.0)
        self.assertEqual(settings["count"], 3.0)
        self.assertEqual(settings["rank"], "elite")
        # 種別の既定はボス。以前の elite（1/0）はボス／ノーマルに読む
        self.assertEqual(dict(battle.normalize({"target": "enemy"}))["rank"], "boss")
        self.assertEqual(dict(battle.normalize({"target": "enemy", "elite": 1}))["rank"], "boss")
        self.assertEqual(dict(battle.normalize({"target": "enemy", "elite": 0}))["rank"], "normal")
        self.assertNotIn("elite", dict(battle.normalize({"target": "enemy", "elite": 0})))
        self.assertEqual(settings["adaptability"], battle.ENEMY_DEFAULTS["adaptability"])
        # かかしでは敵の設定は落とす
        self.assertEqual(dict(battle.normalize({"target": "dummies5", "max_hp": 5})), {"target": "dummies5"})
        for bad in ({"duration": 0}, {"duration": battle.MAX_DURATION + 1}, {"target": "x"},
                    {"target": "enemy", "count": 0}, {"target": "enemy", "max_hp": 0},
                    {"target": "enemy", "adaptability": 2}, {"target": "enemy", "rank": "x"}, {"foo": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                battle.normalize(bad)
        with self.assertRaises(ValueError):
            battle.parse("duration")

    def test_targets(self):
        spec = preset_spec()
        tpl = template(spec.template)
        dummy = battle.target(spec.with_(battle=battle.normalize({"target": "dummy"})), tpl)
        self.assertIsNone(dummy.season_strength)
        self.assertTrue(dummy.elite)
        self.assertFalse(dummy.boss)
        five = battle.target(spec.with_(battle=battle.normalize({"target": "dummies5"})), tpl)
        self.assertEqual(five.count, 5)
        # かかし1体は精鋭、かかし5体はノーマル（どちらもボスではない。ゲーム内で確認）
        self.assertEqual(five.rank, "normal")
        self.assertFalse(five.elite)
        self.assertFalse(five.boss)
        from scenarios.targets import FIVE_TARGETS_IDEAL
        self.assertFalse(FIVE_TARGETS_IDEAL.elite)
        enemy = battle.target(spec.with_(battle=battle.normalize({
            "target": "enemy", "season_strength": 2500, "past_season": 1, "rank": "normal", "count": 2,
        })), tpl)
        self.assertEqual(
            (enemy.season_strength, enemy.past_season, enemy.elite, enemy.count), (2500, True, False, 2),
        )
        zero = battle.target(spec.with_(battle=battle.normalize({"target": "enemy"})), tpl)
        self.assertIsNone(zero.season_strength)   # 0 は補正なし

    def test_mortal_enemies(self):
        spec = preset_spec()
        tpl = template(spec.template)
        enemy = {"target": "enemy", "max_hp": 5e6, "count": 2, "duration": 60}
        off = battle.normalize(enemy)
        # 既定は撃破なしで、書かないのと同じ（以前に保存した条件と同じ形のまま）
        self.assertEqual(battle.normalize({**enemy, "mortal": 0}), off)
        self.assertNotIn("mortal", dict(off))
        self.assertNotIn("mortal", dict(battle.normalize({"target": "dummies5", "mortal": 1})))
        on = battle.normalize({**enemy, "mortal": 1})
        self.assertEqual(battle.parse(",".join(f"{k}={v}" for k, v in on)), on)
        plain, mortal = spec.with_(battle=off), spec.with_(battle=on)
        self.assertFalse(battle.target(plain, tpl).mortal)
        self.assertTrue(battle.target(mortal, tpl).mortal)
        self.assertNotIn("撃破", battle.describe(plain, tpl))
        self.assertIn("撃破あり", battle.describe(mortal, tpl))
        # 2体とも倒しきれば、合計はHPの合計（＋最後のヒットの超過分）で止まる
        total = run_seeds_python(mortal, [0])[0]
        self.assertGreaterEqual(total, 1e7)
        self.assertLess(total, run_seeds_python(plain, [0])[0] / 2)

    def test_hp_declines_with_time(self):
        spec = preset_spec()
        tpl = template(spec.template)
        enemy = {"target": "enemy", "count": 3, "duration": 60}
        off = battle.normalize(enemy)
        # 既定は無しで、書かないのと同じ（以前に保存した条件と同じ形のまま）
        self.assertEqual(battle.normalize({**enemy, "decline": 0}), off)
        self.assertNotIn("decline", dict(off))
        self.assertNotIn("decline", dict(battle.normalize({"target": "dummies5", "decline": 1})))
        with self.assertRaises(ValueError):
            battle.normalize({**enemy, "decline": 1, "mortal": 1})
        on = battle.normalize({**enemy, "decline": 1})
        self.assertEqual(battle.parse(",".join(f"{k}={v}" for k, v in on)), on)
        declining = spec.with_(battle=on)
        self.assertIsNone(battle.target(spec.with_(battle=off), tpl).decline_seconds)
        self.assertEqual(battle.target(declining, tpl).decline_seconds, 60)
        self.assertIn("時間で減る", battle.describe(declining, tpl))
        # 最大HPは結果に影響しない（与えたダメージでは減らない）
        self.assertAlmostEqual(
            run_seeds_python(declining, [0])[0],
            run_seeds_python(spec.with_(battle=battle.normalize({**enemy, "decline": 1, "max_hp": 1000})), [0])[0],
            delta=1.0)
        # 全員のHPが、最初のヒットからの経過だけで決まる
        sim = build_scenario(declining).run(seed=0)
        elapsed = sim.state.time - sim.state.first_hit_time
        self.assertGreater(elapsed, 55)
        for index in range(3):
            self.assertAlmostEqual(sim.state.target.ratio_of(index), 1 - elapsed / 60)

    def test_axe_targets(self):
        """ブレイズアクスの当たる数だけが変わり、ほかの届く範囲の狭いスキルは変わらない。"""
        from engine.battle.target import TargetState
        from game_data.skills.twin_striker_common import WRATH_AXE_FOLLOW_UPS, BlazingSwing, TwinRush, WrathAxe
        from game_data.skills.twin_striker_crimson import BlazeAxe

        spec = preset_spec()
        tpl = template(spec.template)

        def reach(settings, skill):
            return TargetState(battle.target(spec.with_(battle=battle.normalize(settings)), tpl)).reach(skill)

        ten = {"target": "enemy", "count": 10}
        self.assertEqual(reach(ten, BlazeAxe()), 3)
        self.assertEqual(reach({**ten, "axe_targets": 10}, BlazeAxe()), 10)
        self.assertEqual(reach({**ten, "axe_targets": 20}, BlazeAxe()), 10)
        self.assertEqual(reach({**ten, "axe_targets": 10}, BlazingSwing()), 3)
        self.assertEqual(reach({"target": "dummies5", "axe_targets": 4}, BlazeAxe()), 4)
        # ほかの3つも同じ。ラースアクスは3段目も一緒に変わり、2・4段目は上限が無い
        for key, skills in (("swing_targets", (BlazingSwing(),)), ("twin_rush_targets", (TwinRush(),)),
                            ("wrath_axe_targets", (WrathAxe(), WRATH_AXE_FOLLOW_UPS[1]()))):
            for skill in skills:
                with self.subTest(key=key, skill=skill.name):
                    self.assertEqual(reach(ten, skill), 3)
                    self.assertEqual(reach({**ten, key: 8}, skill), 8)
                    self.assertEqual(reach({"target": "dummies5", key: 5}, skill), 5)
        for stage in (WRATH_AXE_FOLLOW_UPS[0](), WRATH_AXE_FOLLOW_UPS[2]()):
            self.assertEqual(reach(ten, stage), 10)
            self.assertEqual(reach({**ten, "wrath_axe_targets": 4}, stage), 10)
        self.assertEqual([s["key"] for s in battle.reach_skills(tpl.job)], list(battle.REACH_SKILLS))
        formless = template(PRESETS["s4_twin_striker_formless_320_3min"].start.template).job
        self.assertEqual([s["key"] for s in battle.reach_skills(formless)], list(battle.REACH_SKILLS)[1:])
        # 既定の3は書かないのと同じ。使わない対象では落とし、かかし5体は4体まで
        self.assertEqual(battle.normalize({**ten, "axe_targets": 3}), battle.normalize(ten))
        self.assertEqual(battle.normalize({"target": "dummy", "axe_targets": 5}), (("target", "dummy"),))
        for bad in ({"target": "dummies5", "axe_targets": 5}, {**ten, "axe_targets": 0}, {**ten, "axe_targets": 21}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                battle.normalize(bad)

    def test_start_state(self):
        """開始状態（start_<リソース>）: 書いたリソースだけ上限に対する割合で上書きし、書かなければテンプレートのまま。"""
        from engine.simulator import Simulator
        spec = preset_spec()
        tpl = template(spec.template)
        self.assertIs(battle.setup(spec, tpl), tpl.setup)
        with self.assertRaises(ValueError):
            battle.normalize({"start_hp": 1.5})
        with self.assertRaises(ValueError):
            battle.normalize({"start_mana": 0.5})
        custom = spec.with_(battle=battle.parse("start_crimson_gauge=0.5,start_frame_soul=0.4"))
        sim = Simulator(build_character(custom))
        battle.setup(custom, tpl)(sim)
        resources = sim.state.resources
        gauge = resources.get("crimson_gauge")
        self.assertAlmostEqual(gauge.current, gauge.maximum * 0.5)
        self.assertAlmostEqual(resources.get("frame_soul").current, 2)
        self.assertEqual(resources.get("hp").current, resources.get("hp").maximum)   # 書いていないものはそのまま
        self.assertIn("開始: 炎舞ゲージ50%・炎魂2", battle.describe(custom, tpl))
        self.assertNotEqual(run_seeds(spec, [0]), run_seeds(custom, [0]))
        self.assertEqual(build_scenario(custom).duration, tpl.duration)

    def test_start_resources_follow_the_job(self):
        """炎舞ゲージは炎舞だけ、双炎ランクは双炎型だけが開始状態の選択肢に出る。"""
        crimson = template("s4_twin_striker_crimson").job
        formless = template("s4_twin_striker_formless").job
        self.assertIn("crimson_gauge", battle.start_resources(crimson))
        self.assertNotIn("formless_rank", battle.start_resources(crimson))
        self.assertIn("formless_rank", battle.start_resources(formless))
        self.assertNotIn("crimson_gauge", battle.start_resources(formless))
        self.assertIn("hp", battle.start_resources(formless))

    def test_start_formless_rank(self):
        """開始状態の双炎ランク: そのランクのバフが10秒付き、「獲得した際」の効果は呼ばない。炎舞では何もしない。"""
        from engine.simulator import Simulator
        from game_data.battle_helpers import formless_rank_ever_gained
        from game_data.job_passives.twin_striker_formless import FormlessRankBuff, formless_rank

        spec = preset_spec("s4_twin_striker_formless_320_3min")
        tpl = template(spec.template)
        custom = spec.with_(battle=battle.normalize({"start_formless_rank": 0.5}))
        sim = Simulator(build_character(custom))
        battle.setup(custom, tpl)(sim)
        self.assertEqual(formless_rank(sim.state), 3)
        self.assertTrue(formless_rank_ever_gained(sim.state))
        expiry = [a.expire_time for a in sim.state.active_modifiers if isinstance(a.modifier, FormlessRankBuff)]
        self.assertEqual(expiry, [10])
        self.assertIn("開始: 双炎ランク3", battle.describe(custom, tpl))
        full = spec.with_(battle=battle.normalize({"start_formless_rank": 1}))
        self.assertIn("双炎ランクS", battle.describe(full, tpl))
        # テンプレートの既定はランクS（すべてのリソースが100% と揃える）。0 を書けばランク無しで始まる
        self.assertEqual(run_seeds(spec, [0]), run_seeds(full, [0]))
        none = spec.with_(battle=battle.normalize({"start_formless_rank": 0}))
        self.assertNotEqual(run_seeds(none, [0]), run_seeds(full, [0]))
        sim = Simulator(build_character(spec))
        battle.setup(spec, tpl)(sim)
        self.assertEqual(formless_rank(sim.state), 6)
        self.assertIn("双炎ランクS", battle.describe(spec, tpl))
        sim = Simulator(build_character(none))
        battle.setup(none, tpl)(sim)
        self.assertEqual(formless_rank(sim.state), 0)

        crimson = preset_spec()
        ignored = crimson.with_(battle=battle.normalize({"start_formless_rank": 1}))
        self.assertEqual(run_seeds(crimson, [0]), run_seeds(ignored, [0]))

    def test_starts_with_every_resource_full(self):
        from engine.simulator import Simulator
        spec = preset_spec("s4_twin_striker_crimson_320_3min")
        tpl = template(spec.template)
        sim = Simulator(build_character(spec))
        battle.setup(spec, tpl)(sim)
        for definition in tpl.job.resources:
            resource = sim.state.resources.get(definition.name)
            self.assertEqual(resource.current, resource.maximum, definition.name)
        self.assertIn("すべてのリソースが100%", battle.describe(spec, tpl))

    def test_conditions_are_added_as_battle_conditions(self):
        from game_data.allies import DummyCondition, RealCombat
        spec = preset_spec()
        plain = build_character(spec.with_(battle=battle.normalize({"target": "dummy"})))
        self.assertFalse(any(isinstance(a, DummyCondition) for a in plain.allies))
        kept = build_character(spec.with_(battle=battle.normalize(
            {"target": "dummy", "dummy_hp_wave": 1, "dummy_adaptability": 0.3})))
        dummy = [a for a in kept.allies if isinstance(a, DummyCondition)]
        self.assertEqual([(a.hp_wave_uptime, a.adaptability_uptime) for a in dummy], [(1, 0.3)])
        enemy = build_character(spec.with_(battle=battle.normalize({"target": "enemy", "adaptability": 0.2})))
        combat = [a for a in enemy.allies if isinstance(a, RealCombat)]
        self.assertEqual(len(combat), 1)
        self.assertEqual((combat[0].hp_wave_uptime, combat[0].adaptability_uptime), (1, 0.2))
        # 自分で書いた状況が優先される
        own = build_character(spec.with_(
            allies=("dummy_attacking",), battle=battle.normalize({"target": "enemy"}),
        ))
        self.assertFalse(any(isinstance(a, RealCombat) for a in own.allies))

    def test_old_attacking_dummy_is_read_as_the_dummy_settings(self):
        import pickle
        new = battle.normalize({"target": "dummy", "dummy_hp_wave": 1, "dummy_adaptability": 0})
        self.assertEqual(battle.normalize({"target": "dummy_attacking"}), new)
        self.assertEqual(battle.normalize(new), new)
        # 以前の pickle（最適化の結果）も同じ形になる
        spec = preset_spec()
        old = spec.with_(battle=(("target", "dummy_attacking"),))
        self.assertEqual(pickle.loads(pickle.dumps(old)), spec.with_(battle=new))
        # 味方のバフの欄の引数なしの指定と同じ結果
        ally = spec.with_(allies=("dummy_attacking",), battle=battle.normalize({"target": "dummy"}))
        self.assertEqual(run_seeds(ally, [0]), run_seeds(spec.with_(battle=new), [0]))

    def test_every_target_has_both_uptimes(self):
        spec = preset_spec()
        for target in (None, "dummy", "dummies5", "enemy"):
            prefix = "" if target == "enemy" else "dummy_"
            settings = battle.normalize({"target": target, f"{prefix}hp_wave": 0.4, f"{prefix}adaptability": 0.3})
            with self.subTest(target=target):
                condition = battle.condition(spec.with_(battle=settings))
                self.assertTrue(condition.endswith(":hp_wave=0.4:adaptability=0.3"), condition)
                text = battle.describe(spec.with_(battle=settings), template(spec.template))
                self.assertIn("極・HP変動を補う割合 40%", text)
                self.assertIn("極・適応力の稼働率 30%", text)
                with self.assertRaises(ValueError):
                    battle.normalize({"target": target, f"{prefix}hp_wave": 1.1})
        # 既定の値は書かない（以前の保存と同じ形のまま）
        self.assertEqual(battle.normalize({"target": "enemy", "hp_wave": 1}), battle.normalize({"target": "enemy"}))
        self.assertIsNone(battle.condition(spec.with_(battle=battle.normalize({"target": "dummies5"}))))

    def test_old_conditions_in_allies_move_to_the_battle_settings(self):
        """以前の味方のバフの欄の「実戦」「かかし」は、戦闘の条件へ移しても同じ結果になる。"""
        import tempfile
        from optimizer.spec import load_spec, save_spec
        from webapp.builds import spec_from_json, spec_to_json
        modules = (("kiwami_hp_wave", 20), ("kiwami_adaptability", 20))
        enemy = {"target": "enemy", "adaptability": 0.2}
        for allies, before, moved in (
            (("real_combat",), {}, {"dummy_hp_wave": 1.0, "dummy_adaptability": 0.5}),
            (("real_combat:adaptability=0.3", "verdant_oracle"), enemy, {"adaptability": 0.3}),
            (("dummy_attacking:hp_wave=0:adaptability=0.5",), enemy, {"hp_wave": 0.0, "adaptability": 0.5}),
            (("dummy_attacking", "real_combat"), {"target": "dummies5"}, {"dummy_hp_wave": 1.0, "dummy_adaptability": 0.0}),
        ):
            with self.subTest(allies=allies):
                old = preset_spec("s4_twin_striker_formless_320_3min").with_(
                    allies=allies, modules=modules, battle=battle.normalize(before))
                new = spec_from_json(spec_to_json(old))
                self.assertEqual(new.battle, battle.normalize({**before, **moved}))
                self.assertEqual(new.allies, tuple(a for a in allies if a == "verdant_oracle"))
                self.assertEqual(run_seeds(new, [0]), run_seeds(old, [0]))
                with tempfile.TemporaryDirectory() as root:
                    path = os.path.join(root, "old.pkl")
                    save_spec(path, old)
                    loaded = load_spec(path)
                self.assertEqual((loaded.allies, loaded.battle), (new.allies, new.battle))

    def test_dummy_settings_are_separate_from_the_enemy(self):
        # 対象を敵から替えたビルドに残る敵の稼働率は読まない。既定の値は書かないのと同じ
        plain = battle.normalize({"target": "dummy"})
        self.assertEqual(battle.normalize({"target": "dummy", "adaptability": 0.5}), plain)
        self.assertEqual(battle.normalize({"target": "dummy", "dummy_hp_wave": 0, "dummy_adaptability": 1}), plain)
        self.assertNotIn("dummy_hp_wave", dict(battle.normalize({"target": "enemy", "dummy_hp_wave": 1})))
        self.assertNotIn("hp_wave", dict(battle.normalize({"target": "dummy", "hp_wave": 0.5})))
        with self.assertRaises(ValueError):
            battle.normalize({"target": "dummy", "dummy_adaptability": 2})

    def test_unity_power_multiplies_every_hit(self):
        # 与ダメージに比例してゲージが貯まるので、同じ攻撃どうし（影ではなく1ヒットの計算）で比べる
        from engine.battle.battle_state import BattleState
        from engine.damage_calculator import DamageCalculator
        from engine.stat_calculator import StatCalculator
        from model.damage_context import DamageContext

        spec = preset_spec()
        united = spec.with_(battle=battle.normalize({"unity": 1}))
        self.assertEqual(battle.normalize({"unity": 0}), ())

        def hits(s):
            character = build_character(s)
            calculator = StatCalculator()
            damage = DamageCalculator(stat_calculator=calculator)
            skill = character.skill("burning_cross")
            context = DamageContext(battle_state=BattleState(), character=character, skill=skill, attack=skill.attacks[0])
            calculator.build(context)
            return [damage._calculate_damage(context, crit, lucky) for crit in (False, True) for lucky in (False, True)]

        for before, after in zip(hits(spec), hits(united)):
            self.assertAlmostEqual(after / before, 1.25, places=9)
        self.assertIn("団結の力", battle.describe(united, template(united.template)))

    def test_vow_rite_adds_to_the_chosen_rate(self):
        from optimizer.stat_weights import status_screen_final

        spec = preset_spec()
        base = status_screen_final(build_character(spec))
        for name in ("crit", "fast", "luck", "mastery", "versatility"):
            for level in (1, 6):
                chosen = spec.with_(battle=battle.normalize({"vow": name, "vow_level": level}))
                final = status_screen_final(build_character(chosen))
                for other in ("crit", "fast", "luck", "mastery", "versatility"):
                    expected = 0.005 * level if other == name else 0.0
                    if name == other == "crit":
                        expected *= 1 + base.crit_up   # 会心率に掛かる割合は足した後に掛かる
                    self.assertAlmostEqual(getattr(final, other) - getattr(base, other), expected, places=9)
        self.assertEqual(dict(battle.normalize({"vow": "luck"}))["vow_level"], 6)
        self.assertEqual(battle.normalize({"vow_level": 3}), ())
        self.assertEqual(battle.normalize({"vow": ""}), ())
        for bad in ({"vow": "strength"}, {"vow": "crit", "vow_level": 7}, {"vow": "crit", "vow_level": 0},
                    {"vow": "crit", "vow_level": 1.5}):
            with self.assertRaises(ValueError):
                battle.normalize(bad)

    def test_party_effects_survive_the_command_line_and_saved_builds(self):
        from webapp.builds import spec_from_json, spec_to_json
        from webapp.service import battle_argument

        settings = battle.normalize({"unity": 1, "vow": "mastery", "vow_level": 4})
        self.assertEqual(battle.parse(battle_argument(settings)), settings)
        spec = preset_spec().with_(battle=settings)
        self.assertEqual(spec_from_json(spec_to_json(spec)).battle, settings)

    def test_non_elite_enemies_lose_the_elite_bonuses(self):
        spec = preset_spec().with_(consumables=("suancai_fish_g2",))
        elite = spec.with_(battle=battle.normalize({"target": "enemy", "rank": "elite", "duration": 20}))
        plain = spec.with_(battle=battle.normalize({"target": "enemy", "rank": "normal", "duration": 20}))
        self.assertGreater(run_seeds(elite, [0])[0], run_seeds(plain, [0])[0] * 1.05)

    def test_boss_damage_applies_only_to_bosses(self):
        # 装備の「対ボスダメージ」はボスにだけ乗る（精鋭・ノーマル・ステータス画面には乗らない）
        from engine.battle.battle_state import BattleState
        from engine.battle.target import Target, TargetState
        from engine.stat_calculator import StatCalculator
        from model.damage_context import DamageContext, NO_SKILL
        from dataclasses import replace
        spec = preset_spec()
        base = build_character(spec)
        character = replace(base, stat=replace(base.stat, boss_dmg_bonus=0.02))

        def dmg_bonus(char, rank=None, status_screen=False):
            state = BattleState.from_character(char)
            state.target = None if rank is None else TargetState(Target(max_hp=1e8, rank=rank))
            state.status_screen = status_screen
            return StatCalculator().build(DamageContext(battle_state=state, character=char, skill=NO_SKILL)).dmg_bonus

        plain = {rank: dmg_bonus(base, rank) for rank in ("normal", "elite", "boss")}
        self.assertAlmostEqual(dmg_bonus(character, "boss") - plain["boss"], 0.02)
        self.assertAlmostEqual(dmg_bonus(character, None) - dmg_bonus(base, None), 0.02)
        self.assertEqual(dmg_bonus(character, "elite"), plain["elite"])
        self.assertEqual(dmg_bonus(character, "normal"), plain["normal"])
        self.assertEqual(dmg_bonus(character, "boss", status_screen=True),
                         dmg_bonus(base, "boss", status_screen=True))


class BlockSplitTest(unittest.TestCase):

    def test_only_one_of_imagines_and_branches_moves(self):
        from optimizer.optimizer import Optimizer

        class Stub:
            simulations = 0

        preset = PRESETS["s4_twin_striker_crimson_320_3min"]
        optimizer = Optimizer(preset, Stub(), log=lambda *_: None, blocks=("branches",))
        captured = {}

        def choose(label, current, candidates, stages=None, keep=None):
            captured[label] = [c for _, c in candidates]
            return current

        optimizer._choose = choose
        spec = optimizer.start
        optimizer.optimize_branches(spec)
        branch_specs = captured["心相儀の分岐"]
        self.assertTrue(branch_specs)
        self.assertTrue(all(s.imagines == spec.imagines for s in branch_specs))
        self.assertGreater(len({s.factor_selections for s in branch_specs}), 1)
        optimizer.optimize_imagines(spec)
        imagine_specs = captured["イマジン"]
        self.assertTrue(all(s.factor_selections == spec.factor_selections for s in imagine_specs))
        self.assertGreater(len({s.imagines for s in imagine_specs}), 1)


if __name__ == "__main__":
    unittest.main()
