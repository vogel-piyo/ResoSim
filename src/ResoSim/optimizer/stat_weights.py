"""ステータスの重み（1ポイントあたり合計ダメージが何割増えるか）。

装備の選択肢は数千通りあり、1つずつシミュレーションで測るのは無理なので、装備が足す
`CharacterStat` の各フィールドに重みを付けて**線形の点数**で選ぶ（SimulationCraft の
スケールファクターと同じ考え方）。重みの測り方は2通り:

- **影の評価（shadow）** … 1回のシミュレーションの中で、各ヒットのダメージを
  「そのフィールドだけ増やした別のキャラクター」でも計算して足し合わせる。出来事の経過は
  同じまま比べるので、候補どうしで経過がずれる騒がしさ（`evaluator.py` の docstring）が
  入らず、少ない本数で精度よく測れる。ダメージの式だけを通る効果（会心・器用・万能・
  筋力・攻撃力…）はこちら。
- **シミュレーション** … 攻撃速度・HP のように**経過そのもの**を変えるフィールドは、影の
  評価では効き目が出ないので、実際にステータスを足した候補と比べる（騒がしいので、差が
  標準誤差の2倍に届かなければ 0 とみなす）。

どちらに振り分けるかは `timing_fields` が戦闘開始時の `FinalStat` を比べて自動で決める（比べる項目は
`simulated_outputs`。発動の時点でステータスを読んで追加の攻撃の倍率を決める効果は、その項目を宣言する）。

武器改造の効果（擬似のフィールド `mod:<名前>`。`equipment_search.MOD_PREFIX`）は、影のキャラクターに
その効果の `Modifier` を1つ足して測る（摂動量は 1＝効果1つ）。条件つき（「マスタリースキルの」
「イグニッションの効果中」）の効果は戦闘開始時の `FinalStat` に出ないので、常に影の評価で測る
（`inert_fields`・`timing_fields` は見ない）。経過を変える効果（ファスト+6%）は影の評価では測れないので、
`Optimizer.measure_weights` が率の空間の重み（`stat_model.RateModel.per_rate`）から求める。

影の評価は1次の近似で、会心の回数で数える効果（幻夢の断罪など）の出来事への影響は入らない。
最適化はこの重みで**候補を作る**だけで、採用はシミュレーションのレースで決める
（`optimizer.py`）ので、近似のずれは「採用されない」形でしか効かない。
"""

from dataclasses import replace

from engine.attack_resolver import AttackResolver
from engine.damage_calculator import DamageCalculator
from engine.events.event import AttackResult
from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from model.damage_context import DamageContext, NO_SKILL
from optimizer.equipment_search import is_mod_field, mod_of_field
from optimizer.spec import (
    battle_duration, battle_setup, battle_target, build_character, build_rotation, template,
)


class ShadowAttackResolver(AttackResolver):
    """本来の解決に加えて、影のキャラクターごとの期待ダメージを積み上げる。

    影の計算はステータスの構築とダメージの式だけで、戦闘の状態を一切書き換えない
    （`StatCalculator.build` は Modifier のステータス系フックしか呼ばない）。そのため
    本来の経過は影があっても無くても同じ——`tests/test_optimizer.py` が確かめている。

    複数の敵がいるときは、影の値も実際のヒットと同じ割り振り（`AttackResolver._distribute`）で
    当たった敵ぜんぶの合計にする（本来の側 `combat.damage` が合計なので、主対象1体ぶんとは比べられない）。
    """

    def __init__(self, base, shadows):
        super().__init__(base.stat_calculator, base.damage_calculator, base.debug_log)
        self.shadows = shadows
        self.base_total = 0.0
        self.shadow_totals = {key: 0.0 for key in shadows}
        self._ratios = {key: 1.0 for key in shadows}
        self._expected = DamageCalculator(
            expected=True, stat_calculator=base.stat_calculator,
        )

    def resolve(self, simulator, skill, attack):
        flat = getattr(skill, "flat_damage", None)
        target = simulator.state.target
        multi = target is not None and target.multi
        shadow = {}
        for key, character in self.shadows.items():
            context = DamageContext(
                battle_state=simulator.state, character=character,
                skill=skill, attack=attack,
            )
            if flat is not None:
                # 実ダメージが決まっている追加発動（幻夢の断罪の半分）は、直前の本体の
                # 比率で伸びたものとみなす
                value = flat * self._ratios[key]
                luck = 0.0
            else:
                self.stat_calculator.build(context)
                value = self._expected.expected_damage(context)
                luck = self._expected.luck_part
            if multi:
                result = AttackResult(
                    time=simulator.state.time, skill=skill, attack=attack,
                    damage=value, critical=False, lucky=False, luck_damage=luck,
                )
                self._distribute(context, result)
                value = result.damage
            shadow[key] = value

        combat = super().resolve(simulator, skill, attack)
        self.base_total += combat.damage
        for key, value in shadow.items():
            self.shadow_totals[key] += value
            if flat is None and combat.damage > 0:
                self._ratios[key] = value / combat.damage
        return combat


def perturbed(character, name, amount):
    """そのフィールドだけ `amount` 増やしたキャラクター。武器改造の効果（`mod:<名前>`）は `Modifier` を足す。"""
    if is_mod_field(name):
        modifier = mod_of_field(name).modifier
        return replace(character, equipment_modifiers=character.equipment_modifiers + (modifier,) * round(amount))
    return replace(character, stat=replace(
        character.stat, **{name: getattr(character.stat, name) + amount}
    ))


def run_shadow(spec, seeds, deltas):
    """影の評価を回す（ワーカーで動く）。`(base合計, {フィールド: 影の合計})` を返す。

    Rust の戦闘があればそれで回す（`native_sim.runner.run_shadow_native`。Python とビット単位で同じ値）。
    """
    from native_sim.runner import run_shadow_native

    native = run_shadow_native(spec, seeds, deltas)
    if native is not None:
        return native
    return run_shadow_python(spec, seeds, deltas)


def run_shadow_python(spec, seeds, deltas):
    """`run_shadow` を Python の戦闘（`engine/`）で回す。"""
    tpl = template(spec.template)
    base_total = 0.0
    shadow_totals = {name: 0.0 for name, _ in deltas}
    for seed in seeds:
        character = build_character(spec)
        simulator = Simulator(
            character, seed=seed, expected_damage=True, sample_events=True,
            target=battle_target(spec, tpl),
        )
        shadows = {name: perturbed(character, name, amount) for name, amount in deltas}
        resolver = ShadowAttackResolver(simulator.attack_resolver, shadows)
        simulator.attack_resolver = resolver
        setup = battle_setup(spec, tpl)
        if setup is not None:
            setup(simulator)
        simulator.execute_action(build_rotation(spec))
        simulator.run(until=battle_duration(spec, tpl), from_first_hit=tpl.clock_from_first_hit)
        base_total += resolver.base_total
        for name in shadow_totals:
            shadow_totals[name] += resolver.shadow_totals[name]
    return base_total, shadow_totals


# 経過を変えるかどうかを見る FinalStat の項目
_TIMING_OUTPUTS = (
    "attack_speed", "general_attack_speed", "chant_speed", "recast_speed", "hp",
)


def _neutral_final(character):
    from engine.battle.battle_state import BattleState

    context = DamageContext(
        battle_state=BattleState.from_character(character),
        character=character, skill=NO_SKILL,
    )
    return StatCalculator().build(context)


def status_screen_final(character):
    """`status_screen_context` の最終ステータス。"""
    return status_screen_context(character).final_stat


def status_screen_context(character):
    """ゲームのステータス画面に当たる値（戦闘開始時・バフ無し・スキルに依らない）を計算した文脈。

    `_neutral_final` との違いは、相手の種類で決まる効果（「精鋭以上の対象へ」。焚攻の火属性ボーナス+8% など）を
    含めないこと。ゲームの表示はこれを含まない（S4炎舞3分5体: 計算 21.05% − 焚攻 8% ＝ 13.05%、ゲーム 13.04%）。
    """
    from engine.battle.battle_state import BattleState

    state = BattleState.from_character(character)
    state.status_screen = True
    context = DamageContext(battle_state=state, character=character, skill=NO_SKILL)
    StatCalculator().build(context)
    return context


def inert_fields(spec, deltas):
    """摂動しても戦闘開始時の `FinalStat` が1つも変わらないフィールド（重みは0。測らない）。

    シーズン強度・防御力・装備の耐久力のように、まだダメージ計算に使われていないもの。
    """
    from dataclasses import asdict

    character = build_character(spec)
    base = asdict(_neutral_final(character))
    result = set()
    for name, amount in deltas.items():
        if is_mod_field(name):
            continue        # 条件つきの効果は戦闘開始時に出ないことがある
        if asdict(_neutral_final(perturbed(character, name, amount))) == base:
            result.add(name)
    return result


def simulated_outputs(character):
    """`FinalStat` のうち、変わると影の評価では効き目が測れない項目。

    速度・最大HP（`_TIMING_OUTPUTS`）に、キャラクターの Modifier が `SIMULATED_STATS` で宣言したものを足す。
    宣言するのは、その項目を**発動の時点で読んで**追加の攻撃の倍率を決める効果や、スキルごとのリキャスト速度を
    変える効果（双炎型のイラプションの「30%＋器用さ」・器用さによるリキャスト加速。`FormlessRank`）——影の評価は
    発動元のヒットのダメージだけを影のキャラクターで計算し直すので、そこから出る攻撃の倍率は変わらない。
    """
    from engine.modifier_sources import character_modifiers

    declared = []
    for modifier in character_modifiers(character).modifiers:
        for name in getattr(modifier, "SIMULATED_STATS", ()):
            if name not in declared and name not in _TIMING_OUTPUTS:
                declared.append(name)
    return _TIMING_OUTPUTS + tuple(declared)


def timing_fields(spec, deltas):
    """摂動すると速度や最大HPなど（`simulated_outputs`）が変わる（＝影の評価では測れない）フィールド。"""
    character = build_character(spec)
    base = _neutral_final(character)
    outputs = simulated_outputs(character)
    result = set()
    for name, amount in deltas.items():
        if is_mod_field(name):
            continue        # 影の評価で測る（`stat_weights` の docstring）
        final = _neutral_final(perturbed(character, name, amount))
        if any(
            abs(getattr(final, out) - getattr(base, out)) > 1e-12
            for out in outputs
        ):
            result.add(name)
    return result


def stat_weights(evaluator, spec, deltas, shadow_runs=16, sim_runs=96, log=None):
    """`deltas`（フィールド → 摂動量）ごとの重み（1単位あたりの相対的な増分）を返す。"""
    log = log or (lambda message: None)
    deltas = {name: amount for name, amount in deltas.items() if amount}
    timing = timing_fields(spec, deltas)
    shadow_items = tuple((n, a) for n, a in deltas.items() if n not in timing)

    weights = {}
    if shadow_items:
        seeds = list(range(shadow_runs))
        chunks = [tuple(seeds[i:i + 2]) for i in range(0, len(seeds), 2)]
        results = evaluator.map(
            run_shadow, [(spec, chunk, shadow_items) for chunk in chunks]
        )
        base = sum(b for b, _ in results)
        for name, amount in shadow_items:
            shadow = sum(s[name] for _, s in results)
            weights[name] = (shadow / base - 1) / amount

    if timing:
        base_estimate = evaluator.estimate(spec, sim_runs)
        variants = {
            name: spec.with_(stat_offsets=spec.stat_offsets + ((name, deltas[name]),))
            for name in sorted(timing)
        }
        evaluator.ensure(variants.values(), sim_runs)
        for name, variant in variants.items():
            gain, se = evaluator.estimate(variant, sim_runs).gain_over(base_estimate)
            significant = abs(gain) >= 2 * se
            weights[name] = gain / deltas[name] if significant else 0.0
            log(
                f"    重み（シミュレーション）{name} +{deltas[name]:g}: "
                f"{gain * 100:+.2f}% ±{se * 100:.2f}%"
                + ("" if significant else " → 有意でないので0")
            )
    return weights
