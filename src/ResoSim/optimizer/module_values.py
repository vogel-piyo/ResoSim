"""モジュールの価値表（`python module_values.py <プリセット>`）。

モジュールは手に入るものが乱数で決まり、手持ちを一括で書き出す手段も無いので、最適な一式を
出しても再現できない。代わりに**手持ちのモジュールを評価する物差し**を出す:

- 効果ごとの価値 … その効果の合計リンクレベルを各段（1/4/8/12/16/20）にしたときの、
  その効果が無いときとの差。**リンク効果の数は固定して**測る（`BuildSpec.module_links`）ので、
  効果そのものの価値だけになる
- リンク1あたりの価値 … 効果は今のままで、リンク効果の数だけを ±`LINK_STEP` 動かした傾き

一式の価値は「効果ごとの価値（合計が届いた段）の和 ＋ リンクの合計 × リンク1あたりの価値」で
近似できる。段を超えた分もリンク効果としては無駄にならないことに注意。効果どうしの相互作用
（会心と会心ダメージなど）は入らない近似なので、候補を絞るためだけに使い、最後は
シミュレーションで比べること。

差は同じ seed どうしの対で測る（`optimizer/evaluator.py`）。効かない効果（ジョブの攻撃の種類が
違う・回復だけ等）は、期待値モードの1本道で合計がビット単位で変わらないものとして先に除く。
"""

import math
import statistics
from dataclasses import dataclass

from engine.simulator import Simulator
from game_data.modules.module import LINK_THRESHOLDS, MAX_LEVEL, effect_level
from game_data.modules.module_item import display_name
from optimizer.spec import (
    battle_duration, battle_setup, battle_target, build_character, build_rotation, template,
)


# リンク1あたりの価値を測るときに動かす幅（モジュール1個ぶん）
LINK_STEP = 25

# 価値を測る戦闘の状況（`game_data/allies.py` の `BattleCondition`）: 名前 → (表示名, 足す条件)。
# 被弾・回復で働く極・HP変動と極・適応力の価値が状況で大きく変わるので、分けて測る
CONDITIONS = {
    "dummy": ("かかし", ("dummy_attacking",)),
    "real": ("実戦", ("real_combat",)),
}


def condition(name, *, hp_wave=0.0, dummy_adaptability=1.0, adaptability=None):
    """状況の `(表示名, 足す条件)`。

    `hp_wave`（極・HP変動を被弾・味方の回復で補う割合）と `dummy_adaptability`（極・適応力の稼働率）はかかしの設定、
    `adaptability` は実戦の稼働率（None なら `real_combat` の既定）。かかしは既定の設定でも条件を書く
    （ビルドの戦闘の条件が載せる状況より優先されるように）。
    """
    label, extra = CONDITIONS[name]
    if name == "dummy":
        notes = [f"極・HP変動を補う割合 {hp_wave * 100:g}%", f"極・適応力の稼働率 {dummy_adaptability * 100:g}%"]
        return f"{label}（{'・'.join(notes)}）", tuple(
            f"{a}:hp_wave={hp_wave:g}:adaptability={dummy_adaptability:g}" for a in extra)
    if adaptability is not None:
        extra = tuple(f"{a}:adaptability={adaptability:g}" for a in extra)
    return label, extra


def expected_total(spec, character=None):
    """期待値モードの1本道の合計ダメージ（ワーカーで動く。効かない効果の判定用）。

    `character` を渡すと、`spec` から組む代わりにそれで回す（一部の効果を抜いたキャラクター用。
    `optimizer/dead_weight.py`）。Rust の戦闘があればそれで回す（Python とビット単位で同じ値）。
    """
    from native_sim.runner import expected_total_native

    total = expected_total_native(spec, character)
    if total is not None:
        return total
    return expected_total_python(spec, character)


def expected_total_python(spec, character=None):
    """`expected_total` を Python の戦闘（`engine/`）で回す。"""
    tpl = template(spec.template)
    if character is None:
        character = build_character(spec)
    simulator = Simulator(character, expected_damage=True, target=battle_target(spec, tpl))
    setup = battle_setup(spec, tpl)
    if setup is not None:
        setup(simulator)
    simulator.execute_action(build_rotation(spec))
    simulator.run(until=battle_duration(spec, tpl), from_first_hit=tpl.clock_from_first_hit)
    return simulator.result.total_damage


def with_core(modules, name, total):
    """`((名前, 合計), ...)` のうち `name` だけを `total` にしたもの（0なら外す）。"""
    result = []
    found = False
    for core, level in modules:
        if core == name:
            found = True
            if total:
                result.append((core, total))
        else:
            result.append((core, level))
    if not found and total:
        result.append((name, total))
    return tuple(result)


@dataclass(frozen=True)
class Gain:
    """基準に対する差（割合）と、その標準誤差。"""

    value: float
    se: float


def _paired_gain(values, reference, base_mean, scale=1.0):
    """同じ seed どうしの差（values − reference）の平均と標準誤差。

    `base_mean`（基準の合計の平均）に対する割合にし、`scale` で割る。
    """
    diffs = [(a - b) / base_mean / scale for a, b in zip(values, reference)]
    se = statistics.stdev(diffs) / math.sqrt(len(diffs)) if len(diffs) > 1 else float("inf")
    return Gain(statistics.mean(diffs), se)


@dataclass(frozen=True)
class CoreValues:
    name: str
    # 効果 Lv1~6 の価値（その効果が無いときとの差）。効かない効果は空
    levels: tuple

    @property
    def effective(self):
        return bool(self.levels)

    def at(self, total):
        """合計リンクレベル `total` での価値（リンク効果を除く）。"""
        level = effect_level(total)
        return self.levels[level - 1].value if level and self.levels else 0.0


@dataclass(frozen=True)
class ModuleValueTable:
    base_modules: tuple
    base_links: int
    base_mean: float
    runs: int
    link: Gain            # リンク1あたり
    cores: tuple          # CoreValues（Lv6 の価値の高い順。効かないものは最後）

    def core(self, name):
        return next(c for c in self.cores if c.name == name)


def measure(evaluator, spec, runs=64, cores=None, log=None):
    """`spec` のビルドを基準にモジュールの価値表を作る。

    `cores` は測る効果の名前（None ならジョブが装備できる全部）。
    """
    log = log or (lambda message: None)
    tpl = template(spec.template)
    base_modules = tuple(spec.modules if spec.modules is not None else tpl.modules)
    links = sum(level for _, level in base_modules)
    names = cores or tuple(core.name for core in tpl.job.available_modules)

    def variant(name, total):
        return spec.with_(modules=with_core(base_modules, name, total), module_links=links)

    # 効かない効果を除く（Lv6 と無しで1本道の合計が同じもの）
    screen = [(variant(name, 0), variant(name, LINK_THRESHOLDS[-1])) for name in names]
    totals = evaluator.map(expected_total, [(s,) for pair in screen for s in pair])
    effective = [
        name for name, low, high in zip(names, totals[0::2], totals[1::2]) if low != high
    ]
    log(f"  効く効果 {len(effective)}/{len(names)}: "
        + ", ".join(display_name(n) for n in effective))

    base = spec.with_(modules=base_modules, module_links=links)
    link_low = base.with_(module_links=max(0, links - LINK_STEP))
    link_high = base.with_(module_links=links + LINK_STEP)
    specs = {name: [variant(name, t) for t in (0,) + LINK_THRESHOLDS] for name in effective}
    all_specs = [base, link_low, link_high] + [s for group in specs.values() for s in group]
    log(f"  {len(dict.fromkeys(all_specs))} 候補 × {runs}本")
    evaluator.ensure(all_specs, runs)

    def values(s):
        return evaluator.estimate(s, runs).values

    base_mean = statistics.mean(values(base))
    link = _paired_gain(
        values(link_high), values(link_low), base_mean,
        scale=link_high.module_links - link_low.module_links,
    )

    rows = []
    for name in effective:
        zero, *levels = specs[name]
        gains = tuple(
            _paired_gain(values(level_spec), values(zero), base_mean) for level_spec in levels
        )
        rows.append(CoreValues(name, gains))
    rows.sort(key=lambda c: c.levels[-1].value, reverse=True)
    rows += [CoreValues(name, ()) for name in names if name not in effective]

    return ModuleValueTable(
        base_modules=base_modules,
        base_links=links,
        base_mean=base_mean,
        runs=runs,
        link=link,
        cores=tuple(rows),
    )


def _pct(value, digits=2):
    return f"{value * 100:+.{digits}f}%"


def format_table(table):
    """価値表を文字列にする。"""
    lines = []
    lines.append(
        f"基準: 合計 {table.base_mean / 1e6:.2f}M（{table.runs}本の平均）。"
        f"差はすべて基準の合計に対する割合"
    )
    lines.append("")
    lines.append(
        f"リンク1あたり: {_pct(table.link.value, 3)} ±{table.link.se * 100:.3f}%"
        f"（筋力・知力・敏捷・耐久力 +2 ずつ。段を超えた分もこれだけは効く）"
    )
    lines.append("")

    # ---- 効果ごとの価値
    lines.append("効果ごとの価値（その効果が無いときとの差。リンク効果は含まない）")
    header = f"  {'効果':<12}" + "".join(
        f"{f'Lv{lv}({t})':>9}" for lv, t in zip(range(1, MAX_LEVEL + 1), LINK_THRESHOLDS)
    ) + f"{'±(Lv6)':>9}{'単価':>9}"
    lines.append(header)
    for core in table.cores:
        name = display_name(core.name)
        pad = 12 - sum(1 for ch in name if ord(ch) > 0x7F)
        if not core.effective:
            lines.append(f"  {name:<{max(pad, 1)}}" + f"{'効果なし':>9}")
            continue
        cells = "".join(f"{_pct(g.value):>9}" for g in core.levels)
        se = f"{core.levels[-1].se * 100:.2f}%"
        # 単価: 段ごとの「価値 ÷ 必要なリンクレベル」の最大（リンク効果ぶんを足す）
        unit = max(g.value / t for g, t in zip(core.levels, LINK_THRESHOLDS)) + table.link.value
        lines.append(f"  {name:<{max(pad, 1)}}{cells}{se:>9}{_pct(unit, 3):>9}")
    lines.append(
        "  単価 = 段ごとの「価値÷その段のリンクレベル」の最大 ＋ リンク1あたり"
        "（モジュールの1枠を比べる目安）"
    )
    # 価値が段16・20（Lv5/6）に集まっているか（Lv6 が 1% 以上のものの Lv4 の割合の平均）
    large = [c for c in table.cores if c.effective and c.levels[-1].value >= 0.01]
    if large:
        share = statistics.mean(c.levels[3].value / c.levels[-1].value for c in large)
        lines.append(
            f"  Lv6 が1%以上の効果では、Lv4（12）までの価値は Lv6 の平均 {share * 100:.0f}%"
            "（合計16・20に届く効果をいくつ作れるかが大半を決める）"
        )
    lines.append("")

    # ---- 今の構成
    lines.append(f"今の構成（リンク合計 {table.base_links}）")
    for name, total in table.base_modules:
        level = effect_level(total)
        row = f"  {display_name(name)} {total} → Lv{level}"
        try:
            core = table.core(name)
        except StopIteration:
            core = None
        if core is None or not core.effective:
            row += "（効果なし。リンク効果だけ）"
        elif level >= MAX_LEVEL:
            excess = total - LINK_THRESHOLDS[-1]
            row += f"（最大{f'。超過 {excess} はリンク効果だけ' if excess else ''}）"
        else:
            need = LINK_THRESHOLDS[level] - total
            gain = core.levels[level].value - (core.levels[level - 1].value if level else 0.0)
            row += f"（あと {need} で Lv{level + 1}: {_pct(gain)}）"
        lines.append(row)

    # 今の構成に無い効果で価値の高いもの
    absent = [
        c for c in table.cores
        if c.effective and c.name not in dict(table.base_modules)
    ]
    if absent:
        lines.append("  無い効果:")
        for core in absent[:5]:
            best = ", ".join(
                f"Lv{lv} {_pct(core.levels[lv - 1].value)}" for lv in (3, 4, 6)
            )
            lines.append(f"    {display_name(core.name)}: {best}")
    return "\n".join(lines)
