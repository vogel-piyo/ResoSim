"""ローテーションの最適化の手法（`Optimizer(rotation_method=...)` / `optimize.py --rotation-method`）。

どれも「1か所だけ変えた近傍をレースにかけて登る」（`Optimizer.optimize_rotation`）のは同じで、
近傍の広さ・レースの段・登ったあとの仕上げが違う。

| 手法 | 条件の付け外し | しきい値の幅 | レースの段 | 採用の繰り返し | 仕上げ | 向き |
|---|---|---|---|---|---|---|
| `basic` | しない | 全部 | 既定 | 12 | なし | 条件を入れる前の探索（比べる用） |
| `fast` | する | 大きい半分だけ（「待つ」なら ±0.5/1秒） | 最後の段を省く | 8 | なし | 下見。採用の判定が最後の段の1/4の本数なので、たまたまの採用が混ざりやすい |
| `standard` | する | 全部 | 既定 | 12 | 別の出発点 | 手数が増えても伸びを取る |
| `precise` | する | 全部 | 倍の本数の段を足す | 20 | しきい値の格子探索・別の出発点 | 時間をかけて詰める |
| `compose` | する＋自分で組み立てる | 全部 | 既定 | 20 | 待つ条件の総当たり・別の出発点 | テンプレートの候補に無い条件を探す |
| `concise` | する | 全部 | 既定 | 12 | 1周ぶんの別の出発点 | 既定。手数の少ない、覚えやすいローテーション |

炎舞の標準ローテーションで近傍は `basic` 277件・それ以外は約370件（増えたぶんの大半が
「条件を付ける」手＝手順14 × 条件7）。`fast` は近傍の数ではなく、最後の段（128本）を測らない・
取り除く手の判定を64本で行う・繰り返しの上限が少ないことで速い。

**しきい値の格子探索**（`precise`）: 山登りは1歩ずつ（±幅）しか動かないので、評価の揺れで
止まった所から遠くの良い値へ届かない。登り終えたら、しきい値1つずつを最小の幅の ±1〜±`line_points`
倍の格子に並べてレースにかけ（`rotation_search.threshold_grid`）、変わらなくなるまで繰り返す。
採用したら、構造（手の並び）が変わりうるので山登りへ戻る。

**条件の組み立て**（`compose`。部品と候補は `optimizer/condition_compose.py`）: `standard` の近傍に、今の条件を
1か所だけ組み替えた手（部品を `and`/`or` で足す・替える・外す）を加える。登り終えたら、周回の「待つ」1つを部品3つまでの
条件のすべてに替えてレースにかけ、採用したら山登りへ戻る。最後に、組んだ条件の中の効いていない部品を外す。
マスタリースキルの差し替えの軽い詰め直しでは総当たりをしない（組ごとに数千件を測ることになるため）。

**別の出発点**（`basic`/`fast` 以外。`Optimizer.explore_rotation_starts`）: 1手ずつの山登りは、2手以上同時に変えないと
良くならない形に届かない。最適化を終える前に1度だけ、今の周回を2周ぶんに並べたもの（1周目と2周目で違う手にできる）と、
テンプレートの骨組み（`Template.rotation_starts`）からも別々に登り、一番良いものを採る。

**簡潔**（`concise`）: 比べる値から、手数（`rotation_search.complexity`。押す・待つ・条件を1つずつ数える）1つにつき
`CONCISE_STEP_COST` を差し引く（`Objective.step_cost`）。手・条件を足すのはそれより伸びるときだけ、減らすのは損がそれより
小さいときになるので、1手ごとの伸びが小さい手を並べた長い周回にはならない。別の出発点も1周ぶんにする——今の周回から取り出した
1周（`rotation_search.laps`。`standard` で2周ぶんになったローテーションから始めても短くできる）と、骨組みの1周。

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


# 手法 `concise` で、手・条件を1つ足すのに要る伸び（割合）
CONCISE_STEP_COST = 0.003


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
    # 条件を自分で組み立てるか（`optimizer/condition_compose.py`）
    compose: bool = False
    # ローテーションの手数1つごとに差し引く割合（`Objective.step_cost`。0 なら差し引かない）
    step_cost: float = 0.0
    # 登り終えたら、別の出発点（2周ぶん・テンプレートの骨組み）からも登って比べるか
    # （`Optimizer.explore_rotation_starts`）
    starts: bool = True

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
            starts=False,
        ),
        RotationMethod(
            name="fast",
            description="高速：大きい幅だけ・最後の段を省く",
            deltas=_coarse(THRESHOLD_DELTAS),
            stage_change=-1,
            max_iterations=8,
            prune_runs=64,
            starts=False,
        ),
        RotationMethod(
            name="standard",
            description="標準：条件の付け外し＋全部の幅＋別の出発点（2周ぶんなど）",
        ),
        RotationMethod(
            name="precise",
            description="精度：倍の本数の段＋しきい値の格子探索",
            stage_change=1,
            max_iterations=20,
            line_points=6,
            prune_runs=256,
        ),
        RotationMethod(
            name="compose",
            description="条件の組み立て：「かつ」「または」を自分で組む（標準より数分長い）",
            max_iterations=20,
            compose=True,
        ),
        RotationMethod(
            name="concise",
            description="簡潔：手数の少ないローテーションの中で最適化（1手ごとの伸びが小さい手は入れない）",
            step_cost=CONCISE_STEP_COST,
        ),
    )
}

DEFAULT_METHOD = "concise"


def rotation_method(spec):
    """名前か `RotationMethod` を `RotationMethod` にする。"""
    if isinstance(spec, RotationMethod):
        return spec
    if spec not in METHODS:
        raise ValueError(f"Unknown rotation method: {spec!r}. available: {sorted(METHODS)}")
    return METHODS[spec]
