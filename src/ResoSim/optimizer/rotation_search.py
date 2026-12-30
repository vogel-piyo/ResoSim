"""ローテーションの近傍（1か所だけ変えた手順の列）の生成。

ローテーションは `RotationScript`（`scenarios/rotation_script.py`）＝手順のタプルと
周回の開始位置で表す。近傍は次の種類で、どれも1手ぶんの小さな変更:

| 変更 | 内容 |
|---|---|
| 削除 | 手順を1つ外す |
| 入れ替え | 隣り合う2つの手順を入れ替える |
| 挿入 | テンプレートの `rotation_moves`（手順の短い列）を任意の位置へ挿し込む |
| しきい値 | 「待つ」の秒数と、条件（`if`/`wait_until`）の中のしきい値を、種類ごとの幅（`THRESHOLD_DELTAS`。「待つ」は ±0.25/0.5/1秒）だけ増減する（範囲の外には出さない） |
| 待ちの対象 | 「待つ」の対象を `rotation_wait_targets` の別のスキルへ替える |
| 待つ条件 | 「待つ」と「条件で待つ」を、`rotation_moves` に出てくる別の「条件で待つ」へ替える（挿し込むだけでは元の待ちと直列になり、待ちを短くできない） |
| イマジンの対象 | 「切れたイマジンを入れ直す」を片方のイマジンだけ（`"@imagine1"`/`"@imagine2"`）にする・片方だけを両方/もう片方にする（条件の中の手順も） |
| 条件を付ける | 手順を `("if", 条件, 手順)` で包む（条件はテンプレートの `rotation_conditions`） |
| 条件を外す/替える/反転 | `if` を外す・別の候補の条件へ替える・`not` を付け外しする |
| 周回の開始 | 開幕と周回の境目を1つずらす |

条件の付け外しは `conditions` を渡したときだけ作る（空なら以前と同じ近傍）。
`threshold_grid` は近傍とは別に、しきい値1つを広い範囲の格子で動かした候補を作る
（`optimizer/rotation_methods.py` の精度用の手法が、山登りの後に使う）。
条件そのものを組み立てる候補は `optimizer/condition_compose.py`（手法 `compose`）。

周回に「押す」手順が1つも無い候補は時間が進まないので作らない。
採否は他のブロックと同じくレース（実際のシミュレーション）で決める。
"""

from scenarios.rotation_conditions import THRESHOLD_KINDS, numeric_params, replace_at
from scenarios.rotation_script import RotationScript


# 「待つ」の秒数の動かし幅。大きい幅で遠くへ、小さい幅で詰める（1.5 → 1.25 など）
WAIT_DELTAS = (-1.0, -0.5, -0.25, 0.25, 0.5, 1.0)

# しきい値の種類 → 動かし幅（"wait" は「待つ」の秒数。残りは `rotation_conditions` の条件の種類）
THRESHOLD_DELTAS = {
    "wait": WAIT_DELTAS,
    "wait_seconds": WAIT_DELTAS,
    "remaining": WAIT_DELTAS,
    "charge_remaining": WAIT_DELTAS,
    "charges": (-1, 1),
    "buff": WAIT_DELTAS,
    "resource": (-50, -20, -10, 10, 20, 50),
    "resource_pct": (-0.2, -0.1, -0.05, 0.05, 0.1, 0.2),
    "target_pct": (-0.2, -0.1, -0.05, 0.05, 0.1, 0.2),
    "uses": (-1, 1),
    "psychoscope": WAIT_DELTAS,
    "effect_remaining": WAIT_DELTAS,
    "effect_stacks": (-1, 1),
}

# しきい値の範囲（下限, 上限。None は無制限）
_BOUNDS = {"wait": (0.0, None), "wait_seconds": (0.0, None), **THRESHOLD_KINDS}

# 周回に最低1つは要る「時間の進む」手順（条件の付いていないもの）
_ACTING = ("press", "use", "basic_cancel")

# 条件を付けない手順（待つ手順は待つ条件そのものを動かす。条件付きは付け替えで扱う）
_UNGUARDABLE = ("wait", "wait_seconds", "wait_until", "if", "if_steps")


def _auto_assist_left_on(script):
    """条件なしのオートアシストの手順（双炎型の `("auto_assist", スキル)`）のうち最後のものがオンか。

    オンのまま終わるローテーションは、手順が尽きてもオートアシストが戦闘の終わりまで押し続ける。
    """
    toggles = [step for step in script.steps if step[0] == "auto_assist"]
    return bool(toggles) and bool(toggles[-1][1] if len(toggles[-1]) > 1 else ())


def _valid(script):
    if _auto_assist_left_on(script):
        return True
    if not script.cycle:
        return False
    return any(step[0] in _ACTING for step in script.cycle)


def _around(steps, start, end):
    """変更した範囲 steps[start:end] に前後1手ずつを足した窓（手のラベルに使う）。"""
    return tuple(steps[max(0, start - 1):end + 1])


def _region(script, index):
    return "opening" if index < script.loop_from else "cycle"


# 各生成関数は (手のラベル, 候補) を返す。ラベルは「どこを・どう変えたか」を位置の番号ではなく
# **前後の手の並び**で表す。別の場所が変わって番号がずれても、同じ変更には同じラベルが付くので、
# 最適化は前の周回で測った結果を引き継げる（`Optimizer` の手の記憶）。
def _removals(script):
    steps = script.steps
    for i in range(len(steps)):
        loop_from = script.loop_from - (1 if i < script.loop_from else 0)
        key = ("remove", _region(script, i), _around(steps, i, i + 1))
        yield key, RotationScript(steps[:i] + steps[i + 1:], loop_from)


def _swaps(script):
    steps = list(script.steps)
    for i in range(len(steps) - 1):
        if steps[i] == steps[i + 1]:
            continue
        swapped = steps[:]
        swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
        key = ("swap", _region(script, i), _around(script.steps, i, i + 2))
        yield key, RotationScript(tuple(swapped), script.loop_from)


def _insertions(script, moves):
    steps = script.steps
    for move in moves:
        for p in range(len(steps) + 1):
            inserted = steps[:p] + tuple(move) + steps[p:]
            context = _around(steps, p, p)
            if p < script.loop_from:
                yield (("insert", "opening", tuple(move), context),
                       RotationScript(inserted, script.loop_from + len(move)))
            elif p == script.loop_from:
                # 境目への挿入は「開幕の最後」と「周回の最初」の2通り
                yield (("insert", "cycle", tuple(move), context),
                       RotationScript(inserted, script.loop_from))
                yield (("insert", "opening", tuple(move), context),
                       RotationScript(inserted, script.loop_from + len(move)))
            else:
                yield (("insert", "cycle", tuple(move), context),
                       RotationScript(inserted, script.loop_from))


def clamp(kind, value):
    """しきい値を範囲の中に収める（回数は整数、それ以外は小数3桁）。"""
    low, high = _BOUNDS[kind]
    value = max(low, value)
    if high is not None:
        value = min(high, value)
    return int(round(value)) if kind in ("uses", "charges") else round(value, 3)


def step_params(step):
    """手順の中のしきい値を `(位置, 種類, 値)` で列挙する（位置は手順のタプルの入れ子の添字）。"""
    kind = step[0]
    if kind == "wait":
        yield (2,), "wait", step[2]
    elif kind == "wait_seconds":
        yield (1,), "wait_seconds", step[1]
    elif kind in ("if", "wait_until", "if_steps"):
        yield from numeric_params(step[1], (1,))


def _replace_step(script, index, step):
    steps = script.steps
    return script.replace_steps(steps[:index] + (step,) + steps[index + 1:])


def _threshold_changes(script, deltas):
    steps = script.steps
    for i, step in enumerate(steps):
        for path, kind, value in step_params(step):
            for delta in deltas.get(kind, ()):
                new = clamp(kind, value + delta)
                if new != value:
                    variant = replace_at(step, path, new)
                    key = ("threshold", _region(script, i), _around(steps, i, i + 1), path, new)
                    yield key, _replace_step(script, i, variant)


def _wait_changes(script, wait_targets):
    steps = script.steps
    for i, step in enumerate(steps):
        if step[0] != "wait":
            continue
        _, name, seconds = step
        for other in wait_targets:
            if other != name:
                variant = ("wait", other, seconds)
                key = ("wait", _region(script, i), _around(steps, i, i + 1), variant)
                yield key, _replace_step(script, i, variant)


def wait_conditions(moves):
    """挿し込む手順の候補に出てくる「条件で待つ」の条件（重複なし・出てきた順）。"""
    return tuple(dict.fromkeys(
        step[1] for move in moves for step in move if step[0] == "wait_until"))


def _wait_condition_changes(script, conditions):
    """「待つ」「条件で待つ」を別の条件で待つ形に替える。"""
    steps = script.steps
    for i, step in enumerate(steps):
        if step[0] not in ("wait", "wait_until"):
            continue
        for condition in conditions:
            variant = ("wait_until", condition)
            if variant != step:
                key = ("rewait", _region(script, i), _around(steps, i, i + 1), condition)
                yield key, _replace_step(script, i, variant)


# 「入れ直す」の対象。名前ではなく枠で書く（最適化はイマジンを差し替えるので、名前だと装備していない
# ものを指しうる）
IMAGINE_TARGETS = (("imagines",), ("imagine", "@imagine1"), ("imagine", "@imagine2"))


def _imagine_target_changes(script):
    """入れ直すイマジンを両方 ⇔ 片方だけに替える。前半の入れ直しで、主役（イグニッションに合わせたい
    ムークボスなど）は動かさず相方だけ回数を増やす形は、削除・挿入の1手では届かない。"""
    steps = script.steps
    for i, step in enumerate(steps):
        guarded = step[0] == "if"
        inner = step[2] if guarded else step
        if inner not in IMAGINE_TARGETS:
            continue
        for other in IMAGINE_TARGETS:
            if other != inner:
                variant = ("if", step[1], other) if guarded else other
                key = ("imagine", _region(script, i), _around(steps, i, i + 1), other)
                yield key, _replace_step(script, i, variant)


def _guards(script, conditions):
    """条件を付ける・外す・替える・反転する（`conditions` が空なら何も作らない）。"""
    if not conditions:
        return
    steps = script.steps
    for i, step in enumerate(steps):
        region, around = _region(script, i), _around(steps, i, i + 1)
        if step[0] == "if":
            _, condition, inner = step
            yield ("unguard", region, around), _replace_step(script, i, inner)
            negated = condition[1] if condition[0] == "not" else ("not", condition)
            yield ("negate", region, around), _replace_step(script, i, ("if", negated, inner))
            for other in conditions:
                if other != condition:
                    yield (("reguard", region, around, other),
                           _replace_step(script, i, ("if", other, inner)))
        elif step[0] not in _UNGUARDABLE:
            for condition in conditions:
                yield (("guard", region, around, condition),
                       _replace_step(script, i, ("if", condition, step)))


def threshold_grid(script, deltas, points):
    """しきい値1つを、種類ごとの最小の幅の ±1〜±`points` 倍に動かした候補（ラベル付き）。

    近傍の ±幅 は1歩ずつしか動かないので、評価の揺れで止まった所から遠くの良い値へ届かない。
    こちらは1つのしきい値の広い範囲を一度にレースへかける（座標ごとの線探索）。
    """
    steps = script.steps
    seen = set()
    for i, step in enumerate(steps):
        for path, kind, value in step_params(step):
            widths = [abs(d) for d in deltas.get(kind, ()) if d]
            if not widths:
                continue
            width = min(widths)
            for k in range(-points, points + 1):
                new = clamp(kind, value + k * width)
                if new == value:
                    continue
                candidate = _replace_step(script, i, replace_at(step, path, new))
                if candidate in seen:
                    continue
                seen.add(candidate)
                key = ("line", _region(script, i), _around(steps, i, i + 1), path, new)
                yield key, candidate


def _loop_shifts(script):
    for loop_from in (script.loop_from - 1, script.loop_from + 1):
        if 0 <= loop_from < len(script.steps):
            key = ("loop", loop_from - script.loop_from,
                   _around(script.steps, script.loop_from, script.loop_from))
            yield key, RotationScript(script.steps, loop_from)


def labeled_rotation_neighbors(script, moves=(), wait_targets=(), conditions=(), deltas=None):
    """1か所だけ変えたローテーションの `(手のラベル, 候補)` の一覧（候補の重複なし・元のものは含まない）。

    `conditions` は付けてみる条件の候補（空なら条件の付け外しはしない）、`deltas` はしきい値の
    動かし幅（種類 → 幅の並び。None なら `THRESHOLD_DELTAS`）。
    """
    generated = (
        *_removals(script),
        *_swaps(script),
        *_insertions(script, moves),
        *_threshold_changes(script, THRESHOLD_DELTAS if deltas is None else deltas),
        *_wait_changes(script, wait_targets),
        *_wait_condition_changes(script, wait_conditions(moves)),
        *_imagine_target_changes(script),
        *_guards(script, conditions),
        *_loop_shifts(script),
    )
    return number_labels(script, generated)


def number_labels(script, generated):
    """`(手のラベル, 候補)` の並びから、元と同じもの・重複・組めないものを除き、ラベルを一意にする。"""
    seen = set()
    occurrences = {}
    result = []
    for key, candidate in generated:
        # 同じ並びが2か所にあれば（周回の中の同じ区切りの繰り返しなど）、何番目かで区別する
        occurrence = occurrences.get(key, 0)
        occurrences[key] = occurrence + 1
        if candidate == script or candidate in seen or not _valid(candidate):
            continue
        seen.add(candidate)
        result.append((key + (occurrence,), candidate))
    return result


def rotation_neighbors(script, moves=(), wait_targets=(), conditions=(), deltas=None):
    """1か所だけ変えたローテーションの一覧（重複なし・元のものは含まない）。"""
    return [
        candidate for _, candidate
        in labeled_rotation_neighbors(script, moves, wait_targets, conditions, deltas)
    ]


# ----------------------------------------------------------------
# 簡潔さ（手法 `concise`）
# ----------------------------------------------------------------
# 数えない手順: 直前に押したスキルと同じボタンの続き（ラースアクスの2〜4段目）
_FOLLOW_UPS = ("wrath_axe",)


def _condition_size(condition):
    """条件の中の、見て判断するものの数（`not` は数えない）。"""
    if condition[0] == "not":
        return _condition_size(condition[1])
    if condition[0] in ("and", "or"):
        return sum(_condition_size(inner) for inner in condition[1:])
    return 1


def step_complexity(step):
    """手順1つの手数。押す・待つは1、通常攻撃キャンセルは2つ押すので2、条件は見て判断するもの1つごとに1を足す。

    「条件で待つ」は、待つこと自体が条件1つを見る手なので、2つめの条件から足す。
    """
    kind = step[0]
    if kind in _FOLLOW_UPS:
        return 0
    if kind == "basic_cancel":
        return 2
    if kind == "wait_until":
        return _condition_size(step[1])
    if kind == "if":
        return _condition_size(step[1]) + step_complexity(step[2])
    if kind == "if_steps":
        return _condition_size(step[1]) + sum(step_complexity(inner) for inner in step[2])
    return 1


def complexity(script):
    """ローテーションの手数（開幕も周回も同じに数える）。"""
    return sum(step_complexity(step) for step in script.steps)


def one_lap(script):
    """同じ並びの繰り返しだけでできた周回を、1周ぶんにしたもの（繰り返しでなければそのまま）。"""
    cycle, count = script.cycle, len(script.cycle)
    for length in range(1, count):
        if count % length == 0 and cycle == cycle[:length] * (count // length):
            return RotationScript(script.opening + cycle[:length], script.loop_from)
    return script


def laps(script):
    """周回の一部だけを1周として繰り返す案（同じ手が2度出てくる所の間。重複なし・元の周回は含まない）。

    2周ぶんを並べた周回（1周目と2周目で少し違う手にしたもの）から、どちらかの1周を取り出すのに使う。
    周回はつながっているので、終わりから始めへまたぐ区間も作る。開幕はそのまま。
    """
    cycle, count = script.cycle, len(script.cycle)
    result = []
    for start in range(count):
        for length in range(1, count):
            if cycle[start] != cycle[(start + length) % count]:
                continue
            lap = tuple(cycle[(start + i) % count] for i in range(length))
            result.append(RotationScript(script.opening + lap, script.loop_from))
    return [candidate for candidate in dict.fromkeys(result) if _valid(candidate)]


# ----------------------------------------------------------------
# 装備しているスキルに合わせる（マスタリースキルの差し替え用）
# ----------------------------------------------------------------
def step_skills(step, step_skill_map=()):
    """手順が名前で触れている文字列の集合（条件・入れ子の手順の中も）。

    `step_skill_map` は名前を書かずにスキルに頼る手順の種類 → スキル名
    （`Template.rotation_step_skills`。炎舞の `("crimson",)` はラーヴァ）。
    """
    names = set()
    stack = [step]
    while stack:
        item = stack.pop()
        if isinstance(item, tuple):
            stack.extend(item)
        elif isinstance(item, str):
            names.add(item)
    mapping = dict(step_skill_map)
    if step and step[0] in mapping:
        names.add(mapping[step[0]])
    return names


def uses_any(step, skills, step_skill_map=()):
    return not step_skills(step, step_skill_map).isdisjoint(skills)


def without_skills(script, skills, step_skill_map=()):
    """`skills` のどれかに触れる手順を取り除いた手順の列（周回の開始位置も合わせてずらす）。"""
    steps = []
    loop_from = script.loop_from
    for index, step in enumerate(script.steps):
        if uses_any(step, skills, step_skill_map):
            if index < script.loop_from:
                loop_from -= 1
            continue
        steps.append(step)
    return RotationScript(tuple(steps), loop_from)
