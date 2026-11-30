"""装備の選択肢の列挙と、ステータスの重みによる配分。

部位ごとに選べるもの（種別・ステータス1~3・レアステータス（蒼海・暁光の武器は武器改造の4枠）・ジェム）を全部並べ
（`piece_options`）、`stat_weights` の重みで点数を付けて部位ごとに最良を取る（`allocate`）。
部位どうしは点数の上で独立なので、部位ごとの最良の組がそのまま全体の最良になる。

例外はシリーズのセット効果で、これは虚妄の何部位が同じシリーズかで決まり、ステータスの
点数には乗らない。そこで「幻夢が 0-1/2-3/4+ 部位 × 虚蝕が 0-1/2-3/4+ 部位」の段ごとに
配分を作り（`allocate_profiles`）、どれが良いかはシミュレーションで決める。
"""

from collections import Counter
from itertools import combinations, permutations, product

from game_data.equipment import tables
from game_data.equipment.equipment_kind import EQUIPMENT_KINDS, RARE_NONE, RARE_WEAPON_MODS
from game_data.equipment.equipment_series import allowed_series
from game_data.equipment.equipment_set import equipment_set
from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS
from game_data.equipment.rare_stat import rare_stat
from optimizer.spec import PieceSpec


# セット効果の段（その部位数以上で次の効果が付く）
SERIES_STEPS = (0, 2, 4)

# 武器改造の効果のうち `Modifier` で効くもの（①②の率・④の増強）を表す擬似のフィールド名の頭。
# `contributions` が「その効果を持つ」を `mod:<名前>: 1` として返し、重み（`Optimizer.measure_weights`）が
# 1つあたりの伸びを持つ。③は生ステータス（`RareStat.field`）なので普通のフィールドとして入る
MOD_PREFIX = "mod:"


def mod_field(name):
    return MOD_PREFIX + name


def is_mod_field(field):
    return field.startswith(MOD_PREFIX)


def mod_of_field(field):
    """擬似のフィールド名 → `RareStat`（武器改造の効果）。"""
    return rare_stat(field[len(MOD_PREFIX):])


def mod_rate(field):
    """武器改造の①②（率に足す効果）なら `(率の名前, 量)`（`stat_model.SUB_STATS` の名前）、それ以外は None。"""
    if not is_mod_field(field):
        return None
    modifier = mod_of_field(field).modifier
    target = getattr(modifier, "field", None)
    if not isinstance(target, str):
        return None
    stat = target[:-len("_bonus")] if target.endswith("_bonus") else target
    if stat not in ("crit", "fast", "luck", "mastery", "versatility"):
        return None
    return stat, modifier.amount


def mod_choices(job, kind=None, level=None):
    """蒼海・暁光の武器改造の4枠の選び方（名前の並び）をすべて返す。

    ①②は順番に意味が無いので、`WEAPON_MOD_COMMON` の順の組み合わせ（同じものは選べない）だけ。
    型の候補（③④）が登録されていなければ空。効果が型で決まっている装備（S2 の蒼海。`kind`/`level` で渡す）は
    その1通りだけ。
    """
    try:
        if kind is not None and level is not None:
            fixed = tables.fixed_weapon_mods(kind, level, job.id)
            if fixed is not None:
                return [tuple(m.name for m in fixed)]
        thirds = tables.weapon_mod_choices(2, job.id)
        fourths = tables.weapon_mod_choices(3, job.id)
    except ValueError:
        return []
    return [
        (first.name, second.name, third.name, fourth.name)
        for first, second in combinations(tables.weapon_mod_choices(0, job.id), 2)
        for third in thirds
        for fourth in fourths
    ]


def _sub_stat_choices(kind, slot, main_stat, pairs=None):
    """選べるステータスの組。`pairs`（ステータス1・2の組の一覧。S4 の金品質の極の武器）を渡すとそれだけに絞る。"""
    stages = kind.chosen_stages
    per_stage = [tables.allowed_sub_stats(kind, stage, slot, main_stat) for stage in stages]
    for combo in product(*per_stage):
        restricted = [s for stage, s in zip(stages, combo) if stage in kind.restricted_stages]
        if len(set(restricted)) != len(restricted):
            continue
        if pairs is not None and tuple(combo[:2]) not in pairs:
            continue
        yield tuple(s.name.lower() for s in combo)


def piece_options(slot, job, levels, gem_grade="kiwami", gem_rarities=None, keep=None):
    """その部位に着けられる装備の選択肢（`PieceSpec`、シリーズ未指定）をすべて返す。

    `levels` は種別名 → レベル（その種別に無いレベルなら、それ以下で一番高いもの）。
    ジェムは数値の確かなもの（レアリティが分かっているもの）だけを、`gem_grade` の等級で使う。

    `keep`（今の部位の `PieceSpec`）を渡すと、種別・品質・完成度をそれに固定する（`Preset.keep_gear`。
    `optimize.py --keep-gear`）。レベルは `levels` の上限のまま（その種別が `levels` に無ければ今のレベルが上限）。
    蒼海・暁光の武器は、レアステータスの代わりに武器改造の4枠の選び方をすべて並べる（`mod_choices`）。
    """
    options = []
    for kind in EQUIPMENT_KINDS:
        if slot not in kind.allowed_slots:
            continue
        if keep is not None:
            if kind.name != keep.kind:
                continue
            cap = levels.get(kind.name, keep.level)
        elif kind.name not in levels:
            continue
        else:
            cap = levels[kind.name]
        usable = [
            lv for lv in kind.allowed_levels
            if lv <= cap and tables.has_values(kind, slot, lv)
        ]
        if not usable:
            continue
        level = max(usable)
        quality, completeness = "gold", 100
        if keep is not None and tables.has_completeness(kind, level):
            quality, completeness = keep.quality, keep.completeness
            if quality == "purple" and kind.name != "kyoku":
                quality = "gold"

        mods_choices = [()]
        if kind.rare_stat_source == RARE_WEAPON_MODS:
            mods_choices = mod_choices(job, kind, level)
            if not mods_choices:
                continue
            rares = [None]
        elif kind.rare_stat_source == RARE_NONE or quality == "purple":
            rares = [None]
        else:
            rares = [
                r.name for r in tables.allowed_rare_stats(
                    slot, job.main_stat, level, kind=kind, job_id=job.id,
                )
            ] or [None]
        gems = [
            g for g in tables.allowed_gems(slot, season=job.season.id, only_season=True)
            if g.rarity is not None and (gem_rarities is None or g.rarity in gem_rarities)
        ]
        gem_choices = [
            (g.name, gem_grade if gem_grade in g.grade_names() else g.grade_names()[-1])
            for g in gems
        ] or [(None, None)]

        pairs = tables.weapon_sub_stat_pairs(kind, slot, level, quality, job.id)
        for subs in _sub_stat_choices(kind, slot, job.main_stat, pairs):
            for rare in rares:
                for mods in mods_choices:
                    for gem, grade in gem_choices:
                        options.append(PieceSpec(
                            slot=slot.value, level=level, kind=kind.name, sub_stats=subs,
                            rare_stat=rare, gem=gem, gem_grade=grade,
                            completeness=completeness, quality=quality, mods=mods,
                        ))
    if keep is not None and not options:
        return [keep]
    return options


_CONTRIBUTIONS = {}


def contributions(piece, job):
    """1部位ぶんの CharacterStat への寄与（フィールド名 → 値）。純粋な足し算なのでキャッシュする。

    武器改造の効果のうち `Modifier` で効くもの（①②④）は、擬似のフィールド `mod:<名前>` に 1 として入る
    （重みはその効果1つの伸び。`Optimizer.measure_weights`）。
    """
    key = (piece, job.id)
    if key not in _CONTRIBUTIONS:
        result = dict(equipment_set(piece.to_equipment()).contributions(job))
        for name in piece.mods:
            if name is not None and rare_stat(name).modifier is not None:
                result[mod_field(name)] = result.get(mod_field(name), 0.0) + 1.0
        _CONTRIBUTIONS[key] = result
    return _CONTRIBUTIONS[key]


def score(piece, job, weights):
    return sum(weights.get(f, 0.0) * v for f, v in contributions(piece, job).items())


def series_capable(options):
    """シリーズを持てる（＝セット効果に数えられる）選択肢があるか。"""
    return any(allowed_series_names(o.kind, o.level) for o in options)


def allowed_series_names(kind_name, level=None):
    kind = next(k for k in EQUIPMENT_KINDS if k.name == kind_name)
    return tuple(s.name for s in allowed_series(kind, level))


def _step(count):
    return max(step for step in SERIES_STEPS if count >= step)


def allocate_profiles(options_by_slot, job, weights):
    """セット効果の段ごとに、点数が最良の一式（`PieceSpec` のタプル）を返す。

    戻り値は `{(幻夢の段, 虚蝕の段): 一式}`。シリーズを持てる種別が2シリーズ以外に
    増えたら、ここを一般化すること（今は虚妄の 幻夢/虚蝕 だけ）。
    """
    scored = {}
    for slot, options in options_by_slot.items():
        ranked = sorted(options, key=lambda o: score(o, job, weights), reverse=True)
        best_any = ranked[0]
        best_series = next((o for o in ranked if allowed_series_names(o.kind, o.level)), None)
        best_plain = next((o for o in ranked if not allowed_series_names(o.kind, o.level)), None)
        scored[slot] = (best_any, best_series, best_plain)

    capable = [slot for slot, (_, s, _) in scored.items() if s is not None]
    fixed = {slot: best for slot, (best, s, _) in scored.items() if s is None}

    def value(piece):
        return score(piece, job, weights) if piece is not None else float("-inf")

    # シリーズ持ちにしたときの得（シリーズ無しの最良との差）が大きい部位から使う
    gain = {
        slot: value(scored[slot][1]) - value(scored[slot][2]) for slot in capable
    }
    order = sorted(capable, key=lambda slot: gain[slot], reverse=True)
    series_names = allowed_series_names(scored[order[0]][1].kind, scored[order[0]][1].level) if order else ()
    if len(series_names) != 2:
        return {(0, 0): tuple(p for p, _, _ in scored.values())}
    first, second = series_names

    profiles = {}
    for a, b in product(range(len(capable) + 1), repeat=2):
        if a + b > len(capable):
            continue
        profile = (_step(a), _step(b))
        pieces = dict(fixed)
        for index, slot in enumerate(order):
            if index < a + b:
                series = first if index < a else second
                pieces[slot] = _with_series(scored[slot][1], series)
            else:
                plain = scored[slot][2]
                if plain is None:
                    pieces = None       # シリーズ持ちしか着けられない部位がある
                    break
                pieces[slot] = plain
        if pieces is None:
            continue
        total = sum(value(p) for p in pieces.values())
        if profile not in profiles or total > profiles[profile][0]:
            profiles[profile] = (total, _ordered(pieces))
    return {profile: pieces for profile, (_, pieces) in profiles.items()}


def _with_series(piece, series):
    from dataclasses import replace
    return replace(piece, series=series)


def _ordered(pieces):
    order = {slot.value: i for i, slot in enumerate(EQUIPMENT_SLOTS)}
    return tuple(sorted(pieces.values(), key=lambda p: order[p.slot]))


def options_by_slot(job, levels, gem_grade="kiwami", gem_rarities=None, keep=None):
    """部位 → 選択肢。`keep`（今の装備の `PieceSpec` の並び）を渡すと部位ごとに種別・品質・完成度を固定する。"""
    current = {piece.slot: piece for piece in (keep or ())}
    return {
        slot: piece_options(slot, job, levels, gem_grade, gem_rarities,
                            keep=current.get(slot.value) if keep is not None else None)
        for slot in EQUIPMENT_SLOTS
    }


def weighted_fields(options_by_slot, job):
    """選択肢に現れるフィールドと、その1部位あたりの最大の寄与（重みを測る摂動量の目安）。"""
    result = {}
    for option_list in options_by_slot.values():
        for piece in option_list:
            for field, amount in contributions(piece, job).items():
                result[field] = max(result.get(field, 0.0), abs(amount))
    return result


# --------------------------------------------------------------------------
# 微調整（1部位の小さな差し替え）
# --------------------------------------------------------------------------

def _is_neighbor(current, option):
    """current から「1か所だけ」変えた選択肢か。

    同じ種別なら ステータスの1段／レアステータス／武器改造の1枠／ジェム のどれか1つだけが違うもの
    （武器改造の①②は順番に意味が無いので、2つの集まりで比べる）。
    種別の違う選択肢はどれも近傍に入れる（段の数が変わるので1か所では表せない。
    `best_moves` が点数の最良の1つに絞る）。シリーズ持ち（虚妄）の種別は変えない——
    部位数がセット効果の段を変えてしまうので、そちらは `allocate_profiles` の段ごとの案に任せる。
    """
    if option.kind != current.kind:
        return (not allowed_series_names(current.kind, current.level)
                and not allowed_series_names(option.kind, option.level))
    differences = sum(a != b for a, b in zip(current.sub_stats, option.sub_stats))
    differences += option.rare_stat != current.rare_stat
    differences += _mod_differences(current.mods, option.mods)
    differences += (option.gem, option.gem_grade) != (current.gem, current.gem_grade)
    return differences == 1


def _mod_differences(current, option):
    """武器改造の4枠で違う所の数（①②は集まりとして比べる）。"""
    if not current and not option:
        return 0
    current = tuple(current) or (None,) * tables.WEAPON_MOD_SLOTS
    option = tuple(option) or (None,) * tables.WEAPON_MOD_SLOTS
    common = Counter(current[:2])
    common.subtract(Counter(option[:2]))
    return (sum(abs(n) for n in common.values()) // 2
            + sum(a != b for a, b in zip(current[2:], option[2:])))


def best_moves(equipment, options_by_slot, job, weights):
    """部位ごとに、重みの点数で一番伸びる1か所の差し替えを返す。

    戻り値は `[(予測の伸び, 部位の値, 新しい PieceSpec), ...]`（伸びの大きい順、正のものだけ）。
    予測は重みによる1次の近似なので、採用は呼び出し側がシミュレーションで決める。
    """
    from dataclasses import replace

    moves = []
    by_value = {slot.value: options for slot, options in options_by_slot.items()}
    for current in equipment:
        base = score(current, job, weights)
        best = None
        for option in by_value.get(current.slot, ()):
            candidate = replace(option, series=current.series) if option.kind == current.kind else option
            if candidate == current or not _is_neighbor(current, candidate):
                continue
            gain = score(candidate, job, weights) - base
            if best is None or gain > best[0]:
                best = (gain, current.slot, candidate)
        if best is not None and best[0] > 0:
            moves.append(best)
    moves.sort(key=lambda move: move[0], reverse=True)
    return moves


def apply_moves(equipment, moves):
    replaced = {slot: piece for _, slot, piece in moves}
    return tuple(replaced.get(piece.slot, piece) for piece in equipment)
