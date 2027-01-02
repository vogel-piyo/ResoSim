"""候補ビルドの評価（並列実行・キャッシュ・レース）。

評価値は `Scenario.mean()` と同じもの——seed 0..N-1 の「ダメージだけ期待値・出来事は乱択」
（`Simulator(expected_damage=True, sample_events=True)`）の合計ダメージの平均。

**この値は候補どうしの差に対してかなり騒がしい。** 閾値つきの出来事（幻夢の断罪・火焔奥義の
短縮・ラッシュの支払い）が連鎖するので、同じ seed でもビルドが少し違えば乱数の消費順が
ずれて別の経過になり、seed を揃えても差の分散はほとんど減らない（万能+1000 で1本道が
−0.9% になる例があった）。そこで候補の比較は**レース**で行う: 全候補を少ない本数で測り、
最良から統計的に明らかに劣るものを落として、残ったものだけ本数を増やす。

**差は同じ seed どうしの対で測る。** 乱数は用途ごとの流れに分かれていて
（`engine/random_streams.py`）、ビルドが少し違っても同じ出来事に同じ乱数が当たるので、
seed ごとの差は1本ごとの値よりずっとばらつかない（ステータスの小さな変更で相関0.96、
ローテーションの1か所の変更でも0.73）。そのため標準誤差を独立として合成せず、
seed ごとの差の標準偏差から求める（`Estimate.gain_over` / `paired_standard_error`）。
候補はどれも seed 0..N-1 で測るので、対は常に揃っている。

1本 0.2秒ほどかかるので、ワーカープロセスで並列に回す（`workers`）。
"""

import math
import os
import statistics
from functools import lru_cache
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from engine.simulator import Simulator
from optimizer.spec import (
    battle_duration, battle_setup, battle_target, build_character, build_rotation, template,
)


def run_seeds(spec, seeds):
    """1つの候補を指定の seed で回し、seed ごとの合計ダメージを返す（ワーカーで動く）。

    Rust の戦闘（`native_sim`。`native/` をビルドした DLL）があれば、まずそれで回す（Python とビット単位で
    同じ値。約40〜80倍速い）。DLL が無い・Rust が未対応の内容を含む・`RESOSIM_NATIVE=0` のときは Python で回す。
    ローテーションの「出た手」を数えている間（`probe_steps`）は Python で回す（Rust は数えないため）。
    """
    from scenarios import rotation_script

    if rotation_script._probe is None:
        from native_sim.runner import run_seeds_native
        totals = run_seeds_native(spec, seeds)
        if totals is not None:
            return totals
    return run_seeds_python(spec, seeds)


def fired_steps(spec, seeds):
    """seed ごとに回して、一度でも使用が受理された押す/即押しの手の番号の集合を返す（`probe_steps` と同じ）。

    Rust の戦闘があればそれで数える（出た手の番号も Python と同じ）。無ければ Python で `probe_steps` の中で回す。
    """
    from native_sim.runner import run_detail_native
    from scenarios.rotation_script import probe_steps

    runs = run_detail_native(spec, seeds, probe=True)
    if runs is not None:
        return {index for run in runs for index in run["probed"]}
    with probe_steps() as fired:
        run_seeds_python(spec, seeds)
    return set(fired)


def mean_result(spec, seeds):
    """`build_scenario(spec).mean(seeds=seeds)` と同じ `MeanResult`（スキル別の内訳つき）。Rust があればそれで回す。"""
    import statistics
    from collections import defaultdict

    from native_sim.runner import run_detail_native
    from optimizer.spec import build_scenario
    from scenarios.scenario import MeanResult

    seeds = tuple(seeds)
    runs = run_detail_native(spec, seeds, detail=True)
    if runs is None:
        return build_scenario(spec).mean(seeds=seeds)
    count = len(runs)
    totals = [run["total"] for run in runs]
    damage = defaultdict(float)
    counts = defaultdict(float)
    lucky = defaultdict(float)
    luck_damage = defaultdict(float)
    for run in runs:
        for name, value, hits, lucky_hits, luck in run["skills"]:
            damage[name] += value
            counts[name] += hits
            lucky[name] += lucky_hits
            luck_damage[name] += luck
    return MeanResult(
        runs=count,
        total_damage=statistics.mean(totals),
        attack_count=statistics.mean([run["attacks"] for run in runs]),
        skill_damage={name: value / count for name, value in damage.items()},
        skill_count={name: value / count for name, value in counts.items()},
        stdev=statistics.stdev(totals) if count > 1 else 0.0,
        totals=tuple(totals),
        skill_lucky={name: value / count for name, value in lucky.items()},
        skill_luck_damage={name: value / count for name, value in luck_damage.items()},
    )


def run_seeds_python(spec, seeds):
    """`run_seeds` を Python の戦闘（`engine/`）で回す。"""
    tpl = template(spec.template)
    totals = []
    for seed in seeds:
        simulator = Simulator(
            build_character(spec), seed=seed, expected_damage=True, sample_events=True,
            target=battle_target(spec, tpl),
        )
        setup = battle_setup(spec, tpl)
        if setup is not None:
            setup(simulator)
        simulator.execute_action(build_rotation(spec))
        simulator.run(until=battle_duration(spec, tpl), from_first_hit=tpl.clock_from_first_hit)
        totals.append(simulator.result.total_damage)
    return totals


def _incomplete_beta(x, a, b):
    """正則化不完全ベータ関数 I_x(a, b)（連分数展開。Numerical Recipes の betacf）。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x > (a + 1.0) / (a + b + 2.0):
        return 1.0 - _incomplete_beta(1.0 - x, b, a)
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        for numerator in (
            m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)),
        ):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + numerator / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1.0) < 1e-12:
            break
    return front * h / a


def _t_cdf(t, df):
    tail = 0.5 * _incomplete_beta(df / (df + t * t), df / 2.0, 0.5)
    return 1.0 - tail if t >= 0 else tail


@lru_cache(maxsize=None)
def t_threshold(z, runs):
    """本数 `runs` で標準誤差を推定したとき、正規分布の `z` と同じ片側確率になる t 分布の値。

    少ない本数では標準誤差の推定そのものがぶれる（8本なら自由度7）ので、`z` 倍の標準誤差で
    足切りすると、たまたま標準誤差が小さく出た回に良い候補を落としすぎる。
    z=2 なら 8本で約2.43、32本で約2.08、128本で約2.02。
    """
    df = runs - 1
    if df < 1:
        return float("inf")
    target = statistics.NormalDist().cdf(z)
    low, high = z, z * 100
    for _ in range(100):
        middle = (low + high) / 2
        if _t_cdf(middle, df) < target:
            low = middle
        else:
            high = middle
    return high


def paired_standard_error(a, b):
    """同じ seed で測った2列の差（a - b）の平均の標準誤差。"""
    n = min(len(a), len(b))
    if n < 2:
        return float("inf")
    return statistics.stdev(x - y for x, y in zip(a[:n], b[:n])) / math.sqrt(n)


@dataclass(frozen=True)
class Estimate:
    mean: float
    stdev: float
    runs: int
    # seed 0..runs-1 ごとの値（対で比べるため）
    values: tuple = field(default=(), compare=False, repr=False)

    @property
    def standard_error(self):
        return self.stdev / math.sqrt(self.runs) if self.runs > 1 else float("inf")

    def gain_over(self, other):
        """other に対する相対的な差（割合）と、その標準誤差。

        両方が同じ本数の seed ごとの値を持っていれば、差の標準誤差は seed ごとの差から求める
        （共通乱数。モジュールの docstring 参照）。持っていなければ独立として合成する。
        """
        diff = (self.mean - other.mean) / other.mean
        if self.values and len(self.values) == len(other.values):
            se = paired_standard_error(self.values, other.values) / other.mean
        else:
            se = math.hypot(self.standard_error, other.standard_error) / other.mean
        return diff, se


# プロセスプールの代わりに並列で回す関数（`use_parallel`）
_parallel = None


def use_parallel(run_all):
    """`Evaluator.map` をプロセスプールの代わりに `run_all(fn, 引数のタプルの並び) -> 結果の並び` で回す（None で戻す）。

    プロセスを作れない Web 版で使う（`webapp/web_backend.py`）。
    """
    global _parallel
    _parallel = run_all


class Evaluator:
    """候補ごとの seed 別の結果をキャッシュし、足りない分だけ並列で回す。"""

    # 1タスクに入れる seed の数の上限（`chunk=None` のとき）。タスク数がワーカー数の
    # `TASKS_PER_WORKER` 倍に届く範囲で大きくする
    MAX_CHUNK = 4
    TASKS_PER_WORKER = 4

    def __init__(self, workers=None, chunk=None, log=None):
        self.workers = workers or max(1, (os.cpu_count() or 2) - 1)
        self.chunk = chunk
        self.log = log or (lambda message: None)
        self._pool = None
        self._cache = {}
        self._estimates = {}   # (spec, 本数, 目的) → 推定（同じ seed の値は変わらない）
        self.simulations = 0

    # ----------------------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._pool is not None:
            self._pool.shutdown()
            self._pool = None

    def map(self, fn, arguments):
        """任意の関数を並列に回す（`fn` はモジュールのトップレベル関数であること）。"""
        arguments = list(arguments)
        if self.workers == 1 or len(arguments) == 1:
            return [fn(*args) for args in arguments]
        if _parallel is not None:
            return _parallel(fn, arguments)
        if self._pool is None:
            self._pool = ProcessPoolExecutor(self.workers)
        futures = [self._pool.submit(fn, *args) for args in arguments]
        return [future.result() for future in futures]

    # ----------------------------------------------------------------
    def ensure(self, specs, runs):
        """各候補について seed 0..runs-1 の結果を揃える。"""
        pending = []
        for spec in dict.fromkeys(specs):
            done = self._cache.setdefault(spec, {})
            missing = [seed for seed in range(runs) if seed not in done]
            if missing:
                pending.append((spec, missing))
        if not pending:
            return
        chunk = self.chunk or self._auto_chunk(sum(len(m) for _, m in pending))
        tasks = [
            (spec, tuple(missing[start:start + chunk]))
            for spec, missing in pending
            for start in range(0, len(missing), chunk)
        ]
        self.simulations += sum(len(seeds) for _, seeds in tasks)
        for (spec, seeds), totals in zip(tasks, self.map(run_seeds, tasks)):
            self._cache[spec].update(zip(seeds, totals))

    def _auto_chunk(self, simulations):
        """1タスクの seed 数。レースの段は全タスクの完了を待つので、タスクが少ないと
        最後の回でワーカーが遊ぶ（12候補×4本を4本ずつにすると、27ワーカーのうち15が遊ぶ）。
        1タスクの手間（キャラクターを組む・送る）は1本の1%に満たないので、細かく切ってよい。
        """
        chunk = simulations // (self.workers * self.TASKS_PER_WORKER)
        return max(1, min(self.MAX_CHUNK, chunk))

    def estimate(self, spec, runs, objective=None):
        """seed 0..runs-1 の推定。`objective`（`optimizer/objective.py`）を渡すと、その目的の値に
        直した seed ごとの値で作る（`mean` がその目的の値になり、対の比較もそのまま使える）。"""
        found = self._estimates.get((spec, runs, objective))
        if found is not None:
            return found
        self.ensure([spec], runs)
        values = [self._cache[spec][seed] for seed in range(runs)]
        if objective is not None:
            values = list(objective.score(spec, values))
        stdev = statistics.stdev(values) if len(values) > 1 else 0.0
        result = Estimate(statistics.mean(values), stdev, len(values), tuple(values))
        self._estimates[(spec, runs, objective)] = result
        return result

    def race(self, candidates, stages=(8, 32, 128), z=2.0, keep=(12, 4), measured=None,
             objective=None, baseline=None):
        """候補を段階的に絞り込み、最後まで残ったものを評価の高い順に返す。

        `objective` を渡すとその目的の値で並べて落とす（戻り値・`measured` の Estimate もその値）。
        平均以外の目的で `baseline`（今のビルド）を渡すと、各段で**平均が `baseline` より明らかに
        低い**（平均の差の上限 = 差 + t×標準誤差 が −`objective.mean_margin` 未満）候補も落とす。

        各段で最良の平均から「`z` に相当する t 分布の値（`t_threshold`）× 標準誤差
        （最良との seed ごとの差から求めたもの）」より離れた候補を落とし、さらに次の段へ
        進むのは上位 `keep[i]` 個まで（None なら数では絞らない）。
        戻り値は `[(spec, Estimate), ...]`（最終段の本数で測ったもの）。
        `measured`（dict）を渡すと、落ちた候補も含めた全候補の「最後に測った段の Estimate」を入れる。
        """
        alive = list(dict.fromkeys(candidates))
        if not alive:
            return []
        for index, runs in enumerate(stages):
            self.ensure(alive, runs)
            estimates = {spec: self.estimate(spec, runs, objective) for spec in alive}
            if measured is not None:
                measured.update(estimates)
            threshold = t_threshold(z, runs)
            if objective is not None and not objective.is_mean and baseline is not None:
                base = self.estimate(baseline, runs, objective.mean_part())
                alive = [
                    spec for spec in alive
                    if spec == baseline or not self._clearly_lower_mean(spec, base, runs, threshold, objective)
                ]
            ranked = sorted(alive, key=lambda s: estimates[s].mean, reverse=True)
            if index == len(stages) - 1:
                return [(spec, estimates[spec]) for spec in ranked]
            best = estimates[ranked[0]]
            survivors = [
                spec for spec in ranked
                if best.mean - estimates[spec].mean
                <= threshold * paired_standard_error(best.values, estimates[spec].values)
            ]
            limit = keep[index] if index < len(keep) else None
            if limit is None:
                limit = len(survivors)
            alive = survivors[:max(1, limit)]
            self.log(f"    race {runs:>3}本: {len(ranked)} → {len(alive)} 候補")
        return []

    def _clearly_lower_mean(self, spec, base, runs, threshold, objective):
        gain, se = self.estimate(spec, runs, objective.mean_part()).gain_over(base)
        return gain + threshold * se < -objective.mean_margin
