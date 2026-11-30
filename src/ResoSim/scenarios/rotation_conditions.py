"""ローテーションの手順に付ける「条件」の語彙。

条件は**文字列と数値のタプル**で書く（`RotationScript` と同じく、ハッシュ・pickle でき、
最適化が候補として扱えるように）。`compile_condition` が `predicate(simulator) -> bool` に直す。

| 条件 | 意味 |
|---|---|
| `("resource", 名前, 比較, 値)` | リソースの量（霊火 `frame_energy`・炎魂 `frame_soul` など） |
| `("resource_pct", 名前, 比較, 割合)` | リソースの上限に対する割合（0〜1。`hp`・`crimson_gauge` など） |
| `("remaining", スキル, 比較, 秒)` | そのスキルの**表示上の**残りリキャスト（「待つ」と同じ読み方） |
| `("charges", スキル, 比較, 個数)` | そのスキルの今のチャージ数 |
| `("charge_remaining", スキル, 比較, 秒)` | 回復中のチャージが戻るまでの**表示上の**残り（チャージが満タンなら0）。`remaining` はチャージが残っているとリキャスト（クロスなら0.5秒）しか見ないので、「次のクロスまでにチャージが戻るか」はこちらで書く |
| `("buff", スキル, 比較, 秒)` | そのスキルが付けるバフ（`スキルの型.Buff`）の残り秒。付いていなければ0 |
| `("active", スキル)` | そのスキルが付けるバフが付いている（失効する瞬間も、外れるまでは付いている）。`buff`/`active` が見るのは**そのスキル自身のバフ**（`スキルの型.Buff`）だけで、持たないスキル（クロスなど）では常に付いていない |
| `("effect", 効果)` | アビリティ・心相晶などが付ける効果（`scenarios/rotation_effects.py` の `EFFECTS` の名前。クロスラッシュ `cross_rush` など）が付いている |
| `("effect_remaining", 効果, 比較, 秒)` | その効果の残り秒（付いていなければ0） |
| `("effect_stacks", 効果, 比較, 個数)` | その効果のスタック数（スタックしない効果は付いていれば1、付いていなければ0） |
| `("ready", スキル)` | リキャストが明けていて、スキル固有の使用条件も満たす（コストは見ない） |
| `("channeling", スキル)` | そのスキルを実行中（発動・詠唱・発動の継続のどれか）。`("not", ("channeling", "burning_rush"))` で「ラッシュが止まった」 |
| `("imagine_expired", スキル)` | そのイマジンが使えて、効果が切れている |
| `("target_pct", 比較, 割合)` | 対象のHPの割合（対象が無ければ1） |
| `("psychoscope", 比較, 秒)` | 心相晶の固有効果が次に発動できるまでの残り秒（夢幻の矢・夢幻アローレイン・幻夢の断罪・イマジンインパクト・幻滅の崩壊。Maxroll の S4 の炎舞の「Phantom Arrow Psychoscope が残り約1.25秒になるまでラッシュ」）。明けていれば0、リキャストを持たない投影でも0。残りは実時間（リキャスト速度は掛からない） |
| `("uses", スキル, 比較, 回数)` | このローテーションでそのスキルを押して出た回数 |
| `("not", 条件)` / `("and", 条件, ...)` / `("or", 条件, ...)` | 組み合わせ |
| その他 | `compile_script(..., conditions=...)` に渡したジョブ固有の条件（例: `("crimson_ready",)`） |

比較は `"<"`/`"<="`/`">"`/`">="`。**しきい値は常に条件の最後の要素**で、最適化はそこを動かす
（`THRESHOLD_KINDS` に載っている種類だけ。`numeric_params`）。

スキル名の代わりに `"@imagine1"`/`"@imagine2"` と書くと、装備しているイマジンの1つめ/2つめになる
（最適化はイマジンを差し替えるので、条件に名前を書くと装備していないイマジンを指してしまう）。
"""

import operator

from game_data.battle_helpers import count_active, counter, target_state


OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}

# しきい値（最後の要素）を持つ条件の種類と、しきい値の取りうる範囲（下限, 上限。None は無制限）
THRESHOLD_KINDS = {
    "resource": (0.0, None),
    "resource_pct": (0.0, 1.0),
    "remaining": (0.0, None),
    "charges": (0, None),
    "charge_remaining": (0.0, None),
    "buff": (0.0, None),
    "target_pct": (0.0, 1.0),
    "uses": (0, None),
    "psychoscope": (0.0, None),
    "effect_remaining": (0.0, None),
    "effect_stacks": (0, None),
}

# スキル名を書く位置（条件の種類 → 何番目の要素か）。"@imagineN" の解決に使う
_SKILL_ARG = {
    "active": 1, "remaining": 1, "charges": 1, "charge_remaining": 1, "buff": 1, "ready": 1,
    "imagine_expired": 1, "uses": 1, "channeling": 1,
}

IMAGINE_SLOTS = {"@imagine1": 0, "@imagine2": 1}


def resolve_skill(name, imagines):
    """`"@imagine1"` などを装備しているイマジンの名前にする（それ以外はそのまま）。"""
    slot = IMAGINE_SLOTS.get(name)
    if slot is None:
        return name
    if slot >= len(imagines):
        raise ValueError(f"{name} を指定したが、イマジンは {len(imagines)} 体しか装備していない")
    return imagines[slot]


def uses_key(name):
    """「押して出た回数」を数える `BattleState` の動的属性の名前。"""
    return f"_rotation_uses/{name}"


def _skill(simulator, name):
    return simulator.character.skill(name)


def _buff_remaining(simulator, name):
    buff_type = getattr(type(_skill(simulator, name)), "Buff", None)
    return 0.0 if buff_type is None else _remaining_of(simulator, buff_type)


def _remaining_of(simulator, buff_type):
    state = simulator.state
    remaining = [
        a.expire_time - state.time for a in state.active_modifiers
        if isinstance(a.modifier, buff_type)
    ]
    return max(remaining, default=0.0)


def _buff_active(simulator, name):
    buff_type = getattr(type(_skill(simulator, name)), "Buff", None)
    return buff_type is not None and count_active(simulator.state, buff_type) > 0


def _imagine_expired(simulator, name):
    skill = _skill(simulator, name)
    state = simulator.state
    active = getattr(skill, "effect_active", None)
    if active is not None:
        expired = not active(state)
    else:
        expired = count_active(state, type(skill).Buff) == 0
    return state.recasts.ready(skill, state.time) and expired


def _ready(simulator, name):
    skill = _skill(simulator, name)
    state = simulator.state
    return state.recasts.ready(skill, state.time) and skill.can_use(simulator)


def psychoscope_remaining(simulator):
    """心相晶の固有効果が次に発動できるまでの残り秒（`psychoscope_ready_time` を持つノードが無ければ0）。"""
    state = simulator.state
    for modifier in simulator.character.factor_modifiers or ():
        ready_time = getattr(modifier, "psychoscope_ready_time", None)
        if ready_time is None:
            continue
        ready = ready_time(state)
        if ready is not None:
            return max(ready - state.time, 0.0)
    return 0.0


def compile_condition(condition, imagines=(), extra=None):
    """条件のタプルを `predicate(simulator)` にする。"""
    kind, *args = condition
    if extra and kind in extra:
        return extra[kind](*args)
    if kind == "not":
        inner = compile_condition(args[0], imagines, extra)
        return lambda s: not inner(s)
    if kind in ("and", "or"):
        parts = [compile_condition(c, imagines, extra) for c in args]
        combine = all if kind == "and" else any
        return lambda s: combine(p(s) for p in parts)
    if kind in _SKILL_ARG:
        args[0] = resolve_skill(args[0], imagines)
    if kind == "ready":
        name, = args
        return lambda s: _ready(s, name)
    if kind == "active":
        name, = args
        return lambda s: _buff_active(s, name)
    if kind == "imagine_expired":
        name, = args
        return lambda s: _imagine_expired(s, name)
    if kind == "channeling":
        name, = args

        def running(s):
            activity = s.state.activity
            return activity is not None and activity.skill.name == name
        return running
    if kind == "target_pct":
        op, value = args
        compare = OPS[op]

        def target_ratio(s):
            target = target_state(s.state)
            return 1.0 if target is None else target.hp / target.max_hp
        return lambda s: compare(target_ratio(s), value)
    if kind == "psychoscope":
        op, value = args
        compare = OPS[op]
        return lambda s: compare(psychoscope_remaining(s), value)
    if kind in ("effect", "effect_remaining", "effect_stacks"):
        from scenarios.rotation_effects import effect

        buff_type = effect(args[0]).buff_type
        if kind == "effect":
            return lambda s: count_active(s.state, buff_type) > 0
        _, op, value = args
        compare = OPS[op]
        if kind == "effect_stacks":
            return lambda s: compare(count_active(s.state, buff_type), value)
        return lambda s: compare(_remaining_of(s, buff_type), value)

    name, op, value = args
    compare = OPS[op]
    if kind == "resource":
        return lambda s: compare(s.state.resources.get(name).current, value)
    if kind == "resource_pct":
        def ratio(s):
            resource = s.state.resources.get(name)
            return resource.current / resource.maximum if resource.maximum else 0.0
        return lambda s: compare(ratio(s), value)
    if kind == "remaining":
        def left(s):
            return s.state.recasts.displayed_remaining(_skill(s, name), s.state.time)
        return lambda s: compare(left(s), value)
    if kind == "charges":
        return lambda s: compare(s.state.recasts.charges(_skill(s, name), s.state.time), value)
    if kind == "charge_remaining":
        def charge_left(s):
            return s.state.recasts.displayed_charge_remaining(_skill(s, name), s.state.time)
        return lambda s: compare(charge_left(s), value)
    if kind == "buff":
        return lambda s: compare(_buff_remaining(s, name), value)
    if kind == "uses":
        key = uses_key(name)
        return lambda s: compare(counter(s.state, key).value, value)
    raise ValueError(f"Unknown rotation condition: {condition!r}")


# ----------------------------------------------------------------
# 最適化用: 条件の中のしきい値を探す・差し替える
# ----------------------------------------------------------------
def numeric_params(condition, path=()):
    """条件の中のしきい値を `(位置, 種類, 値)` で列挙する（位置は入れ子の添字の並び）。"""
    kind = condition[0]
    if kind == "not":
        yield from numeric_params(condition[1], path + (1,))
    elif kind in ("and", "or"):
        for index, inner in enumerate(condition[1:], start=1):
            yield from numeric_params(inner, path + (index,))
    elif kind in THRESHOLD_KINDS:
        yield path + (len(condition) - 1,), kind, condition[-1]


def replace_at(value, path, new):
    """入れ子のタプルの `path` の位置を `new` に替えたもの。"""
    if not path:
        return new
    head, *rest = path
    return value[:head] + (replace_at(value[head], tuple(rest), new),) + value[head + 1:]


def clamp_threshold(kind, value):
    low, high = THRESHOLD_KINDS[kind]
    value = max(low, value)
    if high is not None:
        value = min(high, value)
    if kind in ("uses", "charges", "effect_stacks"):
        return int(round(value))
    return round(value, 3)


# ----------------------------------------------------------------
# 表示
# ----------------------------------------------------------------
_OP_TEXT = {"<": "<", "<=": "≦", ">": ">", ">=": "≧"}


def format_condition(condition, names=None):
    names = names or {}
    kind, *args = condition

    def skill(name):
        return names.get(name, name)

    if kind == "not":
        return f"not（{format_condition(args[0], names)}）"
    if kind in ("and", "or"):
        joiner = " かつ " if kind == "and" else " または "
        return joiner.join(f"（{format_condition(c, names)}）" for c in args)
    if kind == "ready":
        return f"{skill(args[0])} が使える"
    if kind == "active":
        return f"{skill(args[0])} のバフ中"
    if kind == "imagine_expired":
        return f"{skill(args[0])} が切れていて使える"
    if kind == "channeling":
        return f"{skill(args[0])} の実行中"
    if kind == "target_pct":
        return f"対象のHP {_OP_TEXT[args[0]]} {args[1] * 100:g}%"
    if kind == "psychoscope":
        return f"心相晶の固有効果のリキャストの残り {_OP_TEXT[args[0]]} {args[1]:g}秒"
    if kind in ("effect", "effect_remaining", "effect_stacks"):
        from scenarios.rotation_effects import EFFECTS

        label = names.get(args[0]) or (EFFECTS[args[0]].label if args[0] in EFFECTS else args[0])
        if kind == "effect":
            return f"{label} が付いている"
        op, value = _OP_TEXT[args[1]], args[2]
        if kind == "effect_stacks":
            return f"{label} のスタック {op} {value:g}"
        return f"{label} の残り {op} {value:g}秒"
    if kind in THRESHOLD_KINDS:
        name, op, value = args
        op = _OP_TEXT[op]
        if kind == "resource":
            return f"{skill(name)} {op} {value:g}"
        if kind == "resource_pct":
            return f"{skill(name)} {op} {value * 100:g}%"
        if kind == "remaining":
            return f"{skill(name)} の残り {op} {value:g}秒"
        if kind == "charges":
            return f"{skill(name)} のチャージ {op} {value:g}"
        if kind == "charge_remaining":
            return f"{skill(name)} の次のチャージまで {op} {value:g}秒"
        if kind == "buff":
            return f"{skill(name)} のバフの残り {op} {value:g}秒"
        if kind == "uses":
            return f"{skill(name)} を押した回数 {op} {value:g}"
    if not args and kind in names:
        return names[kind]   # 引数の無いジョブ固有の条件（`("boiling",)` など）は names に表示名を渡す
    return " ".join(str(part) for part in condition)
