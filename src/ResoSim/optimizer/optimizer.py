"""ビルドの最適化（料理・薬・装備のステータス・イマジン・因子パターンの分岐・因子・アビリティ・
ローテーション）。

探索はブロックごとの座標上昇で、1周で次の6つを順に回し、どれも変わらなくなるまで繰り返す
（`blocks` で一部だけ回せる。`BLOCKS` の名前で指定）。

| ブロック | 候補の作り方 | 採用 |
|---|---|---|
| 料理・薬 | 料理1つ × 薬1つ の全組 | レース |
| 装備（ステータス） | ステータスの重み（`stat_weights`）を率の空間の予測（`stat_model`）に直し、組める一式を部位をまたいで探す（セット効果の段ごとの最良＋上位）。その後、今の点で測り直した重みで「1部位1か所」の差し替えを 1・2・4… 部位ずつ試す微調整 | レース |
| イマジン・分岐 | イマジン2枠の組 × 因子パターンの分岐の全組（枠が変われば因子を出し入れ）。イマジンの候補が多いとき（`IMAGINE_PAIR_LIMIT` 組を超える）は、1枠だけ差し替える案と、今のイマジンのままの分岐の全組 | レース |
| マスタリースキル | 枠のスキルを1つ別の候補（`Template.mastery_skills`）へ差し替える。外したスキルに触れる手順は取り除き（「待つ」は別のスキルへ付け替えた案も作る）、入れたスキルの手順（`Template.mastery_moves`）を外したスキルの「押す」の場所か、周回の各位置へ挿す | 組ごとにアビリティ・ローテーションを詰め直してからレース（`optimize_mastery`）。組の結果はマスタリーの文脈ごとに覚え、2周目以降は明らかに悪かった組を測らない |
| 因子 | 装備している因子を同じ種別の別の因子へ1つ差し替える | レース |
| 映痕 | 着けている映痕の1つ（または同じもの全部）を、同じ種類（属性/クラス）の別の効果へ替える。値は外した映痕と同じ品質（不朽の値に対する割合）にする（`optimize_imprints`） | レース |
| アビリティ | 名前付きアビリティの集合を1つ外す/足す/入れ替える（ノードは `AbilityTree.complete`） | レース |
| ローテーション | 手順の列を1か所だけ変える（削除・入れ替え・挿入・しきい値・待ちの対象・条件の付け外し・周回の開始。`rotation_search`）。手法（`rotation_method`。`rotation_methods`）で近傍の広さ・レースの段・仕上げ（しきい値の格子探索・待つ条件の総当たり）を切り替える。`combine=True` なら、採用したあと同じレースで有意に良かった他の手を重ねた案も試す。最後に結果を変えない手を取り除く（`prune_rotation`）。登る前に、手持ちのローテーション（`rotation_pool`: 外から渡したもの＋この回で採用したもの）から出発点を選び直す。周が終わったら、2周ぶんに並べた形とテンプレートの骨組みからも登って比べる（`explore_rotation_starts`） | レース |

「レース」は `Evaluator.race`。今のビルドも候補に入れて測り、最後の段で今のビルドより
**標準誤差の `accept_z` 倍を超えて良い**ときだけ乗り換える（騒がしい評価で、たまたま
高く出た候補へ乗り換え続けないため）。

**手の記憶（候補の数を減らす）**: 候補には「どんな変更か」のラベルを付け（アビリティなら
「Xを外す」、ローテーションなら前後の手の並びで表した変更）、レースで測った今のビルドとの差を
ラベルごとに覚える。前に測って**今のビルドより `SKIP_MARGIN` 以上悪いことが統計的に確かだった手**は、
別の場所が少し変わった後でもまず悪いままなので、次からは測らない。
その代わり、周回で何も変わらなくなったら、飛ばした手も含めた**全件の周回（確認の周回）**を回して
から終える。終わりの判定（全件の近傍で局所最適）は記憶を入れる前と同じ。
ただしマスタリースキルの組の記憶（`optimize_mastery`）は、文脈が同じ間だけ使い、確認の周回の
理由には数えない（1組を確かめるのに詰め直しが要り、確認の周で全部をやり直すと重すぎるため）。
"""

import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import combinations, product

from game_data.consumables import FOOD, POTION, useful_consumables
from game_data.seasons.s4 import SEASON_4
from game_data.imagines.registry import find_imagine, imagine_name
from game_data.imprints.imprint import IMPRINT_EFFECTS, parse_imprint
from optimizer.ability_tree import AbilityTree
from optimizer.equipment_search import (
    apply_moves, best_moves, mod_rate, options_by_slot, weighted_fields,
)
from optimizer.dead_weight import dead_weight
from optimizer.evaluator import t_threshold
from optimizer.objective import MEAN, objective as resolve_objective
from optimizer.condition_compose import (
    composed_neighbors, condition_atoms, enumerated_waits, simplified,
)
from optimizer.rotation_methods import DEFAULT_METHOD, rotation_method as resolve_rotation_method
from scenarios.rotation_conditions import IMAGINE_SLOTS
from scenarios.rotation_script import RotationScript
from optimizer.rotation_search import (
    _valid as _valid_script, complexity, labeled_rotation_neighbors, laps, one_lap, threshold_grid,
    uses_any, without_skills,
)
from optimizer.spec import factor_capacities, template
from optimizer.stat_model import RateModel, allocations
from optimizer.stat_weights import inert_fields, stat_weights


# ブロックの名前（`Optimizer(blocks=...)` / `optimize.py --only`）。この順に回す。
# `imagines`（イマジン）と `branches`（心相儀の分岐）を両方回すときは、組み合わせを一緒にレースにかける
# （`optimize_imagines_and_branches`。片方だけなら、もう片方は今のまま）
BLOCKS = ("consumables", "equipment", "imagines", "branches", "skills", "factors", "imprints",
          "abilities", "rotation")

# 手の記憶で飛ばす基準: 前に測った差の上限（差 + t×標準誤差）がこれより悪い手は測らない
SKIP_MARGIN = 0.0025

# 良い手をまとめて採用するとき、重ねてみる手の数の上限（最良の手を除く）
MAX_COMBINED_MOVES = 4

# 結果をほとんど変えない手を取り除くとき（`Optimizer.prune_rotation`）に許す損（比べる本数は
# 手法の `prune_runs`。`optimizer/rotation_methods.py`）。
# 抜いた案の差の平均が −PRUNE_MARGIN 以上で、差の下限（差 − t×標準誤差）が −SKIP_MARGIN 以上なら
# 抜く。それまでで一番良かったローテーションに対しても同じ基準を課すので、小さな損は積み重ならず、
# 同時に抜いた手の得が別の手の損を隠すこともない
PRUNE_MARGIN = 0.0003
# 平均以外の目的（`objective`）で手を抜くときに、その目的の値（下位の平均）に許す損。
# 下位の平均は平均の約3倍ぶれるので、下限ではなく推定値だけで見る
OBJECTIVE_PRUNE_MARGIN = 0.001
# 「一度も出ない手」を調べる本数（seed 0..N-1。どの seed でも受理されなかった押す/即押しの手を抜く）
PRUNE_PROBE_RUNS = 16

# 2周ぶんに並べた出発点（`Optimizer.rotation_starts`）を作る周回の長さの上限（手の数）
DOUBLED_CYCLE_LIMIT = 16

# イマジン2枠の全組をレースにかける上限。候補が多い（全種なら67体で2千組を超える）ときは
# 1枠ずつの差し替えにして、座標上昇の周回で2枠とも動かす
IMAGINE_PAIR_LIMIT = 45

@dataclass(frozen=True)
class MasteryMemory:
    """マスタリースキルの組の記憶（`Optimizer.optimize_mastery`）。

    `gain`/`se`/`runs` は今のビルドに対する差とその標準誤差・本数、`base` は覚えたときの今のビルドの
    平均（値が大きく動いたら記憶を使わない）、`raw` は詰め直す前の今のビルドに対する比（足切りの基準。
    分からなければ None）。
    """
    gain: float
    se: float
    runs: int
    base: float
    raw: float | None


# アビリティの数値ノードのフィールド（重みを必ず測る。摂動量はノード数個ぶん）
ABILITY_STAT_DELTAS = {"strength": 100, "atk_fire_element": 50, "endurance": 300}


def _grade_of(name):
    return int(name.rsplit("_g", 1)[1])


def factor_candidates(factor_grade="best", season=SEASON_4):
    """因子の種別 → 選べる因子の名前（1つの因子につき1グレード）。"""
    by_base = {}
    for factor in season.factors:
        base = factor.name.rsplit("_", 1)[0]
        by_base.setdefault(base, []).append(factor)
    result = {}
    for base, grades in by_base.items():
        if factor_grade == "best":
            chosen = max(grades, key=lambda f: _grade_of(f.name))
        else:
            matching = [f for f in grades if f.name.endswith(f"_{factor_grade}")]
            chosen = matching[0] if matching else max(grades, key=lambda f: _grade_of(f.name))
        result.setdefault(chosen.factor_type, []).append(chosen.name)
    return result


def imagine_candidates(preset, tpl):
    """プリセットの条件（レア度・凸）で絞ったイマジンの候補（`"名前"` か `"名前:凸"`）。

    出発点で装備しているイマジンは、レア度の条件に合わなくても候補に残す。`imagine_excluded` に
    書いたイマジンは（出発点で装備していても）候補にしない。
    """
    start = {imagine_name(n) for n in preset.start.skills if imagine_name(n) in tpl.imagines}
    rarities = preset.imagine_rarities
    excluded = {imagine_name(n) for n in preset.imagine_excluded}
    names = [
        name for name in tpl.imagines
        if name not in excluded and (
            name in start or rarities is None
            or find_imagine(name, tpl.job.season.imagines).rarity in rarities)
    ]
    return tuple(with_refine(name, preset.imagine_refines) for name in names)


def with_refine(name, refines):
    """凸の指定があれば `"名前:凸"` にする（無ければ名前のまま＝5凸）。"""
    name = imagine_name(name)
    refine = refines.get(name)
    return name if refine is None else f"{name}:{refine}"


def start_spec(preset):
    """プリセットの出発点に、イマジンの凸の指定を反映したもの。"""
    tpl = template(preset.start.template)
    if not preset.imagine_refines:
        return preset.start
    return preset.start.with_(skills=tuple(
        with_refine(n, preset.imagine_refines) if imagine_name(n) in tpl.imagines else n
        for n in preset.start.skills
    ))


def _describe(piece):
    parts = [piece.kind, "/".join(s or "-" for s in piece.sub_stats)]
    if piece.rare_stat:
        parts.append(piece.rare_stat)
    if piece.mods:
        parts.append("/".join(m or "-" for m in piece.mods))
    if piece.gem:
        parts.append(piece.gem)
    return " ".join(p for p in parts if p)


def _factor_type(name, season):
    return season.factor(name).factor_type


def empty_imagine_slots(spec):
    """空いているイマジン枠の名前（`"@imagine1"`/`"@imagine2"`）。"""
    return {name for name, slot in IMAGINE_SLOTS.items() if slot >= len(spec.imagines)}


def without_empty_imagine_slots(spec):
    """空いているイマジン枠を指す手順を取り除いたもの（無ければ spec のまま）。"""
    empty = empty_imagine_slots(spec)
    script = spec.rotation_script
    if not empty or not any(uses_any(step, empty) for step in script.steps):
        return spec
    return spec.with_(rotation=without_skills(script, empty))


def _step_triples(script):
    """手順の列の (前の手, 手, 後の手) の集合（端は None）。"""
    steps = (None, *script.steps, None)
    return set(zip(steps, steps[1:], steps[2:]))


def _base(name):
    return name.rsplit("_", 1)[0]


class Optimizer:

    # レースの段（本数）と、各段の後に次へ進める候補の数の上限（None は上限なし）。
    # 4本の予選は、明らかに悪い候補を8本まで測らずに落とすため（ローテーションの近傍は
    # 8本の段で9割以上が落ちる）。本数が少ないぶん足切りの幅は t 分布で広げてある
    # （`evaluator.t_threshold`。4本なら標準誤差の約3.3倍）ので、数では絞らない。
    STAGES = (4, 8, 32, 128)
    KEEP = (None, 12, 4)

    def __init__(self, preset, evaluator, log=print, stages=STAGES, keep=KEEP,
                 accept_z=1.0, max_rounds=3, shadow_runs=16, weight_runs=192,
                 blocks=BLOCKS, combine=False, rotation_pool=(),
                 rotation_method=DEFAULT_METHOD, objective=MEAN,
                 mastery_finalists=3, mastery_finalist_margin=0.03, mastery_screen=0.25,
                 mastery_light_rotation=3, mastery_light_steep=0.01, mastery_light_rotation_cap=8,
                 mastery_light_abilities=1, mastery_retune_rounds=4, mastery_memory_drift=0.03):
        unknown = set(blocks) - set(BLOCKS)
        if unknown:
            raise ValueError(f"Unknown blocks: {sorted(unknown)}. available: {BLOCKS}")
        self.blocks = tuple(name for name in BLOCKS if name in blocks)
        self.preset = preset
        self.evaluator = evaluator
        self.log = log
        self.stages = stages
        self.keep = keep
        # ローテーションで良い手をまとめて採用するか（_combine_rotation_moves。既定は無効）
        self.combine = combine
        # ローテーションの出発点の候補（`optimize_rotation`）。外から渡したもの（別の回・別の組で
        # 見つかったローテーション）に、この回で採用したものが足されていく
        self.rotation_pool = list(dict.fromkeys(rotation_pool))
        # ローテーションの最適化の手法（`optimizer/rotation_methods.py`）
        self.rotation_method = resolve_rotation_method(rotation_method)
        # 最適化の目的（`optimizer/objective.py`。平均か、平均を下げずに下位の平均を上げるか）
        # 手法 `concise` は、比べる値から手数ぶんを差し引く
        self.objective = replace(
            resolve_objective(objective), step_cost=self.rotation_method.step_cost)
        self.accept_z = accept_z
        self.max_rounds = max_rounds
        self.shadow_runs = shadow_runs
        self.weight_runs = weight_runs
        # マスタリースキルの差し替えで詰め直す組の数と、詰め直しの予算（`optimize_mastery`）
        self.mastery_finalists = mastery_finalists
        self.mastery_finalist_margin = mastery_finalist_margin
        self.mastery_screen = mastery_screen
        self.mastery_light_rotation = mastery_light_rotation
        self.mastery_light_steep = mastery_light_steep
        self.mastery_light_rotation_cap = mastery_light_rotation_cap
        self.mastery_light_abilities = mastery_light_abilities
        self.mastery_retune_rounds = mastery_retune_rounds
        self.mastery_memory_drift = mastery_memory_drift
        self._retuned = {}   # (出発点, 軽く) → 詰め直したもの（確認の周で同じ詰め直しを繰り返さない）
        # 組の記憶: (マスタリーの文脈, 組) → MasteryMemory（`optimize_mastery`）
        self.mastery_memory = {}
        # 最後に詰め終わったビルド（周の最後の詰めるブロックの出力。`_already_tuned`）
        self._tuned = None

        self.template = template(preset.start.template)
        self.job = self.template.job
        self.tree = AbilityTree(self.template.ability_pattern)
        self.factor_candidates = {
            factor_type: [n for n in names if n.rsplit("_", 1)[0] not in self.template.excluded_factors]
            for factor_type, names in factor_candidates(preset.factor_grade, self.template.job.season).items()
        }
        # イマジン枠の候補（プリセットのレア度・凸の条件を反映したもの）
        self.imagines = imagine_candidates(preset, self.template)
        # 出発点のローテーションが空いたイマジン枠を指していれば、その手順を除く（組めないため）
        self.start = without_empty_imagine_slots(start_spec(preset))
        # 装備の選択肢（`keep_gear` なら部位ごとに出発点の種別・品質・完成度に固定する）
        self.options = options_by_slot(self.job, preset.levels, preset.gem_grade, preset.gem_rarities,
                                       keep=self.start.equipment if preset.keep_gear else None)
        self.weights = {}
        self.history = []
        # ブロックの名前 → [シミュレーション本数, 秒]（どこに計算を使ったかの内訳）
        self.costs = {}
        # 手の記憶: レースの名前 → {手のラベル: (今のビルドとの差, 標準誤差, 本数)}
        self.memory = {}
        # 一度も出ないので直した手: (前の手, その手, 後の手)。同じ並びへ戻す近傍は作らない（`_rotation_neighbors`）
        self.dead_rotation_steps = set()
        # 記憶で手を飛ばすか（確認の周回では False）と、この周回で飛ばした数
        self.filtering = True
        self.skipped = 0
        # 直前の _choose で今のビルドより有意に良かった手 [(差, 手のラベル, spec), ...]（差の大きい順）
        self.improving = []

    # ----------------------------------------------------------------
    def run(self):
        spec = self._rounds(self.start, self.blocks)
        if "rotation" in self.blocks and self.rotation_method.starts:
            found = self.explore_rotation_starts(spec)
            if found != spec and len(self.blocks) > 1:
                # ローテーションの形が変わったので、ほかのブロックも合わせ直す
                self.log("新しいローテーションに合わせて、ほかのブロックを見直す")
                found = self._rounds(found, self.blocks)
            spec = found
        return spec

    def _rounds(self, spec, blocks):
        """`blocks` を順に回す周を、変化が無くなるまで（`max_rounds` 周まで）繰り返す。"""
        rounds = 0
        verifying = False
        # 確認の周回は max_rounds に数えない（上限の周で変化が無くなっても確認はする）
        while rounds < self.max_rounds or verifying:
            if not verifying:
                rounds += 1
            self.filtering = not verifying
            self.skipped = 0
            suffix = "（確認: 全件）" if verifying else ""
            self.log(f"== 第{rounds}周{suffix} ==")
            before = spec
            handlers = {
                "consumables": self.optimize_consumables,
                "equipment": self.optimize_equipment,
                "imagines": (self.optimize_imagines_and_branches if "branches" in self.blocks
                             else self.optimize_imagines),
                "branches": self.optimize_branches,
                "skills": self.optimize_mastery,
                "factors": self.optimize_factors,
                "imprints": self.optimize_imprints,
                "abilities": self.optimize_abilities,
                "rotation": self.optimize_rotation,
            }
            for name in blocks:
                if name == "branches" and "imagines" in blocks:
                    continue   # イマジンのブロックが一緒に回している
                simulations = self.evaluator.simulations
                started = time.time()
                spec = handlers[name](spec)
                if name == self._tuning_block():
                    self._tuned = spec
                cost = self.costs.setdefault(name, [0, 0.0])
                cost[0] += self.evaluator.simulations - simulations
                cost[1] += time.time() - started
                self.log(
                    f"  ({name}: シミュレーション {self.evaluator.simulations - simulations:,} 本・"
                    f"{(time.time() - started) / 60:.1f} 分)"
                )
            if spec == before:
                if self.filtering and self.skipped:
                    # 記憶で飛ばした手があるので、全件で局所最適かを確かめてから終える
                    self.log(f"  変化なし（記憶で {self.skipped} 件を飛ばした）。全件で確認する")
                    verifying = True
                    continue
                self.log("  変化なし。終了")
                break
            verifying = False
        return spec

    # ----------------------------------------------------------------
    def _clearly_worse(self, remembered):
        if remembered is None:
            return False
        gain, se, runs = remembered
        return gain + t_threshold(2.0, runs) * se < -SKIP_MARGIN

    def _choose(self, label, current, candidates, stages=None, keep=None):
        """レースで最良を選び、今のビルドより有意に良ければ乗り換える。

        `candidates` は spec か `(手のラベル, spec)` の並び。ラベルのある候補は手の記憶に
        載り、前に明らかに悪かった手は（確認の周回以外では）測らない。
        `stages`/`keep` を渡すとそのレースの段で測る（ローテーションの手法用。既定は `self.stages`）。
        """
        stages = self.stages if stages is None else stages
        keep = self.keep if keep is None else keep
        stages, keep = self.objective.race_stages(stages, keep)
        labeled = {}
        for candidate in candidates:
            key, spec = candidate if isinstance(candidate, tuple) else (None, candidate)
            if spec != current and spec not in labeled:
                labeled[spec] = key
        if not labeled:
            return current
        memory = self.memory.setdefault(label, {})
        total = len(labeled)
        if self.filtering:
            labeled = {
                spec: key for spec, key in labeled.items()
                if key is None or not self._clearly_worse(memory.get(key))
            }
            self.skipped += total - len(labeled)
        skipped = total - len(labeled)
        note = f"（記憶で {skipped} 件を飛ばした）" if skipped else ""
        self.log(f"  [{label}] 候補 {len(labeled)}{note}")
        if not labeled:
            return current
        measured = {}
        extra = {} if self.objective.is_raw else dict(objective=self.objective, baseline=current)
        ranked = self.evaluator.race(
            [current] + list(labeled), stages=stages, keep=keep, measured=measured, **extra,
        )
        self.improving = []
        for spec, key in labeled.items():
            if key is None or spec not in measured:
                continue
            estimate = measured[spec]
            gain, se = estimate.gain_over(self._objective_estimate(current, estimate.runs))
            memory[key] = (gain, se, estimate.runs)
            # 重ねる手は、たまたま良く出ただけの手を混ぜないよう、採用より厳しく
            # （足切りと同じ t 分布の値で）有意なものに限る。数百件の中から選ぶので、
            # 標準誤差の1倍では偶然の上振れがかなり混ざる
            if gain > t_threshold(2.0, estimate.runs) * se:
                self.improving.append((gain, key, spec))
        self.improving.sort(key=lambda item: -item[0])
        runs = stages[-1]
        current_estimate = self._objective_estimate(current, runs)
        # 平均以外の目的では、平均が下がっている候補は採らない（下位の平均で次に良いものを見る）
        for best, best_estimate in ranked:
            if best == current:
                self.log(f"  [{label}] 今のビルドが最良")
                return current
            mean_gain = self._mean_gain(best, current, runs)
            if mean_gain is None or mean_gain >= -self.objective.mean_margin:
                break
        else:
            self.log(f"  [{label}] 平均を下げない候補が無い")
            return current
        gain, se = best_estimate.gain_over(current_estimate)
        accepted = gain > self.accept_z * se
        note = "" if mean_gain is None else f"（平均 {mean_gain * 100:+.2f}%）"
        if self.objective.step_cost and best.rotation_script != current.rotation_script:
            damage, _ = self.evaluator.estimate(best, runs).gain_over(self.evaluator.estimate(current, runs))
            note += (f"（ダメージ {damage * 100:+.2f}%・手数 {complexity(current.rotation_script)}"
                     f" → {complexity(best.rotation_script)}）")
        self.log(
            f"  [{label}] 最良 {gain * 100:+.2f}% ±{se * 100:.2f}%{note}"
            + (" → 採用" if accepted else " → 有意でないので見送り")
        )
        if accepted:
            self.history.append((label, gain, se))
            return best
        return current

    def _objective_estimate(self, spec, runs):
        """目的の値で測った推定（平均の目的なら従来どおりの推定）。"""
        if self.objective.is_raw:
            return self.evaluator.estimate(spec, runs)
        return self.evaluator.estimate(spec, runs, self.objective)

    def _mean_gain(self, spec, current, runs):
        """平均以外の目的のとき、`current` に対する平均の差（割合）。平均の目的なら None。"""
        if self.objective.is_mean:
            return None
        part = self.objective.mean_part()
        gain, _ = self.evaluator.estimate(spec, runs, part).gain_over(
            self.evaluator.estimate(current, runs, part))
        return gain

    # ----------------------------------------------------------------
    # 料理・薬
    # ----------------------------------------------------------------
    def optimize_consumables(self, spec):
        """料理と薬を1つずつ選ぶ全組（ほかに負けていないもの。`useful_consumables`）をレースにかける。"""
        foods = [c.name for c in useful_consumables(FOOD, self.job)]
        potions = [c.name for c in useful_consumables(POTION, self.job)]
        candidates = [
            (("consumables", food, potion), spec.with_(consumables=(food, potion)))
            for food, potion in product(foods, potions)
        ]
        return self._choose("料理・薬", spec, candidates)

    # ----------------------------------------------------------------
    # 装備（ステータス）
    # ----------------------------------------------------------------
    def measure_weights(self, spec, verbose=True):
        deltas = dict(weighted_fields(self.options, self.job))
        for name, amount in ABILITY_STAT_DELTAS.items():
            deltas.setdefault(name, amount)
        for name in inert_fields(spec, deltas):
            deltas.pop(name)
        # 武器改造の①②（率に足すもの）は、率の空間の重みから求める（ファスト+6% は経過を変えるので
        # 影の評価で測れない。ほかも同じ形にそろえる）。④（増強）は影の評価で測る
        rate_mods = {name: rate for name in deltas if (rate := mod_rate(name)) is not None}
        for name in rate_mods:
            deltas.pop(name)
        self.log(f"  ステータスの重みを測る（{len(deltas) + len(rate_mods)} 項目）")
        weights = stat_weights(
            self.evaluator, spec, deltas,
            shadow_runs=self.shadow_runs, sim_runs=self.weight_runs,
            log=self.log if verbose else None,
        )
        for name in ABILITY_STAT_DELTAS:
            weights.setdefault(name, 0.0)
        if rate_mods:
            per_rate = RateModel(spec, weights, deltas).per_rate
            for name, (stat, amount) in rate_mods.items():
                weights[name] = per_rate[stat] * amount
                deltas[name] = 1.0
        self.weights = weights
        # 重みを測った摂動量（率の空間の予測が、同じ摂動で率の動きを割線で求めるのに使う）
        self.weight_deltas = deltas
        if not verbose:
            return weights
        for name, weight in sorted(weights.items(), key=lambda kv: -abs(kv[1] * deltas.get(kv[0], 0))):
            self.log(
                f"    {name:<22} 1あたり {weight * 100:+.6f}%"
                f"（+{deltas.get(name, 0):g} で {weight * deltas.get(name, 0) * 100:+.2f}%）"
            )
        return weights

    def optimize_equipment(self, spec, iterations=3):
        """率の空間の予測で組める一式を探した案（セット効果の段ごと＋上位）→ 1部位ずつの微調整。

        予測（`stat_model.RateModel`）は5つの生ステータスの逓減を変換式で入れてあり、
        `allocations` が部位をまたいだ組み替え（ある部位で減らしたステータスを別の部位で補う）
        まで含めて一式を探す。重みは今の点で測るので、採用したら測り直してもう一度探す。
        """
        for _ in range(iterations):
            weights = self.measure_weights(spec)
            model = RateModel(spec, weights, self.weight_deltas)
            plans = allocations(
                spec, self.options, self.job, model,
                map=self.evaluator.map, chunks=self.evaluator.workers,
            )
            for gain, pieces in plans[:6]:
                changed = [p for p, q in zip(pieces, spec.equipment) if p != q]
                self.log(
                    f"    予測 {gain * 100:+.2f}%  "
                    + "; ".join(f"{p.slot}: {_describe(p)}" for p in changed)
                )
            candidates = [spec.with_(equipment=pieces) for _, pieces in plans]
            new = self._choose("装備", spec, candidates)
            if new == spec:
                break
            spec = new
        spec = self.refine_equipment(spec)
        # 最後に採用した配分でアビリティの数値ノードの重みを揃えておく
        self.measure_weights(spec)
        return spec

    def refine_equipment(self, spec, max_iterations=12):
        """今の配分から、重みで予測した「1部位1か所」の差し替えを小さな歩幅で試す。

        一式の案（`allocate_profiles`）は重みの点数が最良の**角**へ跳ぶので、逓減の効く
        ステータスでは行き過ぎる（器用がほとんど無い所で測った重みが器用を過大に見て、
        全部位を器用にした）。そこで今の点で重みを測り直し、予測の伸びが大きい順に
        1・2・4・8… 部位ぶんだけ変えた案を作ってレースにかける。どれも採用されなければ終わり。
        """
        for _ in range(max_iterations):
            weights = self.measure_weights(spec, verbose=False)
            moves = best_moves(spec.equipment, self.options, self.job, weights)
            if not moves:
                return spec
            candidates = [
                spec.with_(equipment=apply_moves(spec.equipment, [move]))
                for move in moves[:3]
            ]
            size = 2
            while size < len(moves) * 2:
                candidates.append(
                    spec.with_(equipment=apply_moves(spec.equipment, moves[:size]))
                )
                size *= 2
            for gain, slot, piece in moves[:6]:
                self.log(f"    予測 {gain * 100:+.2f}%  {slot}: {_describe(piece)}")
            new = self._choose("装備（微調整）", spec, candidates)
            if new == spec:
                return spec
            spec = new
        return spec

    # ----------------------------------------------------------------
    # イマジン・因子パターンの分岐
    # ----------------------------------------------------------------
    def fit_factors(self, spec):
        """枠の数に合わせて因子を出し入れした変種をすべて返す。"""
        capacities = factor_capacities(spec)
        per_type = []
        types = set(capacities) | {_factor_type(n, self.job.season) for n in spec.factors}
        for factor_type in sorted(types, key=str):
            equipped = [n for n in spec.factors if _factor_type(n, self.job.season) == factor_type]
            cap = capacities.get(factor_type, 0)
            if len(equipped) > cap:
                per_type.append([tuple(c) for c in combinations(equipped, cap)])
            elif len(equipped) < cap:
                used = {_base(n) for n in equipped}
                free = [
                    n for n in self.factor_candidates.get(factor_type, [])
                    if _base(n) not in used
                ]
                need = min(cap - len(equipped), len(free))
                per_type.append([tuple(equipped) + c for c in combinations(free, need)])
            else:
                per_type.append([tuple(equipped)])
        return [
            spec.with_(factors=tuple(n for group in combo for n in group))
            for combo in product(*per_type)
        ]

    def imagine_pairs(self, spec, swap_only=False):
        """試すイマジン2枠の組。候補が少なければ全組、多ければ今の組から1枠だけ差し替えた組。

        プリセットに `imagine_slots`（2枠のレア度の組）があれば、その組を満たすものだけにし、
        候補が多くても全組を試す（`swap_only=True` なら1枠だけ差し替えた組。ランキング用）。
        """
        slots = self.preset.imagine_slots
        if slots is not None and not swap_only:
            return [pair for pair in combinations(self.imagines, 2) if self._fits_slots(pair)]
        if (slots is None and not swap_only
                and len(self.imagines) * (len(self.imagines) - 1) // 2 <= IMAGINE_PAIR_LIMIT):
            return list(combinations(self.imagines, 2))
        current = spec.imagines
        pairs = [tuple(current)]
        for index in range(len(current)):
            for other in self.imagines:
                if other in current:
                    continue
                pair = list(current)
                pair[index] = other
                if self._fits_slots(pair):
                    pairs.append(tuple(pair))
        return pairs

    def _fits_slots(self, pair):
        """2枠のレア度がプリセットの `imagine_slots` の組と一致するか（指定が無ければ常に真）。"""
        slots = self.preset.imagine_slots
        if slots is None:
            return True
        imagines = self.template.job.season.imagines
        return sorted(
            find_imagine(imagine_name(n), imagines).rarity for n in pair
        ) == sorted(slots)

    def optimize_imagines_and_branches(self, spec, *, swap_imagines=True, swap_branches=True):
        mastery = tuple(n for n in spec.skills if n not in spec.imagines)
        pairs = self.imagine_pairs(spec) if swap_imagines else [tuple(spec.imagines)]
        swapping = (self.preset.imagine_slots is not None
                    or len(pairs) != len(list(combinations(self.imagines, 2))))
        candidates = []
        # 分岐を選ばずにいる出発点（S4 の祈願心相晶）でも、今の選択は候補に残す
        space = list(self.template.factor_pattern.selection_space(spec.oath_level, spec.removed_nodes))
        if tuple(spec.factor_selections) not in space:
            space.append(tuple(spec.factor_selections))
        for imagines in pairs:
            for selections in space:
                if not swap_branches and selections != tuple(spec.factor_selections):
                    continue
                # 1枠ずつの差し替えでは、分岐は今のイマジンの組でだけ全組を試す
                if (swapping and tuple(imagines) != tuple(spec.imagines)
                        and selections != tuple(spec.factor_selections)):
                    continue
                variant = spec.with_(
                    skills=tuple(imagines) + mastery, factor_selections=selections,
                )
                candidates.extend(
                    (("imagines", tuple(imagines), selections, fitted.factors), fitted)
                    for fitted in self.fit_factors(variant)
                )
        label = ("イマジン・分岐" if swap_imagines and swap_branches
                 else "イマジン" if swap_imagines else "心相儀の分岐")
        return self._choose(label, spec, candidates)

    def optimize_imagines(self, spec):
        """イマジンの組だけを選ぶ（心相儀の分岐は今のまま。因子は組ごとに収め直す）。"""
        return self.optimize_imagines_and_branches(spec, swap_branches=False)

    def optimize_branches(self, spec):
        """心相儀の分岐だけを選ぶ（イマジンは今のまま）。"""
        return self.optimize_imagines_and_branches(spec, swap_imagines=False)

    # ----------------------------------------------------------------
    # マスタリースキル
    # ----------------------------------------------------------------
    def _mastery_moves(self, name):
        return dict(self.template.mastery_moves).get(name, ((("press", name),),))

    def mastery_swaps(self, spec):
        """枠のマスタリースキルを1つ差し替えた `(手のラベル, spec)` の並び。

        外したスキルに触れる手順は取り除く。ただし外したスキルを対象にした「待つ」は、取り除くと
        ラッシュの止めどころが無くなって周回が崩れる（ラーヴァを外すと、ラーヴァの残りまで続けていた
        ラッシュが霊火・HPを使い切るまで続く）ので、差し替えた後の装備で待てる別のスキル
        （`Template.rotation_wait_targets`）へ付け替えた案も作る（付け替え先ごとに1つ）。
        入れたスキルの手順は、外したスキルを押していた場所に置き換える案と、取り除いた後の周回の
        各位置へ1か所だけ挿す案を作る（ローテーションはその後で詰める。`optimize_mastery`）。
        """
        equipped = [n for n in spec.skills if n in self.template.mastery_skills]
        script = spec.rotation_script
        candidates = []
        for removed in equipped:
            for added in self.template.mastery_skills:
                if added in spec.skills:
                    continue
                skills = tuple(added if n == removed else n for n in spec.skills)
                variant = spec.with_(skills=skills)
                unequipped = set(self.template.mastery_skills) - set(skills)
                targets = [None] + [
                    t for t in self.template.rotation_wait_targets
                    if t not in unequipped and t != added
                ]
                for target in targets:
                    if target is not None and not any(
                        step[0] == "wait" and step[1] == removed for step in script.steps
                    ):
                        continue
                    for move in self._mastery_moves(added):
                        replaced, stripped = self._strip_skill(script, removed, move, target)
                        candidates.append((
                            ("mastery", removed, added, move, "replace", target),
                            variant.with_(rotation=replaced),
                        ))
                        # 周回の各位置へ1か所だけ挿す
                        for p in range(stripped.loop_from, len(stripped.steps) + 1):
                            inserted = stripped.replace_steps(
                                stripped.steps[:p] + tuple(move) + stripped.steps[p:],
                            )
                            context = tuple(stripped.steps[max(0, p - 1):p + 1])
                            candidates.append((
                                ("mastery", removed, added, move, "insert", context, target),
                                variant.with_(rotation=inserted),
                            ))
        # 周回に押す手が残らないもの（ラッシュしか押さない周回からラッシュを外したなど）は組めない
        return [(key, c) for key, c in candidates if _valid_script(c.rotation_script)]

    def _strip_skill(self, script, removed, move, target):
        """`removed` を外した手順の列を2つ返す: (押していた場所を `move` に置き換えたもの, 取り除いただけのもの)。

        `target` が None でなければ、`removed` を対象にした「待つ」を `target` を待つ形に付け替える
        （秒数はそのまま。その後のローテーションの最適化が詰める）。
        """
        step_map = self.template.rotation_step_skills
        replaced, stripped = [], []
        replaced_from = stripped_from = script.loop_from
        for index, step in enumerate(script.steps):
            opening = index < script.loop_from
            if step[0] in ("press", "use") and step[1] == removed:
                replaced.extend(move)
                if opening:
                    replaced_from += len(move) - 1
                    stripped_from -= 1
            elif target is not None and step[0] == "wait" and step[1] == removed:
                retargeted = (step[0], target) + tuple(step[2:])
                replaced.append(retargeted)
                stripped.append(retargeted)
            elif uses_any(step, {removed}, step_map):
                if opening:
                    replaced_from -= 1
                    stripped_from -= 1
            else:
                replaced.append(step)
                stripped.append(step)
        return (script.replace_steps(replaced, replaced_from),
                script.replace_steps(stripped, stripped_from))

    def optimize_mastery(self, spec):
        """マスタリースキルを1つ差し替える。

        差し替えた直後の案は、ローテーションもアビリティも外したスキルに合わせたままなので、
        そのまま今のビルドと比べると今の構成がほぼ必ず残る（S4 の炎舞で、ラーヴァ→バーニングギアは
        差し替えた直後 −43% だが、アビリティとローテーションを詰め直すと +8%）。そこで:

        1. 差し替えた案をすべて少ない本数で測り、組（外したスキル→入れたスキル）ごとに一番良い案を残す。
           一番良い組より `mastery_screen`（25%）以上低い組は、詰め直しても届かないとみなして落とす
           （炎舞ならラッシュ・クロスを外す組。−60〜−70% で、他の組は −25〜−45%）
        2. 残った組が `mastery_finalists` より多ければ、軽く詰め直して上位に絞る。軽い詰め直しは
           ローテーションを `mastery_light_rotation` 手（直前の手の伸びが `mastery_light_steep`（1%）以上の
           あいだは `mastery_light_rotation_cap` 手まで続ける。まだ大きく登っている組を手数で打ち切ると、
           プールの良い出発点から1〜2手で止まった組に負けて見える）・効いていないアビリティと映痕の片付け
           （`clear_dead_weight`）・アビリティを `mastery_light_abilities` 手（どれも少ない本数）。
           片付けが無いと、専用のアビリティ・映痕の多いスキル（ラーヴァ）を外す組ほど不利に見える。
           残すのは、一番良い組から `mastery_finalist_margin`（3%）以内の上位 `mastery_finalists` 組まで
           （seed ごとの結果がすべて同じ組は1つだけ。入れたスキルを押さないままの組はどれも同じ戦闘になる）。
           詰め直す前の並びは当てにならない（ラーヴァ→ギアは16組中8位だった）
        3. 残った組と今のビルドを、アビリティとローテーションの変化が無くなるまで交互に詰め直す
           （`_retune`。最大 `mastery_retune_rounds` 周）。手数で打ち切ると、崩れた所から登っている
           差し替えが不利になる（6手で打ち切ったときは、まだ1手 +1〜2% で登っていたラーヴァ→ギアが −15%）。
           今のビルドが前の周で詰め終わったままなら（`_already_tuned`）、詰め直さない
        4. 詰め直したものどうしをレースにかけ、今のビルド（を詰め直したもの）より有意に良ければ乗り換える

        **組の記憶**（`mastery_memory`）: 組ごとの結果を、マスタリーの文脈（装備しているマスタリースキル・
        イマジン・心相儀の分岐。`_mastery_context`）ごとに覚える。1で落ちた組は詰め直す前の差、2で落ちた組は
        勝った組の詰め直した後の差（上から押さえた値）、3の組は詰め直した後の差、乗り換えたときは逆向きの組に
        符号を変えた差を入れる。文脈が同じで、今のビルドの値が覚えたときから `mastery_memory_drift`（3%）
        より動いていなければ、明らかに悪かった組は測らない（どの組もそうならブロックごと省く）。
        記憶で飛ばした組は確認の周回の理由に数えない（数えると確認の周で全部をやり直し、2周目以降の
        節約が消える）。
        """
        if not self.template.mastery_skills:
            return spec
        swaps = self.mastery_swaps(spec)
        if not swaps:
            return spec
        context = self._mastery_context(spec)
        probe = self.stages[min(2, len(self.stages) - 1)]
        base_mean = self.evaluator.estimate(spec, probe).mean
        pairs = list(dict.fromkeys(key[1:3] for key, _ in swaps))
        remembered = {}
        for pair in pairs:
            entry = self._mastery_remembered(context, pair, base_mean)
            if entry is not None and self._clearly_worse((entry.gain, entry.se, entry.runs)):
                remembered[pair] = entry
        swaps = [(key, c) for key, c in swaps if key[1:3] not in remembered]
        note = f"（記憶で {len(remembered)} 組を飛ばした）" if remembered else ""
        self.log(f"  [マスタリースキル] 組 {len(pairs)}・候補 {len(swaps)}{note}")
        if not swaps:
            self.log("  [マスタリースキル] どの組も前に明らかに悪かったので省く")
            return spec
        measured = {}
        self.evaluator.race(
            [spec] + [c for _, c in swaps], stages=self.stages[:2], keep=(None,), measured=measured,
        )
        best_per_pair = {}
        for key, candidate in swaps:
            pair = key[1:3]
            if candidate not in measured:
                continue
            mean = measured[candidate].mean
            if pair not in best_per_pair or mean > best_per_pair[pair][0]:
                best_per_pair[pair] = (mean, candidate)
        if not best_per_pair:
            return spec
        # 詰め直す前の今のビルドに対する比（記憶で飛ばした組の分は覚えた比で並べる）
        raw = {pair: mean / base_mean for pair, (mean, _) in best_per_pair.items()}
        reference = max(
            list(raw.values()) + [e.raw for e in remembered.values() if e.raw is not None]
        )
        # 詰め直しても届かない組（炎舞ならラッシュかクロスを外すもの）を、詰め直す前の点数で落とす
        floor = reference * (1 - self.mastery_screen)
        screened = {pair: c for pair, (_, c) in best_per_pair.items() if raw[pair] >= floor}
        dropped = {}
        for pair, (_, candidate) in best_per_pair.items():
            if pair not in screened:
                estimate = measured[candidate]
                gain, se = estimate.gain_over(self.evaluator.estimate(spec, estimate.runs))
                dropped[pair] = (gain, se, estimate.runs)
                self._remember_pair(context, pair, gain, se, estimate.runs, base_mean, raw[pair])
        if not screened:
            return spec
        self.log(f"  [マスタリースキル] 組 {len(best_per_pair)} のうち {len(screened)} 組を詰め直す")
        # 組が多ければ、まず軽く詰め直して上位に絞る（詰め直す前の並びは当てにならない）
        losers = []
        if len(screened) > self.mastery_finalists:
            light = {
                self._retune(c, f"{pair[0]}→{pair[1]}（軽く）", light=True): pair
                for pair, c in screened.items()
            }
            ranked = self.evaluator.race(list(light), stages=self.stages[1:3], keep=(None,))
            best = ranked[0][1].mean
            # seed ごとの結果がすべて同じ組は1つだけ残す（入れたスキルを押す手がローテーションに
            # 入らなかった組は、どれも「外しただけ」の同じ戦闘になる）
            kept, seen = [], set()
            for c, estimate in ranked:
                if len(kept) >= self.mastery_finalists:
                    break
                if estimate.mean < best * (1 - self.mastery_finalist_margin):
                    break
                if estimate.values in seen:
                    continue
                seen.add(estimate.values)
                kept.append(c)
            losers = [pair for c, pair in light.items() if c not in kept]
            screened = {light[c]: c for c in kept}
            self.log(
                "  [マスタリースキル] 上位: " + "・".join(f"{r}→{a}" for r, a in screened)
            )

        if self._already_tuned(spec):
            self.log("    -- 今のビルドは前の周で詰め終わっているので詰め直さない --")
            current = spec
        else:
            current = self._retune(spec, "今のビルド")
        retuned = {}
        for pair, candidate in screened.items():
            retuned[self._retune(candidate, f"{pair[0]}→{pair[1]}")] = pair
        chosen = self._choose("マスタリースキル", current, list(retuned))
        # 組ごとの結果を記憶する（_choose の記憶はラベルの無い候補を載せないので、ここで測り直す）。
        # 記憶の基準の値は、差を測った相手＝詰め直した今のビルドのもの（詰め直す前の値にすると、
        # 詰め直しで今のビルドが3%より伸びた次の周に、記憶がすべて捨てられる）
        current_mean = self.evaluator.estimate(current, probe).mean
        for pair, (gain, se, dropped_runs) in dropped.items():
            # 足切りの差は詰め直す前の今のビルドに対するもの（詰め直した今のビルドにはさらに離れる）
            self._remember_pair(context, pair, gain, se, dropped_runs, current_mean, raw[pair])
        runs = self.stages[-1]
        self.evaluator.ensure([current] + list(retuned), runs)
        base = self.evaluator.estimate(current, runs)
        results = {}
        for candidate, pair in retuned.items():
            estimate = self.evaluator.estimate(candidate, runs)
            gain, se = estimate.gain_over(base)
            results[pair] = (gain, se)
            self._remember_pair(context, pair, gain, se, runs, current_mean, raw[pair])
            self.log(f"    {pair[0]}→{pair[1]}: 詰め直した後 {gain * 100:+.2f}% ±{se * 100:.2f}%")
        # 軽い詰め直しで負けた組は、勝った組の一番良い差で上から押さえる
        if losers and results:
            gain, se = max(results.values())
            for pair in losers:
                self._remember_pair(context, pair, gain, se, runs, current_mean, raw[pair])
        # 乗り換えたら、逆向きの組（戻す差し替え）は今測った差の逆
        if chosen != current and chosen in retuned:
            removed, added = retuned[chosen]
            gain, se = results[(removed, added)]
            self._remember_pair(
                self._mastery_context(chosen), (added, removed), -gain / (1 + gain), se / (1 + gain),
                runs, self.evaluator.estimate(chosen, probe).mean, None,
            )
        return chosen

    def _mastery_context(self, spec):
        """組の記憶が使える範囲: 装備しているマスタリースキル・イマジン・心相儀の分岐。"""
        mastery = tuple(sorted(n for n in spec.skills if n in self.template.mastery_skills))
        return mastery, tuple(spec.imagines), tuple(spec.factor_selections)

    def _remember_pair(self, context, pair, gain, se, runs, base, raw):
        self.mastery_memory[(context, pair)] = MasteryMemory(gain, se, runs, base, raw)

    def _mastery_remembered(self, context, pair, base_mean):
        """文脈が同じで、今のビルドの値が覚えたときから大きく動いていなければ、その組の記憶。"""
        entry = self.mastery_memory.get((context, pair))
        if entry is None or abs(base_mean / entry.base - 1) > self.mastery_memory_drift:
            return None
        return entry

    def _tuning_block(self):
        """周の中で最後に詰めるブロック（その出力を「詰め終わった」ビルドとして覚える）。"""
        for name in ("rotation", "abilities", "imprints"):
            if name in self.blocks:
                return name
        return None

    def _already_tuned(self, spec):
        """`spec` のスキル・アビリティ・映痕・ローテーションが、前に詰め終わったビルドと同じか。

        同じなら、マスタリーの比較のために今のビルドを詰め直しても、直前のブロックがした詰めを
        繰り返すだけになる（後のブロックがこの周でもう一度確かめる）。
        """
        tuned = self._tuned
        return tuned is not None and all(
            getattr(tuned, name) == getattr(spec, name)
            for name in ("skills", "abilities", "imprints", "rotation")
        )

    def clear_dead_weight(self, spec):
        """効いていないアビリティを外し（空いたポイントは数値ノードで埋める）、効いていない映痕を
        同じ品質の別の効果へ替える（`optimizer/dead_weight.py`）。

        マスタリースキルを差し替えた後の軽い詰め直しで使う。アビリティ・映痕のブロックを回さない
        指定（`--only`）なら、それぞれ触らない。外したアビリティが通り道ならノードは残る（`_complete`）。
        """
        abilities = "abilities" in self.blocks
        imprints = "imprints" in self.blocks and bool(spec.imprints)
        if not (abilities or imprints):
            return spec
        named = self.tree.named(spec.abilities) if abilities else frozenset()
        dead, dead_imprints = dead_weight(self.evaluator, spec, named, imprints=imprints)
        if dead:
            completed = self._complete(spec, named - dead)
            if completed is not None and completed != spec:
                self.log(f"  [効いていないアビリティ] {'・'.join(sorted(dead))} を外す")
                spec = completed
        for text in dead_imprints:
            effect = parse_imprint(text).effect.name
            moves = [(key, c) for key, c in self.imprint_moves(spec) if key[1] == effect]
            if moves:
                self.log(f"  [効いていない映痕] {text}")
                spec = self._choose("映痕（効いていないもの）", spec, moves)
        return spec

    @contextmanager
    def _isolated(self):
        """手の記憶・一度も出ない手の記録・採用の履歴・レースの段などを、この間だけ別にする（ログは字下げする）。"""
        names = ("memory", "dead_rotation_steps", "history", "filtering", "skipped", "improving",
                 "stages", "keep", "log", "_tuned")
        saved = {name: getattr(self, name) for name in names}
        log = self.log
        self.memory, self.dead_rotation_steps, self.history = {}, set(), []
        self.log = lambda message: log("    " + message)
        try:
            yield
        finally:
            for name, value in saved.items():
                setattr(self, name, value)

    def _retune(self, spec, label, light=False):
        """アビリティとローテーションを少しだけ詰め直したもの（`optimize_mastery` の比較用）。

        同じ出発点の詰め直しは1度だけ行い、結果を使い回す（変化の無かった周の後の確認の周で、
        数時間かかる詰め直しをもう一度回さないため）。

        手の記憶・一度も出ない手の記録・採用の履歴は、詰め直しの間だけ別にする（別のスキル構成で
        測った手の良し悪しを、本来の最適化へ持ち込まないため）。ローテーションの出発点は手持ちの
        ローテーション（`rotation_pool`）からも選び、見つかったローテーションはプールに残る。
        """
        cached = self._retuned.get((spec, light))
        if cached is not None:
            self.log(f"    -- 詰め直し: {label}（前の結果を使う） --")
            return cached
        start = spec
        rotation = "rotation" in self.blocks and self.template.rotation_script is not None
        self.log(f"    -- 詰め直し: {label} --")
        with self._isolated():
            self.filtering = False
            if light:
                # 軽く: 少ない本数で、ローテーションを数手（取り除く手順も省く）・効いていない
                # アビリティと映痕の片付け・アビリティを数手
                self.stages, self.keep = self.stages[:2], (None,)
            if light:
                if rotation:
                    spec = self.optimize_rotation(
                        spec, max_iterations=self.mastery_light_rotation, prune=False,
                        steep=self.mastery_light_steep, steep_cap=self.mastery_light_rotation_cap)
                # 片付けはローテーションを詰めた後に行う（差し替えた直後の崩れたローテーションでは、
                # 押されなくなった手に頼るアビリティまで効いていないと判定される。外しすぎた分は
                # 次のアビリティの手が足し戻せる）
                spec = self.clear_dead_weight(spec)
                if "abilities" in self.blocks and self.mastery_light_abilities:
                    spec = self.optimize_abilities(spec, max_iterations=self.mastery_light_abilities)
            else:
                # 変化が無くなるまで、アビリティとローテーションを交互に詰める（途中で打ち切ると、
                # 崩れた所から登っている差し替えが、詰め終わった今のビルドに負けて見える）
                for _ in range(self.mastery_retune_rounds):
                    before = spec
                    if "imprints" in self.blocks:
                        spec = self.optimize_imprints(spec)
                    if "abilities" in self.blocks:
                        spec = self.optimize_abilities(spec)
                    if rotation:
                        spec = self.optimize_rotation(spec)
                    if spec == before:
                        break
        self._retuned[(start, light)] = spec
        return spec

    # ----------------------------------------------------------------
    # 因子
    # ----------------------------------------------------------------
    def optimize_factors(self, spec):
        candidates = []
        for index, name in enumerate(spec.factors):
            used = {_base(n) for n in spec.factors}
            for other in self.factor_candidates.get(_factor_type(name, self.job.season), []):
                if _base(other) in used:
                    continue
                factors = list(spec.factors)
                factors[index] = other
                candidates.append((("factor", name, other), spec.with_(factors=tuple(factors))))
            # 同じ因子のグレード違い（出発点が低いグレードのとき）
            for other in self.factor_candidates.get(_factor_type(name, self.job.season), []):
                if _base(other) == _base(name) and other != name:
                    factors = list(spec.factors)
                    factors[index] = other
                    candidates.append((("factor", name, other), spec.with_(factors=tuple(factors))))
        return self._choose("因子", spec, candidates)

    # ----------------------------------------------------------------
    # 映痕
    # ----------------------------------------------------------------
    def imprint_effects(self):
        """候補にする映痕の効果（効かないことが分かっているもの——被ダメージにだけ効くもの・
        ジョブの属性と違う属性攻撃力——は除く）。"""
        return [
            effect for effect in IMPRINT_EFFECTS
            if effect.kind != "none"
            and not (effect.kind == "element_atk" and effect.target != self.job.element)
        ]

    def imprint_moves(self, spec):
        """映痕を1つ（同じものが複数あれば全部も）同じ種類の別の効果へ替えた候補。

        映痕の値は乱数で決まるので、替えた先の値は外した映痕と同じ品質（不朽の値に対する割合）にする。
        同じ種類どうしで替えるので回路には必ず収まる。並びは整えて、同じ組を別の候補にしない。
        """
        effects = self.imprint_effects()
        counts = {}
        for text in spec.imprints:
            counts[text] = counts.get(text, 0) + 1
        moves = []
        for text, count in counts.items():
            old = parse_imprint(text)
            ratio = old.value / old.effect.max_value
            for effect in effects:
                if effect.category != old.effect.category or effect is old.effect:
                    continue
                new = f"{effect.name}:{effect.max_value * ratio:.6g}"
                for n in sorted({1, count}):
                    imprints = list(spec.imprints)
                    for _ in range(n):
                        imprints.remove(text)
                    imprints += [new] * n
                    key = ("imprint", old.effect.name, effect.name, "all" if n == count > 1 else 1)
                    moves.append((key, spec.with_(imprints=tuple(sorted(imprints)))))
        return moves

    def optimize_imprints(self, spec, max_iterations=8):
        """映痕を、同じ種類の別の効果へ1つ（または同じもの全部）ずつ替えて登る。"""
        if not spec.imprints:
            return spec
        for _ in range(max_iterations):
            new = self._choose("映痕", spec, self.imprint_moves(spec))
            if new == spec:
                return spec
            spec = new
        return spec

    # ----------------------------------------------------------------
    # アビリティ
    # ----------------------------------------------------------------
    def _node_value(self, node_id):
        ability = self.tree.nodes[node_id].ability
        field = getattr(ability, "field", None)
        if field is None:
            return 0.0
        return self.weights.get(field, 0.0) * ability.amount

    def _complete(self, spec, named, forbidden=frozenset()):
        nodes = self.tree.complete(named, self._node_value, forbidden)
        return None if nodes is None else spec.with_(abilities=nodes)

    def _without(self, spec, named, node_id):
        """`node_id` を外して道にも使わずに組み直したもの（`AbilityTree.without`）。
        戻り値は `(一緒に外した名前付きノードの集合, ビルド)`（組めなければビルドは None）。"""
        lost, nodes = self.tree.without(named, node_id, self._node_value)
        return lost, (None if nodes is None else spec.with_(abilities=nodes))

    def optimize_abilities(self, spec, max_iterations=6):
        """名前付きのアビリティの集合を1つ外す/足す/入れ替える手と、1つを**道にも使わずに外す**手
        （`detour`。それにしか行けないものも一緒に外れ、道が別の系統へ替わる）で登る。

        `detour` が無いと、同じ道に名前付きの死にノードが2つ並んだときに抜けられない——炎舞で
        ラーヴァを外した後の「クリムゾンインパクト［連撃］→炎舞エリア・迅速→墜炎ノ舞・弐式」は、
        片方を外してももう片方が同じ道を要り（何も変わらない）、炎舞［集中］の道へ替えるには
        2つとも外す必要がある（［集中］の道に替えて +1.8%）。

        数値ノードの埋め方・合流の道の選び方（`AbilityTree.complete`）は重み（`self.weights`）で決まる。
        重みは装備のブロックが測るので、装備のブロックを回さないとき（`--only abilities` など）はここで測る
        （測らないと点数がすべて0になり、数値ノードは名前の順で決まる）。
        """
        if not self.weights:
            self.measure_weights(spec)
        for _ in range(max_iterations):
            named = self.tree.named(spec.abilities)
            others = [n for n in self.tree.named_nodes() if n not in named]
            moves = [(("remove", a), named - {a}) for a in named]
            moves += [(("add", b), named | {b}) for b in others]
            moves += [(("swap", a, b), (named - {a}) | {b}) for a in named for b in others]
            moves.append((None, named))   # 数値ノードの詰め直しだけ（記憶に載せない）
            candidates = [(key, self._complete(spec, move)) for key, move in moves]
            candidates = [(key, c) for key, c in candidates if c is not None]
            seen = {c for _, c in candidates}
            for a in sorted(named):
                _, detour = self._without(spec, named, a)
                if detour is not None and detour not in seen:
                    seen.add(detour)
                    candidates.append((("detour", a), detour))
            new = self._choose("アビリティ", spec, candidates)
            if new == spec:
                return spec
            spec = new
        return spec

    # ----------------------------------------------------------------
    # ローテーション
    # ----------------------------------------------------------------
    def _rotation_stages(self):
        return self.rotation_method.race_stages(self.stages, self.keep)

    def optimize_rotation(self, spec, max_iterations=None, prune=True, steep=None, steep_cap=None):
        """手順の列を1か所ずつ変えた候補をレースにかけ、採用されなくなるまで繰り返す。

        近傍の広さ・レースの段・仕上げは手法（`self.rotation_method`）で決まる。仕上げの
        しきい値の格子探索（`precise`）・待つ条件の総当たり（`compose`。`prune=False` の軽い詰め直しでは
        行わない）で採用があれば、構造が変わりうるので山登りへ戻る。
        アビリティの数値ノードを揃えるのに使う重み（`self.weights`）は読まない。

        `steep`（割合）を渡すと、`max_iterations` 手を使い切っても、直前に採用した手の伸びが
        `steep` 以上のあいだは `steep_cap` 手まで続ける（マスタリースキルの軽い詰め直しで、
        まだ大きく登っている組を手数で打ち切らないため）。
        """
        if self.template.rotation_script is None:
            return spec
        method = self.rotation_method
        stages, keep = self._rotation_stages()
        if max_iterations is None:
            max_iterations = method.max_iterations
        spec = self._seed_rotation(spec)
        limit = max_iterations if steep is None else max(max_iterations, steep_cap or max_iterations)
        for iteration in range(limit):
            if iteration >= max_iterations and not (
                self.history and self.history[-1][0] == "ローテーション"
                and self.history[-1][1] >= steep
            ):
                break
            candidates = [
                (key, spec.with_(rotation=script))
                for key, script in self._rotation_neighbors(spec.rotation_script, spec).items()
            ]
            new = self._choose("ローテーション", spec, candidates, stages, keep)
            if new == spec:
                if method.line_points:
                    new = self.line_search_rotation(spec)
                elif method.compose and prune:
                    new = self.search_wait_conditions(spec)
                if new == spec:
                    break
                spec = new
                continue
            spec = self._combine_rotation_moves(new) if self.combine else new
        if prune:
            spec = self.prune_rotation(spec)
        self._remember_rotation(spec.rotation_script)
        return spec

    def line_search_rotation(self, spec):
        """しきい値1つずつを広い格子で動かした候補をレースにかける（変わらなくなるまで）。"""
        method = self.rotation_method
        stages, keep = self._rotation_stages()
        for _ in range(method.line_rounds):
            candidates = [
                (key, spec.with_(rotation=script))
                for key, script in threshold_grid(
                    spec.rotation_script, method.threshold_deltas(), method.line_points,
                )
            ]
            new = self._choose("ローテーション（しきい値）", spec, candidates, stages, keep)
            if new == spec:
                break
            spec = new
        return spec

    def search_wait_conditions(self, spec):
        """周回の「待つ」1つを、部品3つまでで書ける条件のすべてに替えた候補をレースにかける。"""
        candidates = [
            (key, spec.with_(rotation=script))
            for key, script in enumerated_waits(spec.rotation_script, self._condition_atoms(spec))
        ]
        stages, keep = self._rotation_stages()
        return self._choose("ローテーション（条件の総当たり）", spec, candidates, stages, keep)

    def _seed_rotation(self, spec):
        """ローテーションの出発点を、手持ちの良いローテーション（`rotation_pool`）から選び直す。

        ローテーションは1手ずつ登るので、途中で1手違うと別の局所最適に行き着く（同じ組を最初から
        最適化し直すと、前の回のローテーションを当てるだけで +1.8% 良かった）。別の回・別の組・
        この回の前の周で見つかったものを、今の装備・イマジンのまま測って、有意に良ければそこから登る。
        """
        current = spec.rotation_script
        candidates = [
            spec.with_(rotation=script) for script in self.rotation_pool
            if script != current
            and not any(self._uses_unequipped(step, spec) for step in script.steps)
            and not (self.preset.no_auto_assist and _adds_auto_assist(script, current))
        ]
        if not candidates:
            return spec
        stages, keep = self._rotation_stages()
        return self._choose("ローテーション（出発点）", spec, candidates, stages, keep)

    def rotation_starts(self, spec):
        """別に登ってみる出発点 `[(名前, RotationScript), ...]`（`explore_rotation_starts`）。

        - 今の周回を2周ぶんに並べたもの: 結果は同じだが、1周目と2周目で違う手にできるようになる
          （周回が `DOUBLED_CYCLE_LIMIT` 手より長ければ作らない。すでに2周ぶんのことが多く、近傍も増えすぎる）
        - テンプレートの骨組み（`Template.rotation_starts`）。装備していないスキルの手は除く

        手数を差し引く手法（`concise`）では、2周ぶんの代わりに今の周回から取り出した1周（`_best_laps`）を使い、
        骨組みも1周ぶんにする。
        """
        current = spec.rotation_script
        starts = []
        concise = bool(self.objective.step_cost)
        if concise:
            starts += self._best_laps(spec)
        elif 0 < len(current.cycle) <= DOUBLED_CYCLE_LIMIT:
            starts.append(("2周ぶん", RotationScript(current.steps + current.cycle, current.loop_from)))
        for index, script in enumerate(self.template.rotation_starts, start=1):
            if concise:
                script = one_lap(script)
            starts.append((f"骨組み{index}", without_skills(
                script, self._unequipped(spec), self.template.rotation_step_skills)))
        return [
            (label, script) for label, script in starts
            if script != current and _valid_script(script)
            and not (self.preset.no_auto_assist and _adds_auto_assist(script, current))
        ]

    def _best_laps(self, spec):
        """今の周回から取り出した1周（`rotation_search.laps`）のうち、そのまま回して一番良いもの。"""
        found = {spec.with_(rotation=script): script for script in laps(spec.rotation_script)}
        if not found:
            return []
        stages, keep = self._rotation_stages()
        best, _ = self.evaluator.race(list(found), stages=stages[:3], keep=keep[:2])[0]
        return [("1周ぶん", found[best])]

    def explore_rotation_starts(self, spec):
        """別の出発点からもローテーションだけを登り、有意に良ければ乗り換える。

        1手ずつ登るので、今のローテーションから2手以上同時に変えないと良くならない形には届かない。周ごとに違う手を
        押す形と、クロスをチャージが無ければ待たずに飛ばす形がそうだった（手の候補には足りている）。
        登る間は手の記憶と手持ちのローテーション（`rotation_pool`）を空にする——手持ちがあると、登り始める前に
        今のローテーションへ戻ってしまう（`_seed_rotation`）。
        """
        if self.template.rotation_script is None:
            return spec
        pool, found = self.rotation_pool, []
        for label, script in self.rotation_starts(spec):
            self.log(f"== 別の出発点から登る: {label} ==")
            with self._isolated():
                self.rotation_pool = []
                try:
                    found.append(self._rounds(spec.with_(rotation=script), ("rotation",)))
                finally:
                    self.rotation_pool = pool
            self._remember_rotation(found[-1].rotation_script)
        if not found:
            return spec
        stages, keep = self._rotation_stages()
        return self._choose("ローテーション（別の出発点）", spec, found, stages, keep)

    def _remember_rotation(self, script):
        if script not in self.rotation_pool:
            self.rotation_pool.append(script)

    def prune_rotation(self, spec, runs=None, probe_runs=PRUNE_PROBE_RUNS):
        """一度も出ない手と、結果をほとんど変えない手を取り除く。

        **一度も出ない手**: seed 0..probe_runs-1 のどれでも使用が受理されなかった押す/即押しの手
        （`rotation_script.probe_steps`）は、差に関係なく抜く。「押す」は出るまで待つ手で、出ないなら待たずに
        飛ばす（待っている間に出ないと分かればそこで諦める）ので、待ちとしても当てにしない（以前は3秒まで
        待ったので、出ない「押す」が待ちとして働き、同じスキルの「待つ（残り0秒まで）」に置き換えていた）。

        **結果をほとんど変えない手**（レースは有意に良い手しか採用しないので、削っても
        差がほぼ0の手——リキャスト中で空振りする「即押し」、直後の「押す」が待つので意味の無い
        「待つ」、開幕のわずかしか効かないブレイズスイング——は残ったままになる）。

        1手ずつ抜いた案を seed 0..runs-1（既定は手法の `prune_runs`）で測り、**抜いた差の平均が −`PRUNE_MARGIN` 以上**で、
        差の下限（seed ごとの差で、差 − t×標準誤差）が −`SKIP_MARGIN` 以上の手を抜く（下限の条件は、
        ばらつきの大きい手を平均だけで抜かないため）。**それまでで一番良かったローテーション**に対しても
        同じ基準を満たすものだけにする——取り除く前と比べると、同時に抜いた手の得（抜くと良くなる手も
        ここで抜ける）が別の手の損を隠してしまう。まとめて抜いて基準を満たせば一度に、満たさなければ
        抜いて一番良い手を1つずつ抜く。周回は空にしない。

        抜ける手が無くなったら、**結果をほとんど変えない条件**を同じ基準で外す（`("if", 条件, 手順)` を
        手順だけにする）。条件を外す手は登る途中の近傍にもあるが、有意に良くなければ採用されないので、
        効いていない条件が残る（3分間の人型2の最適解で、ロローラだけの入れ直しに付いた「霊火100以上」は
        外しても +0.005% ±0.007% だった。出発点の条件の名残り）。手順ごと抜く方を先に試す。
        手法が条件を組み立てるもの（`compose`）なら、最後に、組んだ条件の中の部品も同じ基準で外す。
        """
        if self.template.rotation_script is None:
            return spec
        if runs is None:
            runs = self.objective.prune_runs(self.rotation_method.prune_runs)
        best = None
        threshold = t_threshold(2.0, runs)

        def negligible(variant, base):
            gain, se = self.evaluator.estimate(variant, runs).gain_over(
                self.evaluator.estimate(base, runs)
            )
            if not (gain >= -PRUNE_MARGIN and gain - threshold * se >= -SKIP_MARGIN):
                return False
            if self.objective.is_mean:
                return True
            # 平均以外の目的では、その目的の値（下位の平均）も下げない
            objective_gain, _ = self._objective_estimate(variant, runs).gain_over(
                self._objective_estimate(base, runs)
            )
            return objective_gain >= -OBJECTIVE_PRUNE_MARGIN

        while True:
            script = spec.rotation_script
            fixed = self.replace_dead_steps(spec, probe_runs)
            if fixed is not None:
                spec = fixed
                best = None   # 直すのは決まりなので、損の基準はここから測り直す
                continue
            variants = {}
            for index in range(len(script.steps)):
                loop_from = script.loop_from - (1 if index < script.loop_from else 0)
                steps = script.steps[:index] + script.steps[index + 1:]
                if len(steps) <= loop_from:
                    continue
                variants[index] = spec.with_(rotation=script.replace_steps(steps, loop_from))
            unwrapped = {
                index: spec.with_(rotation=script.replace_steps(
                    script.steps[:index] + (step[2],) + script.steps[index + 1:], script.loop_from,
                ))
                for index, step in enumerate(script.steps) if step[0] == "if"
            }
            self.evaluator.ensure([spec, *variants.values(), *unwrapped.values()], runs)
            if best is None or (
                self.evaluator.estimate(spec, runs).mean > self.evaluator.estimate(best, runs).mean
            ):
                best = spec
            idle = [
                index for index, variant in variants.items()
                if negligible(variant, spec) and negligible(variant, best)
            ]
            if not idle:
                loose = [
                    index for index, variant in unwrapped.items()
                    if negligible(variant, spec) and negligible(variant, best)
                ]
                if not loose:
                    shorter = self._simplify_condition(spec, best, runs, negligible)
                    if shorter is None:
                        return spec
                    spec = shorter
                    continue
                chosen = max(loose, key=lambda i: self.evaluator.estimate(unwrapped[i], runs).mean)
                self.log("  [ローテーション] 結果をほとんど変えない条件を 1 つ外した")
                spec = unwrapped[chosen]
                continue
            removed =[i for i in range(len(script.steps)) if i not in idle]
            loop_from = sum(1 for i in removed if i < script.loop_from)
            if len(idle) > 1 and len(removed) > loop_from:
                together = spec.with_(rotation=script.replace_steps(
                    [script.steps[i] for i in removed], loop_from,
                ))
                self.evaluator.ensure([together], runs)
                if negligible(together, best):
                    self.log(f"  [ローテーション] 結果をほとんど変えない手を {len(idle)} つ取り除いた")
                    spec = together
                    continue
            chosen = max(idle, key=lambda i: self.evaluator.estimate(variants[i], runs).mean)
            self.log("  [ローテーション] 結果をほとんど変えない手を 1 つ取り除いた")
            spec = variants[chosen]

    def _simplify_condition(self, spec, best, runs, negligible):
        """組んだ条件（`and`/`or`）の中の、外しても結果のほとんど変わらない部品を1つ外したもの（無ければ None）。"""
        if not self.rotation_method.compose:
            return None
        script = spec.rotation_script
        variants = []
        for index, step in enumerate(script.steps):
            if step[0] in ("wait_until", "if"):
                variants += [
                    spec.with_(rotation=script.replace_steps(
                        script.steps[:index] + ((step[0], shorter) + step[2:],) + script.steps[index + 1:],
                        script.loop_from,
                    ))
                    for shorter in simplified(step[1])
                ]
        self.evaluator.ensure(variants, runs)
        idle = [v for v in variants if negligible(v, spec) and negligible(v, best)]
        if not idle:
            return None
        self.log("  [ローテーション] 条件の中の、結果をほとんど変えない部品を 1 つ外した")
        return max(idle, key=lambda v: self.evaluator.estimate(v, runs).mean)

    def replace_dead_steps(self, spec, probe_runs=PRUNE_PROBE_RUNS):
        """一度も出ない手を直したローテーション（直す手が無ければ None）。

        どれも抜く（「押す」は出るまで待つ手で、出ないなら待たずに飛ばすか、待っている間に出ないと
        分かって諦めるかなので、待ちとしても当てにしない）。周回は空にしない。

        直した手は、直した後の並びでの前後の手と一緒に `dead_rotation_steps` に覚え、以後の近傍で
        同じ所へ戻さない。登る途中では、出ない手でもイベントの順番が変わるだけで +0.01〜0.05% と
        「有意に」良く出ることがあり、3分間の人型2の最適化で、周の終わりに抜いた3手を次の周で
        また足す、を3周続けていた（2周ぶん約10分の無駄）。
        """
        script = spec.rotation_script
        dead = set(self._dead_steps(spec, probe_runs))
        if not dead:
            return None
        steps, loop_from, kept = [], 0, []
        for index, step in enumerate(script.steps):
            if index in dead:
                continue
            steps.append(step)
            kept.append(index)
            if index < script.loop_from:
                loop_from += 1
        if len(steps) <= loop_from:
            return None
        for index in dead:
            # 前後の手は直した後の並びで見る
            before = sum(1 for i in kept if i < index) - 1
            after = before + 1
            self.dead_rotation_steps.add((
                steps[before] if before >= 0 else None,
                script.steps[index],
                steps[after] if after < len(steps) else None,
            ))
        self.log(f"  [ローテーション] 一度も出ない手を抜いた（{len(dead)}）")
        return spec.with_(rotation=script.replace_steps(steps, loop_from))

    def _dead_steps(self, spec, runs):
        """seed 0..runs-1 のどれでも使用が受理されなかった押す/即押しの手の番号。"""
        from optimizer.evaluator import fired_steps
        from scenarios.rotation_script import is_probed

        fired = fired_steps(spec, range(runs))
        return [
            index for index, step in enumerate(spec.rotation_script.steps)
            if is_probed(step) and index not in fired
        ]

    def _unequipped(self, spec):
        """マスタリースキルの候補のうち装備していないものと、空いているイマジン枠（`"@imagine2"` など）。

        どちらもローテーションで触れられない（空いた枠を指す手順はローテーションを組めない）。
        """
        return (set(self.template.mastery_skills) - set(spec.skills)) | empty_imagine_slots(spec)

    def _rewards_basic_use(self, spec):
        """通常攻撃を押したこと自体に効果のあるビルドか（`Modifier.rewards_basic_use`。通常攻撃キャンセルの手を試すか）。"""
        from engine.modifier_sources import character_modifiers
        from optimizer.spec import build_character

        # 効果の出どころ（心相儀・因子・映痕・アビリティ）だけで覚える（ローテーション・装備が変わっても同じ）
        key = (spec.template, spec.factor_selections, spec.oath_level, spec.removed_nodes, spec.factors,
               spec.imprints, spec.abilities)
        cache = self.__dict__.setdefault("_basic_use_cache", {})
        if key not in cache:
            character = build_character(spec)
            cache[key] = any(m.rewards_basic_use for m in character_modifiers(character).modifiers)
        return cache[key]

    def _uses_unequipped(self, step, spec):
        return uses_any(step, self._unequipped(spec), self.template.rotation_step_skills)

    def _rotation_parts(self, spec):
        """挿し込む手順と、付ける条件の候補（ビルドで意味の無いものを除いたもの）。

        装備していないスキルに触れるものは除く（`spec` が None なら除かない）。
        """
        unequipped = set() if spec is None else self._unequipped(spec)
        step_map = self.template.rotation_step_skills
        moves = [m for m in self.template.rotation_moves
                 if not any(uses_any(step, unequipped, step_map) for step in m)]
        conditions = [c for c in self.template.rotation_conditions if not uses_any(c, unequipped)]
        if spec is not None and not self._rewards_basic_use(spec):
            moves = [m for m in moves if not any(step[0] == "basic_cancel" for step in m)]
        if self.preset.no_auto_assist:
            # オートアシストを新しく足さない（`--no-auto-assist`）。出発点にある手はそのまま残る
            moves = [m for m in moves if not any(step[0] == "auto_assist" for step in m)]
        if spec is not None and "crimson_flame_flash" not in spec.abilities:
            # 最後の一撃はアビリティ「炎舞一閃」が無ければ派生しない
            moves = [m for m in moves if ("final_strike",) not in m]
            conditions = [c for c in conditions if c != ("final_strike_ready",)]
        if spec is not None and "crimson_cross_rush" not in spec.abilities:
            # クロスラッシュはアビリティが無ければ付かず、残りを見る条件に意味が無い
            moves = [m for m in moves if not any(uses_any(step, {"cross_rush"}) for step in m)]
            conditions = [c for c in conditions if not uses_any(c, {"cross_rush"})]
        return moves, conditions

    def _condition_atoms(self, spec):
        """条件を組み立てる部品（手法 `compose`）。装備・アビリティが同じ間は使い回す。"""
        from optimizer.spec import build_character

        key = (spec.template, spec.skills, spec.abilities)
        cache = self.__dict__.setdefault("_condition_atoms_cache", {})
        if key not in cache:
            moves, conditions = self._rotation_parts(spec)
            cache[key] = condition_atoms(build_character(spec), spec.abilities, moves, conditions)
        return cache[key]

    def _rotation_neighbors(self, script, spec=None):
        """ローテーションの近傍（ラベル → 手順の列）。一度も出ないので直した手を、同じ前後の間へ戻すものは除く。"""
        method = self.rotation_method
        unequipped = set() if spec is None else self._unequipped(spec)
        moves, conditions = self._rotation_parts(spec)
        neighbors = labeled_rotation_neighbors(
            script, moves,
            [t for t in self.template.rotation_wait_targets if t not in unequipped],
            conditions=conditions if method.conditions else (),
            deltas=method.threshold_deltas(),
        )
        if method.compose and spec is not None:
            known = {candidate for _, candidate in neighbors}
            neighbors += [
                (key, candidate) for key, candidate
                in composed_neighbors(script, self._condition_atoms(spec)) if candidate not in known
            ]
        # 「入れ直す」の対象を枠へ替える手（`_imagine_target_changes`）は空いた枠も指すので除く
        empty = set() if spec is None else empty_imagine_slots(spec)
        if empty:
            neighbors = [
                (key, candidate) for key, candidate in neighbors
                if not any(uses_any(step, empty) for step in candidate.steps)
            ]
        if not self.dead_rotation_steps:
            return dict(neighbors)
        # 今の手順にすでにある並びは除く理由にしない（出発点の選び直しで戻ってきた場合など、
        # そうしないと近傍がすべて消える）
        allowed = _step_triples(script)
        return {
            key: candidate for key, candidate in neighbors
            if not any(
                triple in self.dead_rotation_steps and triple not in allowed
                for triple in _step_triples(candidate)
            )
        }

    def _apply_rotation_moves(self, script, keys, spec=None):
        """手のラベルを順に当てた手順の列（当てられない手があれば None）。

        ラベルは前後の手の並びで付いているので、別の場所を変えた後の手順の列にも同じ変更を
        当て直せる。重ねた手どうしが近すぎて並びが変わっていれば、その手はもう当てられない。
        """
        for key in keys:
            script = self._rotation_neighbors(script, spec).get(key)
            if script is None:
                return None
        return script

    def _combine_rotation_moves(self, adopted):
        """採用した手に、同じレースで有意に良かった他の手を重ねた案を試す。

        ローテーションの近傍は約240〜400件あり、1手採用するたびに全部を測り直すのが最も重い。
        同じレースで良かった手の多くは、離れた場所の独立した改善なので、まとめて採用できれば
        測り直しの回数が減る。重ねた案は採用した直後のビルドと比べ、有意に良いときだけ乗り換える
        （手どうしが打ち消し合う場合は採用しない）。

        **既定では使わない**（`combine=True` / `optimize.py --combine` のときだけ）。炎舞の270
        プリセットで、シミュレーションは約25%減った（48,476 → 35,456本）が、最終結果が約1%低い
        局所最適で止まった（153.09M → 151.57M。重ねる手の基準を標準誤差の1倍にしても t 分布の
        値にしても同じ）。大きく進んだぶん、1手ずつ登る道で見つけていた挿入を通らなくなる。
        """
        others = [
            key for _, key, spec in self.improving if spec != adopted
        ][:MAX_COMBINED_MOVES]
        if not others:
            return adopted
        script = adopted.rotation_script
        combos = []
        # 良い順に1つずつ足していく案と、最良の手に1つだけ足す案
        for count in range(1, len(others) + 1):
            combos.append(tuple(others[:count]))
        combos.extend((key,) for key in others[1:])
        candidates = []
        for keys in dict.fromkeys(combos):
            combined = self._apply_rotation_moves(script, keys, adopted)
            if combined is not None:
                candidates.append(adopted.with_(rotation=combined))
        if not candidates:
            return adopted
        self.log(f"  [ローテーション（まとめて）] 良かった手 {len(others)} 個を重ねる")
        stages, keep = self._rotation_stages()
        return self._choose("ローテーション（まとめて）", adopted, candidates, stages, keep)


def final_comparison(evaluator, start, best, runs=256):
    start_estimate = evaluator.estimate(start, runs)
    best_estimate = evaluator.estimate(best, runs)
    gain, se = best_estimate.gain_over(start_estimate)
    return start_estimate, best_estimate, gain, se


def _auto_assist_steps(script):
    """手順の列（`if` などの中も）にあるオートアシストの手の集まり。"""
    found = set()

    def walk(item):
        if isinstance(item, tuple):
            if item and item[0] == "auto_assist":
                found.add(item)
            else:
                for part in item:
                    walk(part)

    for step in script.steps:
        walk(step)
    return found


def _adds_auto_assist(script, current):
    """`script` が `current` に無いオートアシストの手を持つか（`--no-auto-assist` でプールから除く）。"""
    return not _auto_assist_steps(script) <= _auto_assist_steps(current)
