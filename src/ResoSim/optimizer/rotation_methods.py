"""ローテーションの最適化の手法（`Optimizer(rotation_method=...)` / `optimize.py --rotation-method`）。

どれも「1か所だけ変えた近傍をレースにかけて登る」（`Optimizer.optimize_rotation`）のは同じで、
近傍の広さ・レースの段・登ったあとの仕上げが違う。

| 手法 | 条件の付け外し | しきい値の幅 | レースの段 | 採用の繰り返し | 仕上げ | 向き |
|---|---|---|---|---|---|---|
| `basic` | しない | 全部 | 既定 | 12 | なし | 条件を入れる前の探索（比べる用） |
| `fast` | する | 大きい半分だけ（「待つ」なら ±0.5/1秒） | 最後の段を省く | 8 | なし | 下見。採用の判定が最後の段の1/4の本数なので、たまたまの採用が混ざりやすい |
| `standard` | する | 全部 | 既定 | 12 | なし | 既定 |
| `precise` | する | 全部 | 倍の本数の段を足す | 20 | しきい値の格子探索 | 時間をかけて詰める |

炎舞の標準ローテーションで近傍は `basic` 277件・それ以外は約370件（増えたぶんの大半が
「条件を付ける」手＝手順14 × 条件7）。`fast` は近傍の数ではなく、最後の段（128本）を測らない・
取り除く手の判定を64本で行う・繰り返しの上限が少ないことで速い。

**しきい値の格子探索**（`precise`）: 山登りは1歩ずつ（±幅）しか動かないので、評価の揺れで
止まった所から遠くの良い値へ届かない。登り終えたら、しきい値1つずつを最小の幅の ±1〜±`line_points`
倍の格子に並べてレースにかけ（`rotation_search.threshold_grid`）、変わらなくなるまで繰り返す。
採用したら、構造（手の並び）が変わりうるので山登りへ戻る。

レースの段は `Optimizer` の段（`--quick` なら短い段）から作るので、`--quick` と組み合わせても
それぞれの手法の比率は保たれる。
"""

from dataclasses import dataclass

from optimizer.rotation_search import THRESHOLD_DELTAS


def _coarse(deltas):
    """幅のうち大きい半分だけ（±1種類なら残す）。"""
    result = {}
    for kind, values in deltas.items():
        widths = sorted({abs(v) for v in values})
        keep = widths[len(widths) // 2:] if len(widths) > 1 else widths
        result[kind] = tuple(v for v in values if abs(v) in keep)
    return result


@dataclass(frozen=True)
class RotationMethod:
    name: str
    description: str
    # 条件を付ける/外す/替える/反転する手を近傍に入れるか
    conditions: bool = True
    # しきい値の動かし幅（種類 → 幅の並び）
    deltas: dict = None
    # レースの段を変える: -1 は最後の段を省く、+1 は最後の段の倍の段を足す、0 はそのまま
    stage_change: int = 0
    # 1回のローテーションのブロックで、採用を繰り返す上限
    max_iterations: int = 12
    # しきい値の格子探索（0 なら行わない）。片側の点の数と、繰り返す上限
    line_points: int = 0
    line_rounds: int = 3
    # 結果をほとんど変えない手を取り除くときの本数（`Optimizer.prune_rotation`）
    prune_runs: int = 128

    def threshold_deltas(self):
        return THRESHOLD_DELTAS if self.deltas is None else self.deltas

    def race_stages(self, stages, keep):
        """`Optimizer` のレースの段から、この手法の段と残す数を作る。"""
        stages, keep = tuple(stages), tuple(keep)
        if self.stage_change < 0 and len(stages) > 1:
            return stages[:-1], keep[:len(stages) - 2]
        if self.stage_change > 0:
            last_keep = keep[-1] if keep and keep[-1] is not None else 4
            return stages + (stages[-1] * 2,), keep + (max(2, last_keep // 2),)
        return stages, keep


METHODS = {
    method.name: method
    for method in (
        RotationMethod(
            name="basic",
            description="条件を入れる前と同じ探索（手順の並びと「待つ」だけ）",
            conditions=False,
        ),
        RotationMethod(
            name="fast",
            description="高速：大きい幅だけ・最後の段を省く",
            deltas=_coarse(THRESHOLD_DELTAS),
            stage_change=-1,
            max_iterations=8,
            prune_runs=64,
        ),
        RotationMethod(
            name="standard",
            description="標準：条件の付け外し＋全部の幅",
        ),
        RotationMethod(
            name="precise",
            description="精度：倍の本数の段＋しきい値の格子探索",
            stage_change=1,
            max_iterations=20,
            line_points=6,
            prune_runs=256,
        ),
    )
}

DEFAULT_METHOD = "standard"


def rotation_method(spec):
    """名前か `RotationMethod` を `RotationMethod` にする。"""
    if isinstance(spec, RotationMethod):
        return spec
    if spec not in METHODS:
        raise ValueError(f"Unknown rotation method: {spec!r}. available: {sorted(METHODS)}")
    return METHODS[spec]
