"""ジェムの装着（等級の決まり方とコスト）。

ジェムの**種類**は自由に選べるが、**等級は装着のたびに確率で決まる**。装着は上書きで、
やり直すと前の等級は失われる（良い方が残るのではない）。

等級の確率とコストは下の定数に書いてある。

コストはジェムの入手と装着を合わせたもの。赤のジェムのコスト（170/185）は**仮**の見込みで、
正確な値が分かったら書き換える（`attach_costs(overrides)` / `--cost red=通常/上級` でも渡せる）。

ジェムは装備に固定されるので、**装備のステータス1・2を変える（＝別の装備にする）とジェムも
付け直しになる**。ステータス3は同じ装備のまま自由に変えられる（`needs_reattach`）。

やり直しが上書きなので、上級装着の打ち方は「目標の等級以上が出たら止める」のしきい値だけで
決まる（出た等級は次の試行の結果に影響しないので、途中で目標を変える得は無い）。試行の回数は
幾何分布で、期待コストは「1回のコスト ÷ 目標以上が出る確率」（`attach_policies`）。
"""

import math
from dataclasses import dataclass

from game_data.equipment.gem import BLUE, GOLD, GRADES, KIWAMI, NORMAL, PURPLE, RED, SEI


# ステータス3（改鋳ステータス）の段番号
STAT3_STAGE = 2

# 上級装着で出る等級の確率
UPPER_ODDS = {NORMAL: 0.65, SEI: 0.30, KIWAMI: 0.05}

# レアリティ → (通常装着, 上級装着) のコスト
ATTACH_COSTS = {
    RED: (170, 185),        # 仮（見込み。正確な値は未確認）
    GOLD: (62, 70),
    PURPLE: (24, 28),
    BLUE: (5, 6),
}


def attach_costs(overrides=None):
    """レアリティ → (通常装着, 上級装着)。`overrides` で足す・書き換える（赤など）。"""
    costs = dict(ATTACH_COSTS)
    costs.update(overrides or {})
    return costs


def parse_cost_overrides(text):
    """`"red=80/90,gold=62/70"` → `{"red": (80, 90), "gold": (62, 70)}`。"""
    result = {}
    for item in (text or "").split(","):
        if not item:
            continue
        rarity, _, values = item.partition("=")
        normal, _, upper = values.partition("/")
        if not upper:
            raise ValueError(f"コストは レアリティ=通常/上級 で書く。 given: {item!r}")
        result[rarity] = (float(normal), float(upper))
    return result


@dataclass(frozen=True)
class AttachPolicy:
    """1部位のジェムの付け方。等級の分布と期待コスト。"""

    name: str
    display_name: str
    expected_cost: float
    distribution: tuple         # ((等級, 確率), ...)
    tries_90: int = 1           # 90%の確率でこの回数までに済む

    def expected(self, values):
        """等級 → 値 の表から、この付け方の期待値。"""
        return sum(p * values[grade] for grade, p in self.distribution)


def _tries(success, quantile=0.9):
    if success >= 1:
        return 1
    return math.ceil(math.log(1 - quantile) / math.log(1 - success))


def at_least(grade):
    """上級装着1回で `grade` 以上が出る確率。"""
    index = GRADES.index(grade)
    return sum(UPPER_ODDS[g] for g in GRADES[index:])


def attach_policies(normal_cost, upper_cost):
    """付け方の一覧（通常装着／上級1回／上級で精以上まで／上級で極まで）。"""
    policies = [
        AttachPolicy("normal", "通常装着", normal_cost, ((NORMAL, 1.0),)),
        AttachPolicy(
            "upper_once", "上級1回", upper_cost,
            tuple((g, UPPER_ODDS[g]) for g in GRADES),
        ),
    ]
    for target, label in ((SEI, "上級で精以上まで"), (KIWAMI, "上級で極まで")):
        success = at_least(target)
        index = GRADES.index(target)
        distribution = tuple(
            (g, UPPER_ODDS[g] / success) for g in GRADES[index:]
        )
        policies.append(AttachPolicy(
            f"upper_{target}", label, upper_cost / success, distribution,
            tries_90=_tries(success),
        ))
    return policies


def needs_reattach(before, after):
    """装備を before から after に変えるとジェムを付け直すことになるか（`PieceSpec` どうし）。

    同じ装備のまま変えられるのはステータス3だけ。種別・レベル・シリーズ・ステータス1・2・
    レアステータス・品質・完成度のどれかが変われば別の装備なので、ジェムも付け直しになる
    （完成度は同じ装備のまま上げられるのかが分からないので、別の装備とした。仮）。
    """
    from game_data.equipment.equipment_kind import EQUIPMENT_KINDS

    def identity(p):
        return (p.kind, p.level, p.series, p.rare_stat,
                getattr(p, "quality", "gold"), getattr(p, "completeness", 100),
                tuple(getattr(p, "mods", ())))     # 武器改造の効果もレアステータスと同じ扱い

    if identity(before) != identity(after):
        return True
    kind = next(k for k in EQUIPMENT_KINDS if k.name == before.kind)
    fixed = [i for i, stage in enumerate(kind.chosen_stages) if stage != STAT3_STAGE]
    return any(before.sub_stats[i] != after.sub_stats[i] for i in fixed)
