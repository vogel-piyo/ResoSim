"""映痕の価値表（`python imprint_values.py <プリセット>`）。

映痕はモジュールと同じく手に入るものが乱数で決まる（映現のガチャ）ので、最適な組を出しても再現できない。
代わりに**手持ちや出た映痕を評価する物差し**を出す:

- 足す価値 … 基準のビルドに、その効果の映痕を1つ（不朽の値で）足したときの差。回路は「ステータス/クラスタイプ」を
  1つ足して測る（`BuildSpec.extra_imprint_circuits`）。効き方は値にほぼ比例するので、
  不朽より下の品質は値の比で読む（品質の範囲は不朽に対して エピック 67〜83%・卓越 40〜53%・上級 13〜28%）
- 外す損 … 今着けている映痕を1つ外したときの差
- 入れ替え … 今の映痕 X を外して Y（不朽）を着ける差。「Y を足す価値 − X を外す損」で見積もり、
  X ごとに見積もりの最良を実際にシミュレーションで測る（相互作用はこちらに入る）

入れ替えは同じ種類（属性映痕どうし・クラス映痕どうし）だけを見る（幻影因子 G3 の回路は「属性のみ」と
「クラスのみ」だけで、「ステータス/クラスタイプ」が無いため）。

差は同じ seed どうしの対で測る（`optimizer/evaluator.py`）。効かない効果（被ダメージにだけ効くもの・
ジョブの属性と違う属性攻撃力・装備していないスキルのクラス映痕）は、期待値モードの1本道で合計が
ビット単位で変わらないものとして先に除く。「進化ステータス±」は心相儀全体で同じ効果が1つしか効かないので、
今着けている効果をもう1つ足す価値は0になる（そのとおりに出る）。
"""

import statistics
from dataclasses import dataclass

from game_data.imprints.imprint import (
    ATTRIBUTE, CLASS, IMPRINT_EFFECTS, imprint_effect, parse_imprint,
)
from optimizer.module_values import Gain, _paired_gain, _pct, expected_total


def imprint_spec(effect, value=None):
    """`"効果:値"`（値を省くと不朽の値）。"""
    effect = imprint_effect(effect) if isinstance(effect, str) else effect
    value = effect.max_value if value is None else value
    return f"{effect.name}:{value:g}"


def without_one(imprints, spec):
    """`imprints` から `spec` を1つだけ外したもの。"""
    result = list(imprints)
    result.remove(spec)
    return tuple(result)


@dataclass(frozen=True)
class AddValue:
    effect: object        # ImprintEffect
    gain: Gain | None     # None なら効果なし

    @property
    def per_unit(self):
        """値1あたり（% の効果なら 1%＝0.01 あたりで表示する側が換算する）。"""
        return self.gain.value / self.effect.max_value


@dataclass(frozen=True)
class RemoveLoss:
    spec: str             # "効果:値"
    count: int            # 今着けている数
    loss: Gain            # 外したときの差（負なら損）


@dataclass(frozen=True)
class Swap:
    remove: str
    add: str
    estimate: float       # 足す価値 − 外す損（見積もり）
    measured: Gain        # 実際に入れ替えたときの差


@dataclass(frozen=True)
class ImprintValueTable:
    base_imprints: tuple
    base_mean: float
    runs: int
    adds: tuple           # AddValue（効くものは価値の高い順、効かないものは最後）
    removes: tuple        # RemoveLoss
    swaps: tuple          # Swap


def measure(evaluator, spec, runs=64, effects=None, log=None):
    """`spec` のビルドを基準に映痕の価値表を作る。`effects` は測る効果の名前（None なら全部）。"""
    log = log or (lambda message: None)
    base_imprints = tuple(spec.imprints)
    base = spec.with_(imprints=base_imprints)
    effects = tuple(
        imprint_effect(name) for name in effects
    ) if effects else IMPRINT_EFFECTS

    def added(effect):
        return base.with_(
            imprints=base_imprints + (imprint_spec(effect),),
            extra_imprint_circuits=spec.extra_imprint_circuits + 1,
        )

    # 効かない効果を除く（足しても1本道の合計が同じもの）
    totals = evaluator.map(expected_total, [(base,)] + [(added(e),) for e in effects])
    effective = [e for e, total in zip(effects, totals[1:]) if total != totals[0]]
    log(f"  効く効果 {len(effective)}/{len(effects)}")

    distinct = list(dict.fromkeys(base_imprints))
    removed = {s: base.with_(imprints=without_one(base_imprints, s)) for s in distinct}
    add_specs = {e.name: added(e) for e in effective}
    all_specs = [base, *removed.values(), *add_specs.values()]
    log(f"  {len(dict.fromkeys(all_specs))} 候補 × {runs}本")
    evaluator.ensure(all_specs, runs)

    def values(s):
        return evaluator.estimate(s, runs).values

    base_values = values(base)
    base_mean = statistics.mean(base_values)

    adds = [
        AddValue(e, _paired_gain(values(add_specs[e.name]), base_values, base_mean))
        for e in effective
    ]
    adds.sort(key=lambda a: a.gain.value, reverse=True)
    adds += [AddValue(e, None) for e in effects if e not in effective]

    removes = [
        RemoveLoss(s, base_imprints.count(s),
                   _paired_gain(values(removed[s]), base_values, base_mean))
        for s in distinct
    ]

    # 入れ替え: 外すものごとに、見積もり（足す価値 − 外す損）の最良を測る
    add_by_name = {a.effect.name: a for a in adds if a.gain is not None}
    plans = []
    for remove in removes:
        current = parse_imprint(remove.spec)
        category = current.effect.category
        candidates = [
            a for a in add_by_name.values()
            if a.effect.category == category
            and imprint_spec(a.effect) != remove.spec
        ]
        if not candidates:
            continue
        best = max(candidates, key=lambda a: a.gain.value)
        estimate = best.gain.value + remove.loss.value
        swapped = base.with_(
            imprints=without_one(base_imprints, remove.spec) + (imprint_spec(best.effect),)
        )
        plans.append((remove.spec, imprint_spec(best.effect), estimate, swapped))
    if plans:
        log(f"  入れ替え {len(plans)} 案 × {runs}本")
        evaluator.ensure([p[3] for p in plans], runs)
    swaps = tuple(
        Swap(r, a, est, _paired_gain(values(s), base_values, base_mean))
        for r, a, est, s in plans
    )

    return ImprintValueTable(
        base_imprints=base_imprints,
        base_mean=base_mean,
        runs=runs,
        adds=tuple(adds),
        removes=tuple(removes),
        swaps=tuple(sorted(swaps, key=lambda s: s.measured.value, reverse=True)),
    )


def _width(text, width):
    """全角を2文字と数えて左寄せ。"""
    pad = width - sum(2 if ord(ch) > 0x7F else 1 for ch in text)
    return text + " " * max(pad, 1)


def _value_text(effect, value):
    if effect.max_value < 1:
        return f"{value * 100:g}%"
    return f"{value:g}"


def _unit_text(add):
    """「1あたり」の表示（% の効果は 1% あたり、固定値は 100 あたり）。"""
    effect = add.effect
    if effect.max_value < 1:
        return f"{_pct(add.per_unit * 0.01, 3)}/1%"
    return f"{_pct(add.per_unit * 100, 3)}/100"


def _label(spec):
    imprint = parse_imprint(spec)
    return f"{imprint.effect.display_name} {_value_text(imprint.effect, imprint.value)}"


def format_table(table):
    lines = [
        f"基準: 合計 {table.base_mean / 1e6:.2f}M（{table.runs}本の平均）。差はすべて基準の合計に対する割合",
        "",
    ]

    for category, title in ((ATTRIBUTE, "ステータスタイプの映痕"), (CLASS, "クラスタイプの映痕")):
        rows = [a for a in table.adds if a.effect.category == category]
        lines.append(f"■ {title}を1つ（不朽の値で）足す価値")
        lines.append(
            "  " + _width("効果", 30) + _width("不朽", 8)
            + f"{'差':>9}{'±':>8}{'エピック(75%)':>11}{'卓越(47%)':>11}  値あたり"
        )
        for add in rows:
            effect = add.effect
            name = _width(f"{effect.display_name}（{effect.group}）", 30)
            value = _width(_value_text(effect, effect.max_value), 8)
            if add.gain is None:
                lines.append(f"  {name}{value}{'効果なし':>9}")
                continue
            g = add.gain
            lines.append(
                f"  {name}{value}{_pct(g.value):>9}{g.se * 100:>7.2f}%"
                f"{_pct(g.value * 0.75):>11}{_pct(g.value * 0.47):>11}  {_unit_text(add)}"
            )
        lines.append("")
    lines.append(
        "  エピック・卓越は品質の範囲の中ほど（不朽の 75%・47%）を値に比例させた目安。"
        "出た映痕は「値あたり」に値を掛けて読む"
    )
    lines.append(
        "  効果なし … 被ダメージにだけ効く・ジョブの属性と違う・このビルドで撃たないスキル"
        "（ローテーションに無い・取っていないアビリティの派生）"
    )
    lines.append("")

    lines.append("■ 今の映痕を1つ外す損")
    for remove in sorted(table.removes, key=lambda r: r.loss.value):
        lines.append(
            f"  {_width(_label(remove.spec), 36)}×{remove.count:<3}"
            f"{_pct(remove.loss.value):>9} ±{remove.loss.se * 100:.2f}%"
        )
    lines.append("")

    if table.swaps:
        lines.append("■ 入れ替え（外すものごとに、見積もりの最良を不朽の値で。測定はシミュレーション）")
        for swap in table.swaps:
            lines.append(
                f"  {_width(_label(swap.remove), 34)}→ {_width(_label(swap.add), 34)}"
                f"見積もり {_pct(swap.estimate)}  測定 {_pct(swap.measured.value)}"
                f" ±{swap.measured.se * 100:.2f}%"
            )
    return "\n".join(lines)


def _gain_record(gain):
    import math
    return {"value": gain.value, "se": gain.se if math.isfinite(gain.se) else None}


def table_record(table):
    """価値表を JSON にできる形にする（GUI が読む。`imprint_values.py --json`）。"""
    return {
        "base_mean": table.base_mean,
        "base_imprints": list(table.base_imprints),
        "adds": [
            {"effect": a.effect.name, "display_name": a.effect.display_name, "category": a.effect.category,
             "group": a.effect.group, "max_value": a.effect.max_value,
             "gain": None if a.gain is None else _gain_record(a.gain)}
            for a in table.adds
        ],
        "removes": [
            {"spec": r.spec, "label": _label(r.spec), "count": r.count, "loss": _gain_record(r.loss)}
            for r in table.removes
        ],
        "swaps": [
            {"remove": w.remove, "add": w.add, "remove_label": _label(w.remove), "add_label": _label(w.add),
             "estimate": w.estimate, "measured": _gain_record(w.measured)}
            for w in table.swaps
        ],
    }
