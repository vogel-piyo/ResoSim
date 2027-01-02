import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable

from engine.simulator import Simulator


# Scenario.mean() の既定の本数。このリポジトリの炎舞ビルドは1回ごとの合計ダメージが
# 標準偏差で12%ほどぶれるので、64本で平均の標準誤差が1.5%程度になる。
DEFAULT_MEAN_RUNS = 64


@dataclass
class MeanResult:
    """複数回の実行の平均（`Scenario.mean()` の戻り値）。

    `SimulationResult` と同じ名前の項目（total_damage / attack_count / skill_damage /
    skill_count / skill_lucky / skill_luck_damage）を平均で持つので、読む側はどちらでも同じように扱える。
    """

    runs: int
    total_damage: float
    attack_count: float
    skill_damage: dict = field(default_factory=dict)
    skill_count: dict = field(default_factory=dict)
    stdev: float = 0.0                 # 1回ごとの合計ダメージの標準偏差
    totals: tuple = ()                 # seed ごとの合計ダメージ（seed の順。ビルドどうしを対で比べるとき用）
    skill_lucky: dict = field(default_factory=dict)   # スキルごとの幸運の一撃の数
    skill_luck_damage: dict = field(default_factory=dict)   # skill_damage のうち幸運の一撃の分

    @property
    def standard_error(self):
        """平均の標準誤差（合計ダメージ）。"""
        return self.stdev / self.runs ** 0.5 if self.runs > 1 else 0.0


@dataclass(frozen=True)
class Scenario:
    """1つの検証パターン（キャラクタービルド + ローテーション）。

    build と rotation を別のコールバックにしてあるのが要点。ビルドのステータスだけを
    検証したい場合（StatCalculator を直接叩く）と、ローテーション全体の合計ダメージを
    検証したい場合を分離できる。

    run() は print せず Simulator を返す。呼び出し側が result / debug_log の
    どちらでも見られるようにするため。
    """

    id: str
    display_name: str
    build: Callable
    rotation: Callable
    # 戦闘時間（秒）。None ならローテーションが尽きるまで。「1分間の総ダメージ」を
    # 測るシナリオは 60 を入れ、ローテーションは繰り返しを多めに並べておく。
    duration: float | None = None
    # 戦闘時間を最初のヒットから数える（ゲームのダメージの計測はダメージを与えてから始まる）。
    # False なら戦闘の開始から
    clock_from_first_hit: bool = True
    # 開始時の状態を作るコールバック（`fn(simulator)`）。既定は「戦闘開始」＝ゲージ0・炎魂0
    # だが、**連続した戦闘の途中を測った実測と比べるとき**は溜まった状態から始める。
    setup: Callable | None = None
    # 攻撃する対象（engine/battle/target.py の Target）。run()/mean() に target を渡さなければ
    # これを使う。None なら対象なし（対象のHPを見る効果は常に最大で成立する）。
    target: object | None = None

    def run(self, *, debug_log=False, seed=None, expected_damage=False,
            target=None) -> Simulator:
        """シミュレーションを1回実行して Simulator を返す。

        seed を指定すると実行が再現する。expected_damage=True にすると
        ダメージが会心/幸運の期待値になり、乱数によるブレが消える
        （ビルドの決定論的な比較やゴールデン値テストに使う）。
        target（engine/battle/target.py の Target）を渡すと対象のHPを持って戦う。
        """
        simulator = Simulator(
            self.build(),
            debug_log=debug_log,
            seed=seed,
            expected_damage=expected_damage,
            target=target if target is not None else self.target,
        )
        if self.setup is not None:
            self.setup(simulator)
        simulator.execute_action(self.rotation())
        simulator.run(until=self.duration, from_first_hit=self.clock_from_first_hit)
        return simulator

    def mean(self, runs=DEFAULT_MEAN_RUNS, *, target=None, seeds=None) -> MeanResult:
        """**DPS を見るときはこれを使う。** seed 0..runs-1 の平均を返す（決定論的）。

        各回はダメージの値だけ期待値にし（会心/幸運のブレを消す）、出来事——会心で数える
        効果・確率の抽選・確率で発動する追加攻撃——は乱数で決める
        （`Simulator(expected_damage=True, sample_events=True)`）。

        `run(expected_damage=True)` の1本道は出来事も確率を積んで決定論にするが、
        閾値つきの出来事（幻夢の断罪の発動・実像因子・バーニングラッシュのHP払い）が
        連鎖するビルドでは、分布の中の「ある1点」にしかならず平均から数%〜10%ずれる
        （開始時の余りをずらすだけで ±5% 動いた）。1本道は回帰検出（ゴールデン値）用。

        `seeds` を渡すとその seed の平均（並列で分けて測るとき用。GUI が使う）。
        """
        seeds = range(runs) if seeds is None else tuple(seeds)
        runs = len(seeds)
        totals = []
        attacks = []
        damage = defaultdict(float)
        counts = defaultdict(float)
        lucky = defaultdict(float)
        luck_damage = defaultdict(float)
        for seed in seeds:
            simulator = Simulator(
                self.build(), seed=seed, expected_damage=True,
                sample_events=True,
                target=target if target is not None else self.target,
            )
            if self.setup is not None:
                self.setup(simulator)
            simulator.execute_action(self.rotation())
            simulator.run(until=self.duration, from_first_hit=self.clock_from_first_hit)
            result = simulator.result
            totals.append(result.total_damage)
            attacks.append(result.attack_count)
            for name, value in result.skill_damage.items():
                damage[name] += value
            for name, value in result.skill_count.items():
                counts[name] += value
            for name, value in result.skill_lucky.items():
                lucky[name] += value
            for name, value in result.skill_luck_damage.items():
                luck_damage[name] += value
        return MeanResult(
            runs=runs,
            total_damage=statistics.mean(totals),
            attack_count=statistics.mean(attacks),
            skill_damage={name: value / runs for name, value in damage.items()},
            skill_count={name: value / runs for name, value in counts.items()},
            stdev=statistics.stdev(totals) if runs > 1 else 0.0,
            totals=tuple(totals),
            skill_lucky={name: value / runs for name, value in lucky.items()},
            skill_luck_damage={name: value / runs for name, value in luck_damage.items()},
        )
