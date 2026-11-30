"""ジェムの付け方の計画（`python gem_plan.py <プリセット>`）。

ジェムの種類は選べるが、等級（通常/精/極）は装着のたびに確率で決まり、試行にコストがかかる
（`game_data/equipment/gem_attach.py`）。全部位を極にそろえた理想形を出しても再現できないので、
次の3つを出す。

1. **価値表**（`gem_values`）… 部位ごとに、ジェムの種類×等級の価値（その部位のジェムを外した
   ときとの差）。どの等級が出ても狙う種類が変わらないか、等級の差が種類の差より小さいかが分かる
2. **予算の計画**（`budget_plan`）… 部位ごとに「今のまま／種類×付け方（通常装着・上級1回・
   上級で精以上まで・上級で極まで）」の期待コストと期待値を並べ、コストあたりの伸びが大きい順に
   1列にする。各部位の選択肢の上側の凸包を取ってから全部位の線分を傾きの順に並べるので、
   どの予算で切っても、その予算での（予測の上での）最良の配分になる
3. **ステータス3の組み直し**（`retune_stat3`）… 実際に出た等級を `--gems` で固定し、同じ装備のまま
   無料で変えられるステータス3だけを組み直す（ステータス1・2を変えるとジェムも付け直しになる）

価値は `stat_model.RateModel`（ステータスの重みを率の空間に直した予測。逓減が入る）で求める。
部位ごとの価値は他の部位を今のジェムのまま測るので、部位どうしの逓減の相互作用は入らない
（会心のジェムを全部位で極にしたときの合計は、部位ごとの和より少し小さい）。予測と実際の差は
`verify` がシミュレーションで確かめる。
"""

from dataclasses import dataclass, replace

from game_data.equipment import tables
from game_data.equipment.equipment_kind import EQUIPMENT_KINDS
from game_data.equipment.equipment_slot import EquipmentSlot
from game_data.equipment.gem import GEMS, GRADES, KIWAMI, NORMAL, gem as resolve_gem
from game_data.equipment.gem_attach import STAT3_STAGE, attach_policies, needs_reattach
from optimizer.equipment_search import contributions
from optimizer.spec import PieceSpec


GRADE_NAMES = {"normal": "通常", "sei": "精", "kiwami": "極"}
RARITY_NAMES = {"red": "赤", "gold": "金", "purple": "紫", "blue": "青"}
_GEMS = {g.name: g for g in GEMS}


def _delta(after, before, job):
    a = contributions(after, job)
    b = contributions(before, job)
    return {f: a.get(f, 0.0) - b.get(f, 0.0) for f in set(a) | set(b)}


def _predict(model, equipment, job, replacements):
    """部位を差し替えたときの予測の伸び（今の装備との差。部位をまたいで合算してから予測する）。"""
    total = {}
    for piece in equipment:
        new = replacements.get(piece.slot)
        if new is None:
            continue
        for field, value in _delta(new, piece, job).items():
            total[field] = total.get(field, 0.0) + value
    return model.predict(total)


def without_gem(piece):
    return replace(piece, gem=None, gem_grade=None)


@dataclass(frozen=True)
class GemValue:
    """1部位の1種類のジェムの、等級ごとの価値（その部位のジェムを外したときとの差、割合）。"""

    gem: str
    rarity: str
    values: dict


@dataclass(frozen=True)
class SlotValues:
    piece: object               # 今の PieceSpec
    current: float              # 今のジェムの価値（無ければ 0）
    gems: tuple                 # GemValue（極の価値の高い順）


def gem_values(spec, job, model):
    """部位ごとの `SlotValues` を、装備の並びの順に返す。"""
    result = []
    for piece in spec.equipment:
        slot = EquipmentSlot(piece.slot)
        bare = without_gem(piece)
        base = _predict(model, spec.equipment, job, {piece.slot: bare})
        rows = []
        for gem in tables.allowed_gems(slot, season=job.season.id):
            if gem.rarity is None:      # 数値が仮値のジェム
                continue
            values = {
                grade: _predict(model, spec.equipment, job, {
                    piece.slot: replace(piece, gem=gem.name, gem_grade=grade),
                }) - base
                for grade in gem.grade_names()
            }
            rows.append(GemValue(gem.name, gem.rarity, values))
        rows.sort(key=lambda row: -row.values[KIWAMI])
        current = -base if piece.gem else 0.0
        result.append(SlotValues(piece, current, tuple(rows)))
    return result


@dataclass(frozen=True)
class Choice:
    """1部位の選択肢（今のまま、または ジェムの種類×付け方）。"""

    slot: str
    cost: float
    value: float
    gem: str | None = None
    policy: object = None       # AttachPolicy（今のままなら None）

    @property
    def keep(self):
        return self.policy is None


def slot_choices(slot_values, costs):
    """1部位の選択肢。コストの分からないレアリティ（赤など）は除く。"""
    piece = slot_values.piece
    choices = [Choice(piece.slot, 0.0, slot_values.current)]
    for row in slot_values.gems:
        if row.rarity not in costs:
            continue
        normal_cost, upper_cost = costs[row.rarity]
        for policy in attach_policies(normal_cost, upper_cost):
            if row.gem == piece.gem and _satisfied(policy, piece.gem_grade):
                continue        # 今のジェムがもう目標に届いている（今のままと同じ）
            choices.append(Choice(
                piece.slot, policy.expected_cost, policy.expected(row.values),
                gem=row.gem, policy=policy,
            ))
    return choices


def _satisfied(policy, grade):
    """今の等級で、その付け方の目標にもう届いているか（上級で〇〇以上まで、だけが対象）。"""
    targets = {"upper_sei": "sei", "upper_kiwami": KIWAMI}
    target = targets.get(policy.name)
    return target is not None and GRADES.index(grade or NORMAL) >= GRADES.index(target)


def upper_hull(choices):
    """今のまま（コスト0）から始まる、コストに対する価値の上側の凸包（コストの小さい順）。"""
    start = next(c for c in choices if c.keep)
    points = sorted(
        (c for c in choices if not c.keep and c.value > start.value),
        key=lambda c: (c.cost, -c.value),
    )
    hull = [start]
    for point in points:
        if point.value <= hull[-1].value:
            continue
        while len(hull) >= 2 and _slope(hull[-2], hull[-1]) <= _slope(hull[-2], point):
            hull.pop()
        hull.append(point)
    return hull


def _slope(a, b):
    if b.cost == a.cost:
        return float("inf") if b.value > a.value else float("-inf")
    return (b.value - a.value) / (b.cost - a.cost)


@dataclass(frozen=True)
class PlanStep:
    choice: Choice              # この段でその部位をこうする
    previous: Choice            # その部位の前の段の選択
    total_cost: float           # ここまでの期待コストの合計
    total_gain: float           # ここまでの期待値の合計（今のビルドとの差、割合）

    @property
    def efficiency(self):
        return _slope(self.previous, self.choice)


def budget_plan(values, costs):
    """全部位の凸包の線分を、コストあたりの伸びが大きい順に並べた `PlanStep` の列。"""
    segments = []
    for slot_values in values:
        hull = upper_hull(slot_choices(slot_values, costs))
        for previous, choice in zip(hull, hull[1:]):
            segments.append((previous, choice))
    # 部位ごとの凸包は傾きが単調に減るので、傾きで並べても部位の中の順は崩れない
    segments.sort(key=lambda s: -_slope(*s))
    steps = []
    cost = gain = 0.0
    for previous, choice in segments:
        cost += choice.cost - previous.cost
        gain += choice.value - previous.value
        steps.append(PlanStep(choice, previous, cost, gain))
    return steps


def plan_at(steps, values, budget):
    """予算 `budget` までの段を実行したときの、部位ごとの最後の選択（slot → Choice）。"""
    chosen = {v.piece.slot: Choice(v.piece.slot, 0.0, v.current) for v in values}
    for step in steps:
        if step.total_cost > budget + 1e-9:
            break
        chosen[step.choice.slot] = step.choice
    return chosen


def restrict_kinds(values, targets, costs):
    """部位ごとに狙うジェムの種類を `targets`（部位 → ジェムの名前）に合わせる。

    価値表は部位ごとの予測で、複数の部位で同じステータス（ファスト）を上げたときの効き方が
    入らない（炎舞の270装備では、防具4部位を峠の牙にした方がクロックゲイザーより全部極で1.2%
    良いのに、部位ごとの価値はクロックゲイザーが上だった）。目標のビルドの種類は最適化が
    シミュレーションのレースで選んだものなので、そちらに合わせる。目標より安いレアリティの
    ジェムは、少ない予算のときの候補として残す。目標にジェムの無い部位はそのまま。
    """
    result = []
    for v in values:
        target = targets.get(v.piece.slot)
        if target is None:
            result.append(v)
            continue
        limit = costs.get(_GEMS[target].rarity, (float("inf"),) * 2)[1]
        rows = tuple(
            row for row in v.gems
            if row.gem == target or (row.rarity in costs and costs[row.rarity][1] < limit)
        )
        result.append(replace(v, gems=rows))
    return result


def kind_differences(values, targets):
    """価値表の最良（極）と目標の種類が違う部位: `[(部位, 価値表の最良, 目標), ...]`。"""
    return [
        (v.piece.slot, v.gems[0].gem, targets[v.piece.slot])
        for v in values
        if v.gems and targets.get(v.piece.slot) and v.gems[0].gem != targets[v.piece.slot]
    ]


def ceiling(values):
    """全部位をそれぞれ最良の種類の極にしたときの伸び（部位ごとの和）と、その種類。"""
    best = {
        v.piece.slot: max(v.gems, key=lambda r: r.values[KIWAMI]) if v.gems else None
        for v in values
    }
    gain = sum(
        (best[v.piece.slot].values[KIWAMI] if v.gems else 0.0) - v.current for v in values
    )
    return gain, best


# --------------------------------------------------------------------------
# 出た等級の反映とステータス3の組み直し
# --------------------------------------------------------------------------

def parse_gems(text, spec):
    """`--gems` の指定を装備に当てる。

    `"head=kyouritsu_fang:sei,body=kiwami"`（部位=種類:等級。種類を省くと今の種類のまま）。
    部位は `EquipmentSlot` の値（weapon/head/body/arms/legs/earring/necklace/ring/
    bracelet_left/bracelet_right/charm）。
    """
    replacements = {}
    for item in (text or "").split(","):
        if not item:
            continue
        slot, _, value = item.partition("=")
        slot = EquipmentSlot(slot).value
        piece = next(p for p in spec.equipment if p.slot == slot)
        if value in GRADES:
            if piece.gem is None:
                raise ValueError(f"{slot} にはジェムが付いていないので、種類も書く")
            value = f"{piece.gem}:{value}"
        gem, grade = resolve_gem(value)     # 名前・等級の誤りは ValueError
        replacements[slot] = replace(piece, gem=gem.name, gem_grade=grade)
    return spec.with_(equipment=tuple(replacements.get(p.slot, p) for p in spec.equipment))


def load_gear(path):
    """今の装備を JSON から読む（`PieceSpec` のタプル。部位の並びは装備の順に直す）。

    `[{"slot": "head", "level": 250, "kind": "kyomou", "sub_stats": ["mastery"],
       "series": "genmu", "rare_stat": null, "gem": "clock_gazer:sei"}, ...]`
    `gem` は `名前` / `名前:等級` / null。組めない装備（部位に付かないジェムなど）はここでエラーになる。
    """
    import json

    from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS

    with open(path, encoding="utf-8") as handle:
        rows = json.load(handle)
    pieces = []
    for row in rows:
        gem, grade = (None, None)
        if row.get("gem"):
            resolved, grade = resolve_gem(row["gem"])
            gem = resolved.name
        piece = PieceSpec(
            slot=EquipmentSlot(row["slot"]).value, level=row["level"], kind=row["kind"],
            sub_stats=tuple(row.get("sub_stats", ())), rare_stat=row.get("rare_stat"),
            gem=gem, gem_grade=grade, series=row.get("series"),
            completeness=int(row.get("completeness") or 100), quality=row.get("quality") or "gold",
            mods=tuple(row.get("mods") or ()),
        )
        piece.to_equipment()
        pieces.append(piece)
    order = {slot.value: i for i, slot in enumerate(EQUIPMENT_SLOTS)}
    return tuple(sorted(pieces, key=lambda p: order[p.slot]))


def transition_spec(current, target):
    """目標のビルドの装備を、今の装備から移ったときのジェムの状態にしたもの。

    ジェムの付け直しになる部位（`needs_reattach`）はジェム無し、そのまま使える部位は今のジェムと
    等級を残す（目標のジェムは等級を確率で決められないので使わない）。
    """
    before = {p.slot: p for p in current.equipment}
    pieces = []
    for piece in target.equipment:
        old = before.get(piece.slot)
        if old is None or needs_reattach(old, piece):
            pieces.append(without_gem(piece))
        else:
            pieces.append(replace(piece, gem=old.gem, gem_grade=old.gem_grade))
    return target.with_(equipment=tuple(pieces))


def format_transition(current, target):
    lines = ["■ 装備の移行（今の装備 → 目標。付け直しの部位はジェム無しから計画する）"]
    before = {p.slot: p for p in current.equipment}
    for piece in target.equipment:
        old = before.get(piece.slot)
        if old == replace(piece, gem=old.gem, gem_grade=old.gem_grade):
            note = "そのまま"
        elif needs_reattach(old, piece):
            note = "別の装備（ジェムの付け直し）"
        else:
            note = (
                f"ステータス3 {_sub_name(old.sub_stats[-1])} → {_sub_name(piece.sub_stats[-1])}"
                "（同じ装備のまま）"
            )
        lines.append(f"  {_slot_name(piece.slot)}: {note}")
    return lines


def stat3_options(piece, job):
    """同じ装備のまま（＝ジェムを付け直さずに）変えられるステータス3の選択肢。今のものを含む。"""
    kind = next(k for k in EQUIPMENT_KINDS if k.name == piece.kind)
    if STAT3_STAGE not in kind.chosen_stages:
        return [piece]
    index = kind.chosen_stages.index(STAT3_STAGE)
    slot = EquipmentSlot(piece.slot)
    result = []
    for stat in tables.allowed_sub_stats(kind, STAT3_STAGE, slot, job.main_stat):
        subs = list(piece.sub_stats)
        subs[index] = stat.name.lower()
        result.append(replace(piece, sub_stats=tuple(subs)))
    return result


def retune_stat3(spec, job, model, max_rounds=10):
    """ステータス3だけを、予測で1部位ずつ良くなる限り変える（座標上昇）。

    戻り値は `(予測の伸び, 新しい装備)`。部位をまたいだ逓減は、毎回すべての部位の差し替えを
    合算してから予測するので入っている。
    """
    current = {p.slot: p for p in spec.equipment}
    options = {p.slot: stat3_options(p, job) for p in spec.equipment}
    best_gain = 0.0
    for _ in range(max_rounds):
        improved = False
        for slot, candidates in options.items():
            for candidate in candidates:
                trial = dict(current, **{slot: candidate})
                gain = _predict(model, spec.equipment, job, trial)
                if gain > best_gain + 1e-9:
                    best_gain, current, improved = gain, trial, True
        if not improved:
            break
    return best_gain, tuple(current[p.slot] for p in spec.equipment)


def with_gems(spec, gems, grade):
    """部位 → ジェムの種類 の表を、全部その等級が出たものとして当てた装備。"""
    return spec.with_(equipment=tuple(
        replace(p, gem=gems[p.slot], gem_grade=grade) if p.slot in gems else p
        for p in spec.equipment
    ))


def verify(evaluator, spec, job, model, values, runs, reference=None):
    """全部位を価値表の最良の種類にして、全部通常/精/極のときの伸びを予測とシミュレーションで比べる。

    `reference` に `(名前, spec)` を渡すと、その合計ダメージも並べる（今の装備との比較用）。
    """
    _, best = ceiling(values)
    gems = {slot: row.gem for slot, row in best.items() if row is not None}
    lines = [
        "■ 予測の確かめ（全部位を計画の最良の種類にしたとき。差は計画の基準のビルドとの差）",
    ]
    variants = {grade: with_gems(spec, gems, grade) for grade in GRADES}
    extra = [reference[1]] if reference else []
    evaluator.ensure([spec, *variants.values(), *extra], runs)
    base = evaluator.estimate(spec, runs)
    lines.append(f"  計画の基準: {base.mean:,.0f}")
    if reference:
        other = evaluator.estimate(reference[1], runs)
        gain, se = other.gain_over(base)
        lines.append(f"  {reference[0]}: {other.mean:,.0f}（{_pct(gain)} ±{se * 100:.2f}%）")
    for grade, variant in variants.items():
        joint = _predict(model, spec.equipment, job, {p.slot: p for p in variant.equipment})
        estimate = evaluator.estimate(variant, runs)
        gain, se = estimate.gain_over(base)
        lines.append(
            f"  全部{GRADE_NAMES[grade]}: {estimate.mean:,.0f}  予測 {_pct(joint)} / "
            f"シミュレーション {_pct(gain)} ±{se * 100:.2f}%（{runs}本）"
        )
    return lines


# --------------------------------------------------------------------------
# 表示
# --------------------------------------------------------------------------

def _slot_name(slot):
    return EquipmentSlot(slot).display_name


def _gem_name(name):
    return _GEMS[name].display_name


def _pct(value):
    return f"{value * 100:+.2f}%"


def format_values(values, targets=None):
    targets = targets or {}
    lines = [
        "■ ジェムの価値（その部位のジェムを外したときとの差。●＝今のジェム、◎＝狙う種類（目標のビルド））",
        f"  {'部位':<6} {'ジェム':<16} {'通常':>7} {'精':>7} {'極':>7}   通常→精  精→極",
    ]
    for v in values:
        piece = v.piece
        current = (
            f"今: {_gem_name(piece.gem)}（{GRADE_NAMES[piece.gem_grade or NORMAL]}）{_pct(v.current)}"
            if piece.gem else "今: なし"
        )
        lines.append(f"  {_slot_name(piece.slot)}  {current}")
        for row in v.gems:
            mark = "●" if row.gem == piece.gem else ("◎" if row.gem == targets.get(piece.slot) else " ")
            n, s, k = (row.values[g] for g in GRADES)
            label = f"{_gem_name(row.gem)}（{RARITY_NAMES[row.rarity]}）"
            lines.append(
                f"    {mark} {label:<16} {_pct(n):>7} {_pct(s):>7} {_pct(k):>7}"
                f"   {_pct(s - n):>7} {_pct(k - s):>7}"
            )
        flip = _grade_flips(v)
        if flip:
            lines.append(f"      ※ {flip}")
    return lines


def _grade_flips(slot_values):
    """「次点の種類の極が、最良の種類の通常より上」なら、その旨（等級で順位が入れ替わる）。"""
    rows = slot_values.gems
    if len(rows) < 2:
        return ""
    best = max(rows, key=lambda r: r.values[NORMAL])
    better = [
        r for r in rows if r is not best and r.values[KIWAMI] > best.values[NORMAL]
    ]
    if not better:
        return ""
    names = "・".join(_gem_name(r.gem) for r in better[:3])
    return f"{names} の極は {_gem_name(best.gem)} の通常より上（手持ちの等級で選び直す余地がある）"


def _choice_label(choice):
    if choice.keep:
        return "今のまま"
    policy = choice.policy
    tries = f"・90%で{policy.tries_90}回以内" if policy.tries_90 > 1 else ""
    return f"{_gem_name(choice.gem)}を{policy.display_name}（期待コスト{policy.expected_cost:,.0f}{tries}）"


def format_plan(steps, values, budgets, missing_costs):
    top, _ = ceiling(values)
    lines = [
        "■ 予算の計画（コストあたりの伸びが大きい順。伸びは今のジェムとの差の期待値）",
        "  予算を決めたら、その行までで**各部位の一番下の指示**だけを実行する"
        "（途中の指示は上の行で置き換わる。先に安い付け方をすると、そのコストは無駄になる）",
        f"  参考: 全部位を最良の種類の極にしたとき {_pct(top)}（部位ごとの和）",
    ]
    if missing_costs:
        lines.append(
            "  コストが分からないので計画に入れていないレアリティ: "
            + "・".join(RARITY_NAMES.get(r, r) for r in sorted(missing_costs))
            + "（`--cost red=通常/上級` で渡す）"
        )
    blocked = [
        _slot_name(v.piece.slot) for v in values if v.gems and v.gems[0].rarity in missing_costs
    ]
    if blocked:
        lines.append(
            "  ※ " + "・".join(blocked) + " は最良の種類のコストが分からないので、"
            "その部位の指示はコストを渡してから従うこと（コスト次第で付け直しになる）"
        )
    lines.append(f"  {'#':>3} {'累計コスト':>9} {'累計の伸び':>9} {'伸び/100':>8}  部位: 指示")
    for index, step in enumerate(steps, 1):
        per = step.efficiency * 100 * 100
        lines.append(
            f"  {index:>3} {step.total_cost:>9,.0f} {_pct(step.total_gain):>9} {per:>+7.3f}%"
            f"  {_slot_name(step.choice.slot)}: {_choice_label(step.choice)}"
        )
    for budget in budgets:
        chosen = plan_at(steps, values, budget)
        cost = sum(c.cost for c in chosen.values())
        gain = sum(c.value for c in chosen.values()) - sum(v.current for v in values)
        lines += ["", f"  予算 {budget:,.0f} のとき（期待コスト {cost:,.0f}・期待の伸び {_pct(gain)}）"]
        for v in values:
            choice = chosen[v.piece.slot]
            if not choice.keep:
                lines.append(f"    {_slot_name(v.piece.slot)}: {_choice_label(choice)}")
    return lines


def format_retune(spec, new_equipment, predicted, measured):
    lines = ["■ ステータス3の組み直し（同じ装備のまま。ジェムは付け直さない）"]
    changes = [(a, b) for a, b in zip(spec.equipment, new_equipment) if a != b]
    if not changes:
        lines.append("  変えなくてよい（予測で良くなる組み直しが無い）")
        return lines
    for before, after in changes:
        lines.append(
            f"  {_slot_name(before.slot)}: ステータス3 "
            f"{_sub_name(before.sub_stats[-1])} → {_sub_name(after.sub_stats[-1])}"
        )
    line = f"  予測 {_pct(predicted)}"
    if measured is not None:
        gain, se = measured
        line += f" / シミュレーション {_pct(gain)} ±{se * 100:.2f}%"
    lines.append(line)
    return lines


def _sub_name(name):
    from game_data.equipment.sub_stat import SubStat
    return "なし" if name is None else SubStat.coerce(name).display_name
