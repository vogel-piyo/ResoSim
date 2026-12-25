"""手持ちのモジュールから装備する5個を選ぶ（`python module_values.py <プリセット> --inventory <書き出し>`）。

1. **価値表で点数を付けて探す**（シミュレーションしない）: 一式の点数は「効果ごとの価値（合計が届いた段）
   の和 ＋ リンク合計 × リンク1あたり」（`optimizer/module_values.py`）。手持ちは数百個あり 5個の組は
   数千億通りあるので、
   - 価値の付く効果だけを見て、ほかの5個以上に（どの効果もリンク合計も）負けているものを除く
     （5個のうちどれかは必ず使われていないので、置き換えて損をしない）
   - 1個ずつ足すビーム探索。途中の状態は段の間を直線で補った価値で並べる（段で測ると、合計16・20に
     届く手前の状態がどれも同じ点数になって見分けられない）。同じ合計（20で頭打ち）の状態は
     リンク合計の多い1つだけ残す
   - 最後に、上位の一式それぞれで1個ずつの差し替えを、良くならなくなるまで試す
2. **上位をシミュレーションで比べる**（`Evaluator.race`）: 価値表は効果どうしの相互作用（会心と会心
   ダメージなど）が入らない近似なので、採否は実際のシミュレーションで決める。

厳密な最適ではない（ビーム探索）が、点数が同じ一式は合計が違っても区別せずに並べる。
"""

import heapq
from dataclasses import dataclass

from game_data.modules.module import LINK_THRESHOLDS, effect_level
from game_data.modules.module_item import MAX_EQUIPPED, display_name, module_totals


CAP = LINK_THRESHOLDS[-1]


@dataclass(frozen=True)
class ModuleCombo:
    items: tuple          # ModuleItem
    score: float          # 価値表での点数（割合）

    @property
    def totals(self):
        return module_totals(self.items)

    @property
    def link_total(self):
        return sum(item.link_level for item in self.items)


class ComboScorer:
    """価値表から一式の点数を付ける。

    探索の中では合計を「価値の付く効果の並び（`names`）ごとのリンクレベル」のタプルで持ち、
    価値は合計 0〜20 ごとの表（`exact_table`/`smooth_table`）を引く（20を超えた分はリンク効果だけ）。
    """

    def __init__(self, table):
        self.link = table.link.value
        cores = [core for core in table.cores if core.effective]
        self.names = tuple(core.name for core in cores)
        self.index = {name: i for i, name in enumerate(self.names)}
        self.exact_table = [[core.at(t) for t in range(CAP + 1)] for core in cores]
        self.smooth_table = [[self._smooth(core, t) for t in range(CAP + 1)] for core in cores]

    @staticmethod
    def _smooth(core, total):
        """段の間を直線で補った価値（ビーム探索の途中の並べ替え用）。"""
        points = [(0, 0.0)] + [(t, g.value) for t, g in zip(LINK_THRESHOLDS, core.levels)]
        for (t0, v0), (t1, v1) in zip(points, points[1:]):
            if total <= t1:
                return v0 + (v1 - v0) * (total - t0) / (t1 - t0)
        return points[-1][1]

    def vector(self, item):
        """価値の付く効果だけの `((番号, リンクレベル), ...)`。"""
        return tuple((self.index[name], level) for name, level in item.cores if name in self.index)

    def add(self, totals, vector):
        """合計（20で頭打ち）に1個ぶん足す。"""
        result = list(totals)
        for i, level in vector:
            result[i] = min(CAP, result[i] + level)
        return tuple(result)

    def empty(self):
        return (0,) * len(self.names)

    def exact(self, totals, links):
        return sum(row[t] for row, t in zip(self.exact_table, totals)) + links * self.link

    def smooth(self, totals, links):
        return sum(row[t] for row, t in zip(self.smooth_table, totals)) + links * self.link

    def score_items(self, items):
        totals = self.empty()
        for item in items:
            totals = self.add(totals, self.vector(item))
        return self.exact(totals, sum(item.link_level for item in items))


def _dominates(a, b):
    """a が b 以上（価値の付く効果すべてとリンク合計で）。どちらも `(効果の番号 → リンクレベル, リンク合計)`。"""
    if a[1] < b[1]:
        return False
    mine = a[0]
    for i, level in b[0].items():
        if mine.get(i, 0) < level:
            return False
    return True


# 合計（効果ごとに 0〜20）を1つの整数にまとめるときの、効果1つぶんのビット数
_BITS = 5


def _grow(scorer, states, vectors, links_of, beam):
    """状態に1個ずつ足し、補った価値の高い `beam` 個を残す（同じ合計はリンクの多い方。同じなら先に出た方）。

    組み合わせは百万通りほどになるので、合計を整数にまとめて足し算だけで作る。補った価値は足しながら
    求めた近似（足す順で最後の桁が変わる）で足切りし、残りうるものだけを `scorer.smooth` で並べる。
    """
    parts = sorted({part for vector in vectors for part in vector})
    number = {part: k for k, part in enumerate(parts)}
    width = max((len(v) for v in vectors), default=0)
    empty = len(parts)   # 効果の少ないモジュールの空き（何も足さない）
    rows = [
        (index, links_of[index], tuple(number[p] for p in vector) + (empty,) * (width - len(vector)))
        for index, vector in enumerate(vectors)
    ]
    best = {}
    states = list(states.items())
    for state_index, (totals, (used, links)) in enumerate(states):
        base = sum(t << (_BITS * i) for i, t in enumerate(totals))
        smooth = scorer.smooth(totals, links)
        keys, gains = [], []
        for i, level in parts:
            new = min(CAP, totals[i] + level)
            keys.append((new - totals[i]) << (_BITS * i))
            gains.append(scorer.smooth_table[i][new] - scorer.smooth_table[i][totals[i]])
        keys.append(0)
        gains.append(0.0)
        for index, item_links, row in rows:
            if index in used:
                continue
            key = base
            for k in row:
                key += keys[k]
            new_links = links + item_links
            kept = best.get(key)
            if kept is None or new_links > kept[0]:
                score = smooth + item_links * scorer.link
                for k in row:
                    score += gains[k]
                best[key] = (new_links, state_index, index, score)
    entries = list(best.items())
    if len(entries) > beam:
        floor = heapq.nlargest(beam, (entry[3] for _, entry in entries))[-1]
        floor -= 1e-9 * max(1.0, abs(floor))
        entries = [item for item in entries if item[1][3] >= floor]
    mask = (1 << _BITS) - 1
    shifts = [_BITS * i for i in range(len(scorer.names))]
    grown = [
        (tuple([(key >> shift) & mask for shift in shifts]), new_links, state_index, index)
        for key, (new_links, state_index, index, _) in entries
    ]
    grown.sort(key=lambda item: scorer.smooth(item[0], item[1]), reverse=True)
    return {
        totals: (states[state_index][1][0] | {index}, links)
        for totals, links, state_index, index in grown[:beam]
    }


def prune(items, scorer):
    """ほかの `MAX_EQUIPPED` 個以上に負けている（同じものは先に出た方を残す）ものを除く。"""
    kept = []
    levels = [(dict(scorer.vector(item)), item.link_level) for item in items]
    for index, item in enumerate(items):
        beaten = 0
        for other_index in range(len(items)):
            if other_index == index or not _dominates(levels[other_index], levels[index]):
                continue
            # 同じ中身どうしは先に出た方が勝つ（互いに負けとして両方消えないように）
            if other_index > index and _dominates(levels[index], levels[other_index]):
                continue
            beaten += 1
            if beaten >= MAX_EQUIPPED:
                break
        if beaten < MAX_EQUIPPED:
            kept.append(item)
    return kept


def search(table, items, top=10, beam=2000, polish=60, log=None):
    """手持ち `items` から点数の高い一式を `top` 個（点数の高い順の `ModuleCombo`）。"""
    log = log or (lambda message: None)
    scorer = ComboScorer(table)
    candidates = prune(list(items), scorer)
    log(f"  手持ち {len(items)}個 → 負けていないもの {len(candidates)}個")
    vectors = [scorer.vector(item) for item in candidates]
    links_of = [item.link_level for item in candidates]

    # ---- ビーム探索（状態 = 合計 → (使った番号の集合, リンク合計)。同じ合計はリンクの多い方）
    states = {scorer.empty(): (frozenset(), 0)}
    for _ in range(min(MAX_EQUIPPED, len(candidates))):
        states = _grow(scorer, states, vectors, links_of, beam)

    # ---- 上位を1個ずつの差し替えで磨く
    def exact(indices):
        totals = scorer.empty()
        for i in indices:
            totals = scorer.add(totals, vectors[i])
        return scorer.exact(totals, sum(links_of[i] for i in indices))

    finals = sorted(
        states.items(), key=lambda kv: scorer.exact(kv[0], kv[1][1]), reverse=True
    )[:polish]
    found = {}
    for _, (used, _) in finals:
        current = tuple(sorted(used))
        score = exact(current)
        improved = True
        while improved:
            improved = False
            for position in range(len(current)):
                rest = current[:position] + current[position + 1:]
                for index in range(len(candidates)):
                    if index in current:
                        continue
                    trial = tuple(sorted(rest + (index,)))
                    trial_score = exact(trial)
                    if trial_score > score + 1e-12:
                        current, score, improved = trial, trial_score, True
                        break
                if improved:
                    break
        found[current] = score

    # 届く段とリンク合計が同じ一式は1つにまとめる
    combos = {}
    for indices, score in sorted(found.items(), key=lambda kv: kv[1], reverse=True):
        totals = scorer.empty()
        for i in indices:
            totals = scorer.add(totals, vectors[i])
        key = (totals, sum(links_of[i] for i in indices))
        combos.setdefault(key, ModuleCombo(tuple(candidates[i] for i in indices), score))
    return sorted(combos.values(), key=lambda c: c.score, reverse=True)[:top]


def search_with_log(table, items, top):
    """別のプロセスで回す `search`。ログは出さずに、`(一式の並び, ログの行)` で返す。"""
    lines = []
    return search(table, items, top=top, log=lines.append), lines


def combo_score(table, items):
    """`items`（装備する一式）の価値表での点数。"""
    return ComboScorer(table).score_items(items)


def race_combos(evaluator, spec, combos, current_items, stages=(8, 32, 128), log=None):
    """一式の候補と今の一式をシミュレーションで比べる。

    戻り値は `[(ModuleCombo, Estimate, 今の一式との差, その標準誤差, 今の一式か), ...]`
    （評価の高い順。レースで落ちた候補は入らない）と、今の一式の `Estimate`。
    """
    current = spec.with_(modules=module_totals(current_items), module_links=None)
    by_spec = {}
    for combo in combos:
        by_spec.setdefault(spec.with_(modules=combo.totals, module_links=None), combo)
    log = log or (lambda message: None)
    log(f"  シミュレーションで比べる: {len(by_spec)} 候補 + 今の一式")
    ranked = evaluator.race(list(by_spec) + [current], stages=stages)
    base = evaluator.estimate(current, stages[-1])
    rows = []
    for candidate, estimate in ranked:
        combo = ModuleCombo(tuple(current_items), None) if candidate == current else by_spec[candidate]
        gain, se = estimate.gain_over(base)
        rows.append((combo, estimate, gain, se, candidate == current))
    return rows, base


def describe_totals(totals):
    return "、".join(
        f"{display_name(name)} {total}（Lv{effect_level(total)}）" for name, total in totals
    )


def format_search(table, combos, current_items, raced=None, base=None):
    """探索の結果を文字列にする。"""
    lines = []
    current_score = combo_score(table, current_items)
    lines.append(
        f"今の一式: 価値表の点数 {current_score * 100:+.2f}%"
        f"（リンク合計 {sum(i.link_level for i in current_items)}）"
    )
    for item in current_items:
        lines.append(f"    {item}")
    lines.append(f"    → {describe_totals(module_totals(current_items))}")
    lines.append("")
    lines.append("価値表の点数の上位（今の一式との差。効果どうしの相互作用は入らない近似）")
    for rank, combo in enumerate(combos, start=1):
        lines.append(
            f"  {rank:>2}. {(combo.score - current_score) * 100:+.2f}%"
            f"（リンク合計 {combo.link_total}）{describe_totals(combo.totals)}"
        )
    if raced is not None:
        lines.append("")
        lines.append(
            f"シミュレーション（{base.runs}本。今の一式 {base.mean / 1e6:.2f}M に対する差。"
            "レースで落ちた候補は出ない）"
        )
        for rank, (combo, estimate, gain, se, is_current) in enumerate(raced, start=1):
            title = "今の一式" if is_current else describe_totals(combo.totals)
            lines.append(
                f"  {rank:>2}. {gain * 100:+.2f}% ±{se * 100:.2f}%"
                f"（{estimate.mean / 1e6:.2f}M）{title}"
            )
            if not is_current:
                for item in combo.items:
                    lines.append(f"        {item}")
    return "\n".join(lines)


def cross_conditions(evaluator, specs, combos, current_items, runs=128):
    """一式ごとに、すべての条件で今の一式との差を測る。

    `specs` は `{条件の名前: その条件の BuildSpec}`。戻り値は
    `[(ModuleCombo, {条件の名前: (差, 標準誤差)}), ...]`（`combos` の順）。
    """
    current_totals = module_totals(current_items)
    candidates = {
        name: [spec.with_(modules=combo.totals, module_links=None) for combo in combos]
        + [spec.with_(modules=current_totals, module_links=None)]
        for name, spec in specs.items()
    }
    evaluator.ensure([s for group in candidates.values() for s in group], runs)
    rows = []
    for index, combo in enumerate(combos):
        gains = {}
        for name, group in candidates.items():
            base = evaluator.estimate(group[-1], runs)
            gains[name] = evaluator.estimate(group[index], runs).gain_over(base)
        rows.append((combo, gains))
    return rows


def format_cross(rows, labels, runs):
    """`cross_conditions` の結果を文字列にする（`labels` は 条件の名前 → 表示名）。"""
    lines = [f"条件ごとの最良の一式を、すべての条件で比べる（{runs}本。今の一式との差）"]
    for combo, gains in rows:
        cells = "  ".join(
            f"{labels[name]} {gain * 100:+.2f}% ±{se * 100:.2f}%"
            for name, (gain, se) in gains.items()
        )
        lines.append(f"  {describe_totals(combo.totals)}")
        lines.append(f"      {cells}")
        for item in combo.items:
            lines.append(f"        {item}")
    return "\n".join(lines)
