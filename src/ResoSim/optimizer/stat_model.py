"""装備の配分の予測（率の空間の重み）と、組める合計値の列挙。

`stat_weights` の重みは「生ステータス1あたり何割」の1次式で、逓減が入らない。そのまま部位ごとに
最良を取ると最良の**角**へ跳び（全部位を器用に…）、1部位ずつの差し替え（`best_moves`）では
「ある部位で減らしたステータスを別の部位で補う」組み替えが見えない（匠の首飾りを極にして減った
ファストを、虚妄のステータス3で取り戻すなど）。

そこで会心・ファスト・幸運・器用・万能の5つだけは**率の空間で**予測する（`RateModel`）:

- 測った重み（生ステータスの摂動 `Δ` あたり）を、同じ `Δ` で率が何ポイント動くか（変換式
  `x/(x+分母)` の割線）で割って「率1あたりの重み」にする。率あたりの重みは合計値が動いても
  生ステータスあたりの重みより変わりにくい
- 予測は合計値から率を式で計算し直すので、逓減が入る。「一番高い生ステータスに+X」
  （`WorkingStat.add_to_highest_primary`）の行き先も合計値ごとに決め直す
- それ以外のフィールド（攻撃力・筋力・会心ダメージ…）は今までどおり1次式

率の計算の出発点は戦闘開始時（バフ無し）の生ステータス。戦闘中はバフで生ステータスが増えて
逓減の位置がずれるが、重みはその平均を測っているので、ずれは割線の形にだけ効く。

`allocations` はこの予測で**組める一式をまとめて探す**。部位ごとに選択肢を
「5つの生ステータスの寄与・それ以外の点数・シリーズ」にまとめ（どれにも劣るものは捨てる）、
部位を1つずつ足しながら合計値ごとに最良を残す（多すぎる分は予測の上位だけ残すビーム）。
予測はあくまで候補を作るためで、採用は呼び出し側がシミュレーションのレースで決める。
"""

import heapq
from functools import lru_cache
from dataclasses import replace
from operator import add

from engine.battle.battle_state import BattleState
from engine.stat_calculator import StatCalculator
from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS
from model.damage_context import DamageContext, NO_SKILL
from optimizer.equipment_search import allowed_series_names, contributions
from optimizer.spec import build_character


SUB_STATS = ("crit", "fast", "luck", "mastery", "versatility")
RAW_FIELDS = tuple(f"{s}_raw" for s in SUB_STATS)

# 列挙で同じ合計とみなす刻み（生ステータス）
QUANTUM = 100
# 1部位足すごとに残す状態の数の上限
BEAM = 4000
# 部位の選択肢の足切り（ずらした重みのどれかで、シリーズごとにこの順位までに入るものを残す）
SCREEN_TOP = 15
# セット効果の段（equipment_search.SERIES_STEPS と同じ）。部位数は 4 で頭打ちにして数える
SERIES_CAP = 4


class RateModel:
    """5つの生ステータスを率の空間で、それ以外を1次式で予測する（今のビルドとの差、割合）。"""

    def __init__(self, spec, weights, deltas):
        character = build_character(spec)
        self.conversion = character.stat_conversion
        context = DamageContext(
            battle_state=BattleState.from_character(character),
            character=character, skill=NO_SKILL,
        )
        StatCalculator().build_working(context)
        working = context.working_stat
        # build_final と同じ順: 敏捷→ファストの後に「一番高いものに+X」の行き先が決まる
        self.base = {
            s: getattr(working, f"{s}_raw") for s in SUB_STATS
        }
        self.base["fast"] += working.agility * (1 + working.agility_up) * self.conversion.agility_to_fast
        self.bonus = working.highest_primary_bonus
        self.multiplier = {
            s: getattr(working, f"{s}_conversion_multiplier") for s in SUB_STATS
        }
        self.linear = {f: w for f, w in weights.items() if f not in RAW_FIELDS}

        zero = self.rates({})
        self.per_rate = {}
        for s, field in zip(SUB_STATS, RAW_FIELDS):
            weight = weights.get(field, 0.0)
            delta = deltas.get(field, 0.0)
            if not weight or not delta:
                self.per_rate[s] = 0.0
                continue
            moved = self.rates({s: delta})[s] - zero[s]
            self.per_rate[s] = weight * delta / moved if moved else 0.0
        self._zero = zero
        # `rate_gain_vector` 用に、名前の辞書を引かずに済む並び（SUB_STATS の順）
        self._conversions = tuple(getattr(self.conversion, f"{s}_rate") for s in SUB_STATS)
        self._base_vector = tuple(self.base[s] for s in SUB_STATS)
        self._multiplier_vector = tuple(self.multiplier[s] for s in SUB_STATS)
        self._per_rate_vector = tuple(self.per_rate[s] for s in SUB_STATS)
        self._zero_vector = tuple(zero[s] for s in SUB_STATS)

    def rates(self, sub_delta):
        """生ステータスの増分 `{名前: 量}` のときの5つの率。"""
        raw = {s: self.base[s] + sub_delta.get(s, 0.0) for s in SUB_STATS}
        if self.bonus:
            top = max(SUB_STATS, key=lambda s: raw[s])    # WorkingStat.highest_primary_name と同じ順
            raw[top] += self.bonus
        return {
            s: getattr(self.conversion, f"{s}_rate")(raw[s], self.multiplier[s])
            for s in SUB_STATS
        }

    def rate_gain(self, sub_delta):
        rates = self.rates(sub_delta)
        return sum(self.per_rate[s] * (rates[s] - self._zero[s]) for s in SUB_STATS)

    def rate_gain_vector(self, delta):
        """`rate_gain` と同じ値（ビット単位で同じ）を、SUB_STATS の順の増分の並びから求める。
        `allocations` のビームが状態ごとに何十万回も呼ぶので、辞書を作らずに計算する。"""
        raw = [b + d for b, d in zip(self._base_vector, delta)]
        if self.bonus:
            # rates と同じく、同じ値なら SUB_STATS の先のもの
            top = max(range(len(raw)), key=raw.__getitem__)
            raw[top] += self.bonus
        return sum([
            p * (convert(r, m) - z)
            for p, convert, r, m, z in zip(
                self._per_rate_vector, self._conversions, raw,
                self._multiplier_vector, self._zero_vector,
            )
        ])

    def marginals(self, step=100.0):
        """今の点での、5つの生ステータス1あたりの伸び（率の重み × 変換式の傾き）。"""
        return [
            (self.rate_gain({s: step}) - self.rate_gain({s: -step})) / (2 * step)
            for s in SUB_STATS
        ]

    def linear_gain(self, field_delta):
        return sum(self.linear.get(f, 0.0) * v for f, v in field_delta.items())

    def predict(self, field_delta):
        """フィールドごとの増分（`CharacterStat` の名前）から、予測の伸び（割合）。"""
        sub = {s: field_delta.get(f, 0.0) for s, f in zip(SUB_STATS, RAW_FIELDS)}
        rest = {f: v for f, v in field_delta.items() if f not in RAW_FIELDS}
        return self.rate_gain(sub) + self.linear_gain(rest)


@lru_cache(maxsize=None)
def _profile(counts):
    """シリーズごとの部位数 → セット効果の段（0/2/4）。部位数の組は数十通りしかないので覚えておく。"""
    return tuple(max(step for step in (0, 2, 4) if count >= step) for count in counts)


def _summaries(options, job, model, series_names):
    """部位の選択肢を (5つの寄与, 1次の点数, シリーズの番号, PieceSpec) にまとめ、劣るものを捨てる。"""
    rows = {}
    for option in options:
        c = contributions(option, job)
        vector = tuple(c.get(f, 0.0) for f in RAW_FIELDS)
        linear = model.linear_gain({f: v for f, v in c.items() if f not in RAW_FIELDS})
        names = allowed_series_names(option.kind, option.level)
        variants = (
            [(series_names.index(n), replace(option, series=n)) for n in names if n in series_names]
            if names else [(None, option)]
        )
        for series, piece in variants:
            key = (vector, series)
            if key not in rows or linear > rows[key][1]:
                rows[key] = (vector, linear, series, piece)
    # 見込みの無いものを捨てる: 今の点の限界の重み（と、各ステータスの重みを 0.5/1.5 倍に
    # ずらしたもの）で1次の点数を付け、シリーズごとにどれかで上位 SCREEN_TOP に入るものだけ残す。
    # 配分が大きく動いて限界の重みが変わっても上位に来るものは、ずらした重みのどれかで拾える
    marginal = model.marginals()
    weight_sets = [marginal]
    for i in range(len(SUB_STATS)):
        for factor in (0.5, 1.5):
            shifted = list(marginal)
            shifted[i] *= factor
            weight_sets.append(shifted)
    kept = {}
    for series in {r[2] for r in rows.values()}:
        group = [r for r in rows.values() if r[2] == series]
        for weights in weight_sets:
            ranked = sorted(
                group, key=lambda r: -(r[1] + sum(w * v for w, v in zip(weights, r[0]))),
            )
            for row in ranked[:SCREEN_TOP]:
                kept[(row[0], row[2])] = row
    return list(kept.values())


class _Scorer:
    """ビームの見積もり（`allocations` の estimate）に要るものだけを持つ、ワーカーへ送れる形。

    `RateModel.rate_gain_vector` と同じ計算を同じ順で行うので、値はビット単位で同じ。
    """

    def __init__(self, model, total_current, linear_current):
        self.conversion = model.conversion
        self.base = model._base_vector
        self.multiplier = model._multiplier_vector
        self.per_rate = model._per_rate_vector
        self.zero = model._zero_vector
        self.bonus = model.bonus
        self.total_current = tuple(total_current)
        self.linear_current = linear_current

    def __getstate__(self):
        state = dict(self.__dict__)
        state.pop("_conversions", None)
        return state

    def estimate(self, vector, linear, rest):
        conversions = self.__dict__.get("_conversions")
        if conversions is None:
            conversions = self._conversions = tuple(
                getattr(self.conversion, f"{s}_rate") for s in SUB_STATS
            )
        raw = [
            b + (v + r - t)
            for b, v, r, t in zip(self.base, vector, rest[0], self.total_current)
        ]
        if self.bonus:
            top = max(range(len(raw)), key=raw.__getitem__)
            raw[top] += self.bonus
        gain = sum([
            p * (convert(x, m) - z)
            for p, convert, x, m, z in zip(
                self.per_rate, conversions, raw, self.multiplier, self.zero,
            )
        ])
        return gain + linear + rest[1] - self.linear_current


def _new_counts(counts, series):
    if series is None:
        return counts
    new_counts = list(counts)
    new_counts[series] = min(SERIES_CAP, new_counts[series] + 1)
    return tuple(new_counts)


def _expand(states, rows, rest, scorer, targets=None):
    """状態の並びに1部位ぶんの選択肢を足し、同じキー（量子化した合計・部位数）の状態を1つに
    まとめて、ビームに残りうるものだけを返す（ワーカーでも動く）。

    `targets` を渡すと、そのキーの一部だけを受け持つ: `{部位数: (m, 残りの集合)}` の部位数の
    キーのうち、量子化した合計の1つめを m で割った余りが集合に入るものだけ。キーが重なるのは
    同じ担当の中だけなので、担当ごとに回しても、まとめ方は1つで回したときと同じになる。

    戻り値は `(キーの数, [(キー, (1次の点数, 正確な合計, 選んだ行の番号, 見積もり, 順番)), ...])`。
    「順番」は1つで回したときにそのキーが初めて出た位置（状態の番号 × 選択肢の数 + 選択肢の番号）。
    同じキーは先に出たものを残し、後から来たものは1次の点数が真に高いときだけ置き換える。
    返すのは見積もりの上位 BEAM 件と、セット効果の段ごとの上位 BEAM // 20 件まで（`_beam` が
    全体から残すものは、担当ごとのこれらを合わせた中に必ず入る）。
    """
    grown = {}
    width = len(rows)
    counts_cache = {}
    for state_index, ((_, counts), (linear, vector, chosen)) in enumerate(states):
        base = state_index * width
        for index, (row_vector, row_linear, series) in enumerate(rows):
            new_counts = counts_cache.get((counts, series))
            if new_counts is None:
                new_counts = counts_cache[(counts, series)] = _new_counts(counts, series)
            if targets is not None:
                target = targets.get(new_counts)
                if target is None:
                    continue
                modulus, remainders = target
                if modulus > 1 and round((vector[0] + row_vector[0]) / QUANTUM) % modulus not in remainders:
                    continue
            total = tuple(map(add, vector, row_vector))
            key = (tuple([round(v / QUANTUM) for v in total]), new_counts)
            value = linear + row_linear
            found = grown.get(key)
            if found is None:
                grown[key] = (value, total, chosen + (index,), base + index)
            elif value > found[0]:
                grown[key] = (value, total, chosen + (index,), found[3])
    estimate = scorer.estimate
    items = [
        (key, (value, total, chosen, estimate(total, value, rest), order))
        for key, (value, total, chosen, order) in grown.items()
    ]
    return len(items), _beam(items, sort=False)


def _beam(items, sort=True):
    """予測の上位 BEAM 件と、セット効果の段ごとに BEAM // 20 件までを残す。

    全部を予測の順に並べてから先頭から拾う形（BEAM 件に達するまでは全部、その後は段ごとに
    数が足りない間だけ）と同じものを選ぶ: 上位 BEAM 件と、段ごとに残りの上位を取ればよい。
    同じ見積もりは「順番」（1つで回したときに初めて出た位置）の早い方を先にする。
    `items` が BEAM 件以下なら全部を返す。`sort` なら予測の順に並べて返す。
    """
    def order(i):
        entry = items[i][1]
        return (-entry[3], entry[4])

    if len(items) <= BEAM:
        kept = list(range(len(items)))
    else:
        profiles = [_profile(key[1]) for key, _ in items]
        top = heapq.nsmallest(BEAM, range(len(items)), key=order)
        quota = BEAM // 20
        per_profile = {}
        for i in top:
            profile = profiles[i]
            per_profile[profile] = per_profile.get(profile, 0) + 1
        in_top = set(top)
        groups = {}
        for i, profile in enumerate(profiles):
            if i not in in_top and per_profile.get(profile, 0) < quota:
                groups.setdefault(profile, []).append(i)
        kept = list(top)
        for profile, group in groups.items():
            kept.extend(heapq.nsmallest(quota - per_profile.get(profile, 0), group, key=order))
    if sort:
        kept.sort(key=order)
    return [items[i] for i in kept]


def _assign_targets(states, rows, parts):
    """行き先の部位数ごとの手間を数え、`parts` 個の担当（`_expand` の `targets`）に分ける。

    1つの部位数の手間が1担当ぶんより多ければ、量子化した合計の1つめの余りでさらに分ける
    （S4 では行き先の部位数が1通りに9割集まる）。手間の大きい順に、いちばん空いている担当へ。
    """
    series_rows = {}
    for _, _, series in rows:
        series_rows[series] = series_rows.get(series, 0) + 1
    work = {}
    for (_, counts), _ in states:
        for series, n in series_rows.items():
            new_counts = _new_counts(counts, series)
            work[new_counts] = work.get(new_counts, 0) + n
    share = sum(work.values()) / parts
    units = []
    for new_counts, amount in work.items():
        modulus = max(1, min(parts, round(amount / share)))
        for remainder in range(modulus):
            units.append((amount / modulus, new_counts, modulus, remainder))
    units.sort(key=lambda unit: -unit[0])
    loads = [0.0] * parts
    assigned = [{} for _ in range(parts)]
    for amount, new_counts, modulus, remainder in units:
        part = loads.index(min(loads))
        loads[part] += amount
        assigned[part].setdefault(new_counts, (modulus, set()))[1].add(remainder)
    return [targets for targets in assigned if targets]


# 1段の組み合わせ（状態の数 × 選択肢の数）がこれより多いときだけワーカーへ分ける
PARALLEL_MIN_WORK = 50_000


def allocations(spec, options_by_slot, job, model, top=8, map=None, chunks=1):
    """予測の良い一式を返す: `[(予測の伸び, 一式), ...]`（予測の高い順）。

    セット効果の段（幻夢/虚蝕の 0-1/2-3/4+ 部位）ごとの最良と、全体の上位 `top` 件。
    `map`（`Evaluator.map`）と `chunks`（ワーカーの数）を渡すと、部位を足す段の組み合わせを
    状態の並びで分けてワーカーで回す。結果は渡さないときとまったく同じ。
    """
    series_names = sorted({
        name for options in options_by_slot.values() for o in options
        for name in allowed_series_names(o.kind, o.level)
    })
    current = {piece.slot: piece for piece in spec.equipment}
    current_vector = {
        slot: tuple(contributions(p, job).get(f, 0.0) for f in RAW_FIELDS)
        for slot, p in current.items()
    }
    current_linear = {
        slot: model.linear_gain({
            f: v for f, v in contributions(p, job).items() if f not in RAW_FIELDS
        })
        for slot, p in current.items()
    }
    slots = [slot for slot in EQUIPMENT_SLOTS if slot in options_by_slot]
    summaries = {
        slot: _summaries(options_by_slot[slot], job, model, series_names) for slot in slots
    }

    def remaining(index):
        """index 以降の部位を今の装備のままにしたときの寄与と点数（ビームの見積もり用）。"""
        vector = [0.0] * len(SUB_STATS)
        linear = 0.0
        for slot in slots[index:]:
            for i, v in enumerate(current_vector[slot.value]):
                vector[i] += v
            linear += current_linear[slot.value]
        return vector, linear

    total_current = [0.0] * len(SUB_STATS)
    for vector in current_vector.values():
        for i, v in enumerate(vector):
            total_current[i] += v
    linear_current = sum(current_linear.values())
    scorer = _Scorer(model, total_current, linear_current)
    estimate = scorer.estimate

    # 状態: (量子化した合計, シリーズごとの部位数) → (1次の点数, 正確な合計, 選んだ行の番号)
    states = {((0,) * len(SUB_STATS), (0,) * len(series_names)): (0.0, (0.0,) * len(SUB_STATS), ())}
    for index, slot in enumerate(slots):
        rows = [(vector, linear, series) for vector, linear, series, _ in summaries[slot]]
        rest = remaining(index + 1)
        items = list(states.items())
        parts = 1
        if map is not None and chunks > 1 and len(items) * len(rows) >= PARALLEL_MIN_WORK:
            parts = chunks
        if parts > 1:
            results = map(_expand, [
                (items, rows, rest, scorer, targets)
                for targets in _assign_targets(items, rows, parts)
            ])
            size = sum(count for count, _ in results)
            grown = [entry for _, part in results for entry in part]
        else:
            size, grown = _expand(items, rows, rest, scorer)
        if size > BEAM:
            grown = _beam(grown)
        else:
            # ビームを通らないときは、1つで回したときの入った順（初めて出た位置の順）
            grown.sort(key=lambda item: item[1][4])
        states = {key: (value, total, chosen) for key, (value, total, chosen, _, _) in grown}

    def pieces_of(chosen):
        return tuple(summaries[slots[j]][i][3] for j, i in enumerate(chosen))

    # 同じ合計・同じセット効果の段の一式は、シリーズの割り当てが違うだけなので
    # 今の装備からの変更が少ないものを1つだけ残す
    empty = ([0.0] * len(SUB_STATS), 0.0)
    best = {}
    for (key, counts), (linear, vector, chosen) in states.items():
        pieces = pieces_of(chosen)
        profile = _profile(counts)
        gain = estimate(vector, linear, empty)
        changes = sum(p != current.get(p.slot) for p in pieces)
        entry = (round(gain, 9), -changes, pieces)
        if (key, profile) not in best or entry[:2] > best[(key, profile)][:2]:
            best[(key, profile)] = entry
    scored = sorted(
        ((gain, changes, profile, pieces) for (_, profile), (gain, changes, pieces) in best.items()),
        key=lambda item: (-item[0], -item[1]),
    )

    chosen, seen_profiles = [], set()
    for gain, _, profile, pieces in scored:
        if profile not in seen_profiles:
            seen_profiles.add(profile)
            chosen.append((gain, pieces))
    for gain, _, profile, pieces in scored[:top]:
        if all(pieces != p for _, p in chosen):
            chosen.append((gain, pieces))
    chosen.sort(key=lambda item: -item[0])
    return chosen
