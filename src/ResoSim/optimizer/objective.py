"""最適化の目的（`Optimizer(objective=...)` / `optimize.py --objective`）。

| 目的 | 比べる値 | 採用の条件 |
|---|---|---|
| `mean`（既定） | 合計ダメージの平均 | 平均が今より標準誤差の `accept_z` 倍を超えて良い |
| `tail` | **下位 `fraction`（既定10%）の回の平均**（CVaR） | 下位の平均が標準誤差の `accept_z` 倍を超えて良く、**かつ平均が `mean_margin` より下がっていない** |

`tail` は「平均を下げずに下振れを減らす」ためのもの。下振れの指標に「下から10%目の値」ではなく
下位10%の平均を使うのは、1本の値で決まらないぶんぶれが小さいため（標準偏差は上振れまで悪いと
数え、最悪の1本は運だけで決まる）。

**seed ごとの値に直して比べる**: 下位の平均はそのままでは seed ごとの差に分けられないので、
Rockafellar–Uryasev の形 `z_i = q + min(x_i − q, 0) ÷ α`（q は下から k=⌈αn⌉ 番目の値、α は k/n に丸める）に直す
（`Objective.transform`）。z の平均は下位 k 本の平均にちょうど一致し、seed ごとの z の差から標準誤差が出るので、平均のときと同じ対の比較（`paired_standard_error`）・
レース・手の記憶がそのまま使える。q は候補ごとに自分の値から決める（2つの列で違ってよい）。

下位の平均は平均よりずっとぶれる（炎舞の3分間で標準誤差が約3倍）ので、`tail` のレースは本数の多い段で
行う（`Objective.race_stages`。既定の段 4/8/32/128 → 32/128/512）。

**手数の差し引き**（`Objective.step_cost`。ローテーションの手法 `concise`）: どちらの目的でも、比べる値に
`1 − step_cost × 手数`（`rotation_search.complexity`）を掛ける。手・条件を1つ足すのは `step_cost` より伸びるときだけ、
1つ減らすのは損がそれより小さいときだけになり、少ししか効かない手の並んだ長いローテーションに登らない。
レポートの値には掛けない（比べるときだけ）。
"""

import math
import statistics
from dataclasses import dataclass, replace

from optimizer.rotation_search import complexity


# 平均を「下げていない」とみなす許容（割合）。平均の差の推定値がこれ以上なら下がっていない扱い
MEAN_MARGIN = 0.0005


def tail_count(runs, fraction):
    return max(1, math.ceil(runs * fraction))


def tail_mean(values, fraction=0.1):
    """値の小さい方から `fraction` の割合の平均（下位の平均）。"""
    ordered = sorted(values)
    return statistics.mean(ordered[:tail_count(len(ordered), fraction)])


def distribution(values, fraction=0.1):
    """レポート用の分布の要約（平均・標準偏差・下から `fraction` の位置・下位の平均・最悪）。"""
    ordered = sorted(values)
    count = tail_count(len(ordered), fraction)
    return {
        "mean": statistics.mean(ordered),
        "stdev": statistics.stdev(ordered) if len(ordered) > 1 else 0.0,
        "quantile": ordered[count - 1],
        "tail_mean": statistics.mean(ordered[:count]),
        "worst": ordered[0],
    }


@dataclass(frozen=True)
class Objective:
    name: str
    description: str
    # 下位の割合（None なら平均）
    fraction: float | None = None
    # 平均が下がっていないとみなす許容（`tail` のときだけ使う）
    mean_margin: float = MEAN_MARGIN
    # ローテーションの手数1つごとに差し引く割合（0 なら差し引かない）
    step_cost: float = 0.0

    @property
    def is_mean(self):
        return self.fraction is None

    @property
    def is_raw(self):
        """合計ダメージの平均そのものを比べるか（値を直さなくてよいか）。"""
        return self.is_mean and not self.step_cost

    def mean_part(self):
        """平均が下がっていないかを見るときの目的（手数の差し引きは同じ）。"""
        return replace(self, name="mean", fraction=None)

    def score(self, spec, values):
        """seed ごとの合計を、平均がこの目的の点数になる seed ごとの値に直す。"""
        values = self.transform(values)
        script = spec.rotation_script if self.step_cost else None
        if script is None:
            return values
        factor = 1 - self.step_cost * complexity(script)
        return tuple(value * factor for value in values)

    def transform(self, values):
        """seed ごとの値を、平均がこの目的の値になる seed ごとの値に直す（手数は見ない）。"""
        if self.is_mean or not values:
            return tuple(values)
        ordered = sorted(values)
        count = tail_count(len(ordered), self.fraction)
        q = ordered[count - 1]
        # α は本数で丸めた割合（下位の本数 ÷ 全体）にする。こうすると平均が下位の平均にちょうど一致する
        alpha = count / len(ordered)
        return tuple(q + min(x - q, 0.0) / alpha for x in values)

    def race_stages(self, stages, keep):
        """レースの段。`tail` は少ない本数では下位の平均が測れないので、本数を4倍にして最初の段を省く。"""
        if self.is_mean:
            return tuple(stages), tuple(keep)
        stages, keep = tuple(stages), tuple(keep)
        scaled = tuple(max(16, runs * 4) for runs in stages[1:]) or (max(16, stages[0] * 4),)
        return tuple(dict.fromkeys(scaled)), keep[1:]

    def prune_runs(self, runs):
        return runs if self.is_mean else runs * 4

    def label(self):
        if self.is_mean:
            text = "平均"
        else:
            text = f"下位{self.fraction * 100:g}%の平均（平均は −{self.mean_margin * 100:g}% まで）"
        if self.step_cost:
            text += f"・ローテーションの手数1つにつき {self.step_cost * 100:g}% を差し引いて比べる"
        return text


MEAN = Objective("mean", "平均を最大化する（既定）")


def tail(fraction=0.1, mean_margin=MEAN_MARGIN):
    return Objective(
        "tail", f"平均を下げずに下位{fraction * 100:g}%の平均を上げる",
        fraction=fraction, mean_margin=mean_margin,
    )


OBJECTIVES = {"mean": MEAN, "tail": tail()}


def objective(spec):
    """名前か `Objective` を `Objective` にする（`"tail:0.2"` で下位の割合を指定）。"""
    if isinstance(spec, Objective):
        return spec
    name, _, fraction = str(spec).partition(":")
    if name == "tail":
        return tail(float(fraction)) if fraction else OBJECTIVES["tail"]
    if name not in OBJECTIVES:
        raise ValueError(f"Unknown objective: {spec!r}. available: {sorted(OBJECTIVES)}")
    return OBJECTIVES[name]
