"""最適解のまわりのランキング（最適解以外の選択肢がどれだけ劣るか）。

最適化は「一番良いもの」しか返さないので、次点がどのくらい近いのかが分からない。
ここでは最適解から**1つだけ変えた**ビルドを測り、最適解に対する差（%）で並べる。

| 対象 | 装備中のもの | 装備していないもの |
|---|---|---|
| 因子 | 同じ種別の一番良い代わりに替えたときの差（＝その因子の、次点に対する価値） | 同じ種別の装備中のどれか1つと入れ替えたうち一番良い差 |
| アビリティ（名前付き） | 外して、空いたポイントを数値ノードで埋めたときの差。他のアビリティへの通り道は、それを通らないと取れないものと一緒に系統ごと外した差 | 足せるなら足した差、足せなければ外しても損の少ないもの1つか2つと入れ替えたうち一番良い差 |
| イマジン | 2枠の組ごとの差 |
| 料理・薬 | 料理×薬の組ごとの差 |

差はどれも**最適解より下なら負**。装備中のものの差が負で大きいほど、その選択が効いている。
評価はシミュレーション（`Evaluator`）で、1つあたり `runs` 本。差の標準誤差も並べるので、
±の範囲に収まる差は「同じくらい」と読むこと。
"""

from dataclasses import dataclass
from itertools import combinations, product

from game_data.consumables import FOOD, POTION, useful_consumables


@dataclass(frozen=True)
class Entry:
    name: str
    status: str          # "装備中" / "候補"
    gain: float          # 最適解に対する差（割合）
    se: float
    note: str = ""


def _gain(evaluator, reference, spec, runs):
    return evaluator.estimate(spec, runs).gain_over(reference)


def rank_factors(optimizer, spec, runs):
    evaluator = optimizer.evaluator
    from optimizer.optimizer import _base, _factor_type

    reference = evaluator.estimate(spec, runs)
    result = {}
    for factor_type, candidates in optimizer.factor_candidates.items():
        equipped = [n for n in spec.factors if _factor_type(n, optimizer.job.season) == factor_type]
        if not equipped:
            continue
        used = {_base(n) for n in spec.factors}
        free = [n for n in candidates if _base(n) not in used]
        variants = {}
        for out in equipped:
            for new in free:
                factors = tuple(new if n == out else n for n in spec.factors)
                variants[(out, new)] = spec.with_(factors=factors)
        evaluator.ensure(variants.values(), runs)
        gains = {key: _gain(evaluator, reference, v, runs) for key, v in variants.items()}

        entries = []
        for name in equipped:
            swaps = [(gains[(name, new)], new) for new in free]
            if swaps:
                (gain, se), new = max(swaps, key=lambda item: item[0][0])
                entries.append(Entry(name, "装備中", gain, se, f"次点 {new} と替えたとき"))
        for name in free:
            swaps = [(gains[(out, name)], out) for out in equipped]
            (gain, se), out = max(swaps, key=lambda item: item[0][0])
            entries.append(Entry(name, "候補", gain, se, f"{out} と入れ替え"))
        entries.sort(key=lambda e: (e.status != "装備中", -e.gain))
        result[factor_type] = entries
    return result


def rank_abilities(optimizer, spec, runs, swap_partners=5, pair_partners=3):
    evaluator = optimizer.evaluator
    tree = optimizer.tree
    reference = evaluator.estimate(spec, runs)
    named = tree.named(spec.abilities)
    others = [n for n in tree.named_nodes() if n not in named]

    # 外したとき（そのノードを道にも使わない）。辿り着けなくなるアビリティがあれば、
    # それも一緒に系統ごと外す
    removals, passages = {}, {}
    for a in named:
        lost, variant = optimizer._without(spec, named, a)
        if variant is not None and not lost:
            removals[a] = variant
            continue
        passages[a] = (lost, variant)
    evaluator.ensure(
        list(removals.values()) + [v for _, v in passages.values() if v is not None], runs,
    )
    removal_gain = {a: _gain(evaluator, reference, v, runs) for a, v in removals.items()}

    # 入れ替えの相手は、外しても損の少ない（外せる）アビリティから。1つで足りなければ2つ
    ranked = sorted(removal_gain, key=lambda a: -removal_gain[a][0])
    singles = [(a,) for a in ranked[:swap_partners]]
    pairs = list(combinations(ranked[:pair_partners], 2))
    additions = {}
    for b in others:
        options = [((), optimizer._complete(spec, named | {b}))]
        options += [
            (out, optimizer._complete(spec, (named - set(out)) | {b}))
            for out in singles + pairs
        ]
        additions[b] = [(out, v) for out, v in options if v is not None]
    evaluator.ensure([v for opts in additions.values() for _, v in opts], runs)

    entries = []
    for a, (gain, se) in removal_gain.items():
        entries.append(Entry(a, "装備中", gain, se, "外したとき"))
    for a, (lost, variant) in passages.items():
        names = "・".join(tree.nodes[n].display_name for n in sorted(lost))
        if variant is None:
            entries.append(Entry(a, "装備中", float("nan"), 0.0, "外すと組めない"))
            continue
        gain, se = _gain(evaluator, reference, variant, runs)
        entries.append(Entry(a, "系統", gain, se, f"通り道。{names} と一緒に外したとき"))
    for b, options in additions.items():
        if not options:
            entries.append(Entry(
                b, "候補", float("nan"), 0.0, "今のアビリティを2つ外しても取れない",
            ))
            continue
        scored = [(_gain(evaluator, reference, v, runs), out) for out, v in options]
        (gain, se), out = max(scored, key=lambda item: item[0][0])
        note = (
            "足したとき" if not out
            else "・".join(tree.nodes[a].display_name for a in out) + " と入れ替え"
        )
        entries.append(Entry(b, "候補", gain, se, note))
    order = {"装備中": 0, "系統": 1, "候補": 2}
    entries.sort(key=lambda e: (
        order[e.status], e.gain != e.gain, -(e.gain if e.gain == e.gain else 0.0),
    ))
    return entries


def rank_imagines(optimizer, spec, runs):
    evaluator = optimizer.evaluator
    reference = evaluator.estimate(spec, runs)
    mastery = tuple(n for n in spec.skills if n not in spec.imagines)
    variants = {
        pair: spec.with_(skills=tuple(pair) + mastery)
        for pair in optimizer.imagine_pairs(spec, swap_only=True)
    }
    evaluator.ensure(variants.values(), runs)
    entries = []
    for pair, variant in variants.items():
        gain, se = _gain(evaluator, reference, variant, runs)
        status = "装備中" if set(pair) == set(spec.imagines) else "候補"
        entries.append(Entry("+".join(pair), status, gain, se))
    return sorted(entries, key=lambda e: -e.gain)


def rank_consumables(optimizer, spec, runs):
    evaluator = optimizer.evaluator
    reference = evaluator.estimate(spec, runs)
    variants = {
        pair: spec.with_(consumables=pair)
        for pair in product(
            [c.name for c in useful_consumables(FOOD, optimizer.job)],
            [c.name for c in useful_consumables(POTION, optimizer.job)],
        )
    }
    evaluator.ensure(variants.values(), runs)
    entries = []
    for pair, variant in variants.items():
        gain, se = _gain(evaluator, reference, variant, runs)
        status = "装備中" if tuple(pair) == tuple(spec.consumables) else "候補"
        entries.append(Entry("+".join(pair), status, gain, se))
    return sorted(entries, key=lambda e: -e.gain)


def rankings(optimizer, spec, runs=96, log=None):
    log = log or (lambda message: None)
    log("== ランキング ==")
    log("  イマジン")
    imagines = rank_imagines(optimizer, spec, runs)
    log("  料理・薬")
    consumables = rank_consumables(optimizer, spec, runs)
    log("  因子")
    factors = rank_factors(optimizer, spec, runs)
    log("  アビリティ")
    abilities = rank_abilities(optimizer, spec, runs)
    return dict(
        imagines=imagines, consumables=consumables, factors=factors, abilities=abilities,
        runs=runs,
    )
