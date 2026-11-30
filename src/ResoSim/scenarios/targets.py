"""複数の敵の対象（`engine/battle/target.py` の `Target`）。

5体のかかしの1分間の実測（2026-11-09）に使った対象と、それを実戦想定にしたもの。

- `FIVE_DUMMIES` … 測定に使ったかかし5体（HP 242,586・10%で無敵）。**配置の偏りを再現する**:
  幻夢の断罪の追加発動は本体が当たった敵から3m以内の全員に当たり、本体の当たる敵が5体のうち特定の2体だと
  1体が3mの外になる。どの敵が選ばれるかの規則は分からないが偏っていて、実測では13回中9回が4体・4回が5体だった
  ので、1体外れる確率を 9/13 とする
- `FIVE_TARGETS_IDEAL` … 同じ5体で、配置を考えない実戦想定（追加発動は常に全員に当たる）

測定用のかかし（`FIVE_DUMMIES`）は**祈願防御力を持たない**（S4。`Target.season_defense`）。実戦想定の `FIVE_TARGETS_IDEAL` は持つ。
5体のかかしは**ノーマル**（精鋭でもボスでもない。ゲーム内で確認。`Target.rank`。精鋭打撃・焚攻・料理の「精鋭以上へ」も、装備の「対ボスダメージ」も乗らない）。
1体の測定用のかかし（`MEASURED_TARGET`。最大HP 1,775,030 はゲームで実測・10%で無敵）は精鋭（対ボスダメージは乗らない）。祈願防御力を持たない。
"""

from engine.battle.target import Target

# 1体の測定用のかかし
MEASURED_TARGET = Target(max_hp=1_775_030, invulnerable_ratio=0.10, season_defense=False, rank="elite")

DUMMY_MAX_HP = 242_586
DUMMY_INVULNERABLE = 0.10
# 実測: 幻夢の断罪13回のうち、追加発動が4体だったのが9回・5体だったのが4回
MEASURED_JUDGMENT_ECHO_MISS_CHANCE = 9 / 13

FIVE_DUMMIES = Target(
    max_hp=DUMMY_MAX_HP,
    invulnerable_ratio=DUMMY_INVULNERABLE,
    count=5,
    judgment_echo_miss_chance=MEASURED_JUDGMENT_ECHO_MISS_CHANCE,
    rank="normal",
    season_defense=False,
)

FIVE_TARGETS_IDEAL = Target(
    max_hp=DUMMY_MAX_HP,
    invulnerable_ratio=DUMMY_INVULNERABLE,
    count=5,
    rank="normal",
)
