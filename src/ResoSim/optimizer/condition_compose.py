"""ローテーションの条件（`and`/`or`）を最適化が自分で組み立てる部品（手法 `compose`）。

ほかの手法は、テンプレートに書いてある条件の候補（`rotation_moves`/`rotation_conditions`）を付け替えるだけで、
候補に無い形は、どれだけ登っても見つからない。ここでは装備しているスキルとアビリティから条件の**部品**
（`condition_atoms`）を作り、次の2つで組む。

| 関数 | 内容 | 使う所 |
|---|---|---|
| `composed_neighbors` | 今の条件の1か所だけを変える（部品を `and`/`or` で足す・部品に替える・`and`⇔`or`・1つ外す） | 山登りの近傍 |
| `enumerated_waits` | 周回の「待つ」を、部品3つまでで書ける条件のすべてに替える | 登り終わった後 |

1つずつの組み立てだけでは「Aの残りが少ない **かつ** Bのチャージがある」のように、2つ同時に入って初めて良くなる条件に
届かないので、総当たりの段がある。最後に `simplified` で、効いていない部品を外す（`Optimizer.prune_rotation`）。

しきい値は部品の仮の値から始めて、いつものしきい値の近傍が動かす。
"""

from itertools import combinations

from optimizer.rotation_search import _around, _region, _replace_step, number_labels, wait_conditions
from scenarios.rotation_effects import EFFECTS


# 1つの条件に入れる部品の数の上限（1つずつ組み立てるとき。総当たりは3つまで）
MAX_ATOMS = 4

# 部品のしきい値の仮の値（`numeric_params` のしきい値として、山登りが動かす）
CHARGE_SOON = 1.5
EFFECT_ENDING = 0.3

_COMBINERS = ("and", "or")


def _is_atom(condition):
    """`and`/`or` で組んだ条件ではない（`not` で包んだものは、ひとまとまりの部品として扱う）。"""
    return condition[0] not in _COMBINERS


def atom_count(condition):
    if _is_atom(condition):
        return 1
    return sum(atom_count(inner) for inner in condition[1:])


def normalize(condition):
    """同じ演算子の入れ子をまとめ、同じ条件の重複を除き、1つだけになれば外す（意味は変わらない）。"""
    if _is_atom(condition):
        return condition
    kind = condition[0]
    parts = []
    for inner in condition[1:]:
        inner = normalize(inner)
        for part in (inner[1:] if inner[0] == kind else (inner,)):
            if part not in parts:
                parts.append(part)
    return parts[0] if len(parts) == 1 else (kind, *parts)


def _changes(condition, atoms):
    if _is_atom(condition):
        yield from atoms
    for atom in atoms:
        yield ("or", condition, atom)
        yield ("and", condition, atom)
    if not _is_atom(condition):
        kind, *parts = condition
        yield ("or" if kind == "and" else "and", *parts)
        yield from _without_one(condition)
        for index, part in enumerate(parts, start=1):
            for changed in _changes(part, atoms):
                yield condition[:index] + (changed,) + condition[index + 1:]


def _without_one(condition):
    """`and`/`or` のすぐ下の条件を1つ外したもの。"""
    for index in range(1, len(condition)):
        yield condition[:index] + condition[index + 1:]


def variants(condition, atoms, max_atoms=MAX_ATOMS):
    """条件の1か所だけを変えたもの（重複なし・元と同じものは含まない）。"""
    original = normalize(condition)
    changed = dict.fromkeys(normalize(c) for c in _changes(condition, atoms))
    return [c for c in changed if c != original and atom_count(c) <= max_atoms]


def simplified(condition):
    """条件の中の部品を1つだけ外したもの（深い所も。組んだ条件でなければ空）。"""
    if condition[0] == "not":
        return [("not", inner) for inner in simplified(condition[1])]
    if _is_atom(condition):
        return []
    result = list(_without_one(condition))
    for index in range(1, len(condition)):
        result += [condition[:index] + (inner,) + condition[index + 1:]
                   for inner in simplified(condition[index])]
    return list(dict.fromkeys(normalize(c) for c in result))


def forms(atoms):
    """部品3つまでで書ける条件のすべて（部品1つ・2つの `and`/`or`・`(a∧b)∨c`・`(a∨b)∧c`・`a∨b∨c`）。

    `a∧b∧c` は入れない（待つ条件としては、真になる時がほとんど無い）。
    """
    result = list(atoms)
    pairs = list(combinations(atoms, 2))
    for a, b in pairs:
        result += [("and", a, b), ("or", a, b)]
    for a, b in pairs:
        for c in atoms:
            if c not in (a, b):
                result += [("or", ("and", a, b), c), ("and", ("or", a, b), c)]
    result += [("or", *three) for three in combinations(atoms, 3)]
    return result


# ----------------------------------------------------------------
# 部品
# ----------------------------------------------------------------
def _leaves(condition):
    kind = condition[0]
    if kind == "not":
        yield from _leaves(condition[1])
    elif kind in _COMBINERS:
        for inner in condition[1:]:
            yield from _leaves(inner)
    else:
        yield condition


def condition_atoms(character, ability_ids, moves=(), conditions=()):
    """そのビルドで使える条件の部品。

    - 装備しているスキル（イマジンを除く）: リキャストが明けた・チャージがある・次のチャージがもうすぐ戻る
      （2つ以上貯められるものだけ）・マスタリースキル自身のバフ中・発動の継続が止まった
    - アビリティが付ける効果（`EFFECTS` のうち `ability` を選んでいるもの）: もうすぐ切れる
    - リソースの量とジョブ固有の条件: テンプレートの候補（`moves`/`conditions`。装備していないスキルに触れるものは
      呼ぶ側が除いておく）に出てくるもの
    """
    from engine.simulator import Simulator

    recasts = Simulator(character).state.recasts   # 最大チャージ数はアビリティで増える
    atoms = []
    for skill in character.skills:
        if skill.name is None or skill.skill_type in (None, "imagine"):
            continue
        if skill.recast:
            atoms.append(("remaining", skill.name, "<=", 0.0))
            if recasts.max_charges(skill) > 1:
                atoms += [("charges", skill.name, ">=", 1),
                          ("charge_remaining", skill.name, "<=", CHARGE_SOON)]
        if skill.skill_type == "mastery" and hasattr(type(skill), "Buff"):
            atoms.append(("active", skill.name))
        if skill.channel:
            atoms.append(("not", ("channeling", skill.name)))
    for name, effect in EFFECTS.items():
        if effect.ability in ability_ids:
            atoms.append(("effect_remaining", name, "<=", EFFECT_ENDING))
    from_moves = list(wait_conditions(moves)) + [
        step[1] for move in moves for step in move if step[0] == "if"]
    for condition in from_moves:
        atoms += [c for c in _leaves(condition) if c[0] in ("resource", "resource_pct") or len(c) == 1]
    atoms += [leaf for condition in conditions for leaf in _leaves(condition) if len(leaf) == 1]
    return tuple(dict.fromkeys(atoms))


# ----------------------------------------------------------------
# ローテーションの候補
# ----------------------------------------------------------------
def composed_neighbors(script, atoms):
    """「待つ」「条件で待つ」「もし」の条件を1か所だけ組み替えた `(手のラベル, 候補)` の一覧。"""
    def generate():
        for i, step in enumerate(script.steps):
            if step[0] == "wait":
                condition = ("remaining", step[1], "<=", step[2])
            elif step[0] in ("wait_until", "if"):
                condition = step[1]
            else:
                continue
            for changed in variants(condition, atoms):
                new = ("if", changed, step[2]) if step[0] == "if" else ("wait_until", changed)
                key = ("compose", _region(script, i), _around(script.steps, i, i + 1), changed)
                yield key, _replace_step(script, i, new)
    return number_labels(script, generate())


def enumerated_waits(script, atoms):
    """周回の「待つ」手順1つを、部品3つまでの条件（`forms`）のどれかで待つ形に替えた候補の一覧。"""
    conditions = forms(atoms)

    def generate():
        for i, step in enumerate(script.steps):
            if i < script.loop_from or step[0] not in ("wait", "wait_until", "wait_seconds"):
                continue
            for condition in conditions:
                key = ("form", _around(script.steps, i, i + 1), condition)
                yield key, _replace_step(script, i, ("wait_until", condition))
    return number_labels(script, generate())
