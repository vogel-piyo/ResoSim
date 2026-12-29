"""ローテーションを「手順の列」で書くための小さな言語。

`Rotation`（`engine/rotation/rotation.py`）は `Action` のオブジェクトを並べるので、
ラムダを含み、ハッシュもできない。最適化はローテーションを候補として大量に作り、
プロセスをまたいで送ってキャッシュのキーにするので、**文字列と数値のタプルだけ**で
書ける形を別に用意する（`RotationScript`）。`compile_script` が `Rotation` に直す。

手順（step）はタプルで、先頭が種類:

| 手順 | 意味 |
|---|---|
| `("press", スキル)` | **出るまで待って押す**（上限なし）。待っても出ない理由——コスト不足・待っても解けない使用条件（HP不足・派生中など）——があれば、待たずに飛ばす。待っている間にそうなったら（ラッシュの払いで霊火が減ったなど）、その時点で諦めて次へ進む。待てば解けるのはリキャスト・チャージ・ラッシュのロック・スタミナ（`skip_reason`） |
| `("use", スキル)` | その場で押す（使えなければ黙って飛ばされる） |
| `("wait", スキル, 秒)` | そのスキルの**表示上の**残りリキャストが「秒」以下になるまで次の手を待つ（リキャスト速度が上がっていると表示は実時間より速く減る）。直前に押した発動の継続（ラッシュ）は押しっぱなしのまま続く |
| `("imagines",)` | 効果が切れていて使えるイマジンを入れ直す |
| `("imagine", スキル)` | そのイマジンだけ、効果が切れていて使えれば入れ直す（`"@imagine1"` も可） |
| `("if", 条件, 手順)` | 条件が真のときだけ手順を行う（偽なら飛ばす。判定は手順の最初の行動と同じ時刻） |
| `("if_steps", 条件, (手順, ...))` | 条件が真のときだけ一連の手順をまとめて行う（判定は最初の手順の最初の行動の時刻に1回）。**最適化はこの手順を作らない**（候補が増えすぎるため。GUI・JSON で組む。組んだものは最適化でも消す・しきい値を動かすことはある） |
| `("wait_seconds", 秒)` | 何も押さずに「秒」だけ次の手を待つ。この手順に来た時点（前の手を押した時点。発動中も数える）から数える。直前に押した発動の継続（ラッシュ）は押しっぱなしのまま続く |
| `("wait_until", 条件)` | 条件が真になるまで次の手を待つ（最大 `WAIT_UNTIL_LIMIT` 秒）。直前のラッシュは押しっぱなし |
| `("basic_cancel", スキル)` / `("basic_cancel", スキル, 秒)` | **通常攻撃キャンセル**: スキルが使えるようになるまで待って（「押す」と同じく出るまで待ち、待っても出なければ飛ばす）通常攻撃を押し、中止できるようになったらすぐ（秒を書けば通常攻撃から少なくともその秒だけ後に）スキルを押す。通常攻撃のモーションは出ないが押したことになる（`Skill.cancelable_by`）。秒が段の最初のヒットより後なら、ヒットの後で中止して押す（まだ出ていないヒットは出ない） |
| その他 | `compile_script(..., extra=...)` に渡したジョブ固有の手順（例: `("crimson",)`） |

`steps[:loop_from]` が開幕、`steps[loop_from:]` が周回で、周回は戦闘時間の打ち切りまで
繰り返す（`Rotation` の `cycle`。戦闘時間の無い実行では `CYCLE_REPEATS` 周で終わる）。

条件の書き方は `scenarios/rotation_conditions.py`（リソース・残りリキャスト・バフの残り・
押した回数など。ジョブ固有の条件は `compile_script(..., conditions=...)`）。
"""

from contextlib import contextmanager
from dataclasses import dataclass

from engine.actions import Guard, SkillAction, WaitUntil, When
from engine.battle.activity import ActivityKind
from engine.rotation.rotation import CYCLE_REPEATS, Rotation
from game_data.battle_helpers import count_active, counter
from scenarios.rotation_conditions import (
    compile_condition, format_condition, resolve_skill, uses_key,
)


# 通常攻撃キャンセルで、通常攻撃を中止できるようになるまで待つ上限（秒）
CANCEL_WAIT_LIMIT = 3.0

# 「条件まで待つ」の上限（秒）。条件が成り立たないまま止まり続けないように（戦闘時間の
# 打ち切りが無いと、待ちの判定がキューに残り続けて戦闘が終わらない）
WAIT_UNTIL_LIMIT = 30.0

# スキルを押す手順。`probe_steps` はこれらの手が実際に出た（使用が受理された）かを集める
PROBED_KINDS = ("press", "use", "basic_cancel")

# `probe_steps` の間だけ、受理された手の番号（`RotationScript.steps` の添字）を集める集合
_probe = None


def is_probed(step):
    """押す/即押しの手か（条件付きなら中の手順で決める）。`probe_steps` が数える手。

    一連の手順をまとめた `if_steps` は数えない（一度も出ない手として最適化が取り除かないように）。
    """
    if step[0] == "if":
        return is_probed(step[2])
    return step[0] in PROBED_KINDS


@contextmanager
def probe_steps():
    """この間に組んだローテーションで、使用が受理された押す/即押しの手の番号を集める。

    使い方: `with probe_steps() as fired: (シミュレーションを回す)` → `fired` は一度でも出た手の
    番号の集合。周回の手は何周目でも同じ番号になる。最適化が「一度も出ない手」——リキャスト中で
    必ず空振りする即押し、霊火が足りず出ないクロスなど——を見つけて取り除くのに使う
    （`Optimizer.prune_rotation`）。組むときに番号を埋め込むので、組むのも回すのもこの中で行うこと。
    """
    global _probe
    previous, _probe = _probe, set()
    try:
        yield _probe
    finally:
        _probe = previous


def remaining(name):
    """そのスキルの**ゲームに表示される**残りリキャスト秒を返す関数（条件に渡す用）。

    プレイヤーが見て判断するのは表示の方で、表示は本来のリキャスト時間に対する割合
    （＝基準時間で数えた残り）なので、リキャスト速度が上がっていると実時間より速く減る
    （`RecastManager.displayed_remaining`）。
    """
    def read(simulator):
        skill = simulator.character.skill(name)
        return simulator.state.recasts.displayed_remaining(skill, simulator.state.time)
    return read


def imagine_expired(name):
    """そのイマジンが使えて、かつ効果が切れているか。"""
    def check(simulator):
        skill = simulator.character.skill(name)
        state = simulator.state
        # 効果が切れているか（イマジンごとに Imagine.effect_active。バフを持たないイマジンは
        # 常に切れている＝使えるようになったら使う）
        active = getattr(skill, "effect_active", None)
        if active is not None:
            expired = not active(state)
        else:
            expired = count_active(state, type(skill).Buff) == 0
        return state.recasts.ready(skill, state.time) and expired
    return check


def usable(name):
    """リキャストが明けていて、スキル固有の使用条件も満たしているか（コストは見ない）。

    ボタンが派生スキルに変わっていれば（`Skill.derived_ready`）押せるとみなす。
    """
    def check(simulator):
        skill = simulator.character.skill(name)
        state = simulator.state
        if skill.derived_ready(simulator):
            return True
        return state.recasts.ready(skill, state.time) and skill.can_use(simulator)
    return check


def affordable(name):
    """そのスキルのコストを今払えるか（`basic_cancel` が通常攻撃を押す前に見る）。"""
    def check(simulator):
        skill = simulator.character.skill(name)
        return simulator.state.resources.can_pay(skill.costs_for(simulator))
    return check


class CountedSkillAction(SkillAction):
    """押して出た回数を `BattleState` に数える `SkillAction`（条件 `("uses", ...)` が読む）。"""

    def schedule(self, simulator, now):
        callback = self.on_accepted
        uses = counter(simulator.state, uses_key(self.skill))

        def accepted():
            uses.value += 1
            if callback is not None:
                callback()

        self.on_accepted = accepted
        try:
            return super().schedule(simulator, now)
        finally:
            self.on_accepted = callback


# 「押す」を待たずに飛ばす理由（タイムラインに出す）
SKIP_COST = "cost"            # コスト不足（待っても増えない）
SKIP_CONDITION = "condition"  # 待っても解けない使用条件（HP不足・派生中など）
SKIP_RECAST = "recast"        # リキャスト・チャージが戻らない


def skip_reason(simulator, skill):
    """「押す」がそのスキルを待っても出ない理由（待てば出るなら None）。状態を変えない。

    待てば解けるのは時間で進むもの——リキャスト・チャージ・`Skill.usable_by_waiting` が真の使用条件
    （ラッシュのロック・スタミナ）だけ。コスト（霊火など）は待っても増えないので待たない。
    前の手の発動中（`busy_until` の前）は判定しない（None）: 発動中のヒットで霊火などが入りうるので
    （ブレイズアクスの霊火+25 はヒットの時点）、操作できるようになってから決める。
    """
    state = simulator.state
    if state.busy_until > state.time + 1e-9:
        return None
    if skill.derived_ready(simulator):
        return None   # ボタンが派生スキルに変わっている（押せば派生スキルが出る）
    if not state.resources.can_pay(skill.costs_for(simulator)):
        return SKIP_COST
    if not skill.usable_by_waiting(simulator):
        return SKIP_CONDITION
    if state.recasts.displayed_remaining(skill, state.time) == float("inf"):
        return SKIP_RECAST
    return None


def waitable(name, waited=False):
    """待てば `name` が出るか（偽なら記録係に飛ばした理由を書く。`waited` は待っている間に諦めたとき）。"""
    def check(simulator):
        skill = simulator.character.skill(name)
        reason = skip_reason(simulator, skill)
        if reason is None:
            return True
        log = simulator.debug_log
        if log is not None:
            log.log_step_skipped(simulator.state.time, skill, reason, waited)
        return False
    return check


def ready_or_hopeless(name):
    """`name` が使えるか、待っても出ないと分かったか（「押す」の待ちを終える）。"""
    def check(simulator):
        skill = simulator.character.skill(name)
        state = simulator.state
        if skill.derived_ready(simulator):
            return True
        if state.recasts.ready(skill, state.time) and skill.can_use(simulator):
            return True
        return skip_reason(simulator, skill) is not None
    return check


def press(name):
    """実際のプレイヤーのように、出るまで待ってから押す（上限なし）。

    この手に来た時点で待っても出ない（コスト不足・待っても解けない使用条件）なら待たずに飛ばし、
    待っている間にそうなったらその時点で諦める（`skip_reason`）。出ない手を待ちの代わりに使えないように。
    """
    return [
        Guard(waitable(name), 3),
        WaitUntil(ready_or_hopeless(name)),
        Guard(waitable(name, waited=True), 1),
        CountedSkillAction(name),
    ]


def basic_skill(character):
    """装備している通常攻撃（`skill_type == "basic"`）。"""
    for skill in character.skills:
        if skill.skill_type == "basic":
            return skill
    raise ValueError("通常攻撃を装備していないので通常攻撃キャンセルは使えません")


class BasicSkillAction(CountedSkillAction):
    """装備している通常攻撃を押す（名前は回すときにキャラクターから引く）。"""

    def __init__(self, **kwargs):
        super().__init__(None, **kwargs)

    def schedule(self, simulator, now):
        self.skill = basic_skill(simulator.character).name
        return super().schedule(simulator, now)

    def blocked_by_channel(self, simulator):
        self.skill = basic_skill(simulator.character).name
        return super().blocked_by_channel(simulator)


def cancel_ready(name, gap=0.0):
    """通常攻撃キャンセルで `name` を押してよいか（`basic_cancel` の手順）。

    発動中の通常攻撃を `name` で中止できる（`cancelable_by`。押してからの最短の秒はスキルが決める）か、
    通常攻撃から `gap` 秒たっていないなら待つ。段のヒットの後に中止したときは、出たヒットはそのままで残りが出ない。
    """
    def check(simulator):
        state = simulator.state
        activity = state.activity
        if activity is None or activity.kind is not ActivityKind.CAST:
            return state.busy_until <= state.time + 1e-9 or activity is not None
        if activity.skill.skill_type != "basic":
            return False
        if state.time - activity.start_time < gap - 1e-9:
            return False
        return activity.skill.cancelable_by(simulator, activity, simulator.character.skill(name))
    return check


def basic_cancel(name, gap=0.0):
    """通常攻撃を押してすぐ `name` を押す（通常攻撃キャンセル）。`name` が使えるようになるまで待ってから始める。

    `name` のコストを払えなければ通常攻撃も押さない（押すと `name` が出ずに中止できないので、通常攻撃が
    最後まで出てしまう。「押す」の手で払えないスキルを押したときと同じく、時間を使わずに次の手へ進む）。
    """
    return [
        Guard(waitable(name), 5),
        WaitUntil(ready_or_hopeless(name)),
        Guard(waitable(name, waited=True), 3, waits_for_idle=True),
        BasicSkillAction(),
        WaitUntil(cancel_ready(name, gap), poll=0.01, timeout=CANCEL_WAIT_LIMIT),
        CountedSkillAction(name, interrupt=True),
    ]


def wait_for(name, seconds):
    """そのスキルが使えるまでの残りが `seconds` 以下になるまで待つ。"""
    left = remaining(name)
    return [WaitUntil(lambda s: left(s) <= seconds)]


# 「秒数待つ」の判定の許容（同じ秒数を足して引いた差が丸めで少し足りなくても、もう1周待たないように）
WAIT_SECONDS_EPSILON = 1e-9


def wait_seconds(seconds):
    """何も押さずに `seconds` 秒だけ次の手を待つ（1回のイベントで待つ。Rust の版と同じ形）。"""
    seconds = float(seconds)
    return [WaitUntil(lambda s: False, poll=seconds, timeout=seconds - WAIT_SECONDS_EPSILON)]


def refresh_imagines(imagines):
    """効果が切れていて使えるイマジンを入れ直す（2つとも、または使える方だけ）。"""
    return [When(imagine_expired(name), CountedSkillAction(name)) for name in imagines]


@dataclass(frozen=True)
class RotationScript:
    """ハッシュできるローテーション（`steps[:loop_from]` が開幕、残りが周回）。"""

    steps: tuple
    loop_from: int = 0

    @property
    def opening(self):
        return self.steps[:self.loop_from]

    @property
    def cycle(self):
        return self.steps[self.loop_from:]

    def replace_steps(self, steps, loop_from=None):
        return RotationScript(tuple(steps), self.loop_from if loop_from is None else loop_from)


def compile_step(step, imagines, extra=None, conditions=None):
    """手順1つを `Action` の列にする（`conditions` はジョブ固有の条件）。"""
    kind, *args = step
    # ジョブ（ビルド）固有の手順は、標準の手順と同じ名前なら**そちらを優先**する
    # （「待つ」「イマジン」の中身をビルドごとに差し替えても、手順の列の形——最適化が
    # 秒数を動かす ("wait", スキル, 秒) など——はそのまま使えるように）
    if extra and kind in extra:
        return extra[kind](*args)
    if kind == "press":
        return press(*args)
    if kind == "use":
        return [CountedSkillAction(*args)]
    if kind == "wait":
        return wait_for(*args)
    if kind == "wait_seconds":
        return wait_seconds(*args)
    if kind == "basic_cancel":
        return basic_cancel(*args)
    if kind == "imagines":
        return refresh_imagines(imagines)
    if kind == "imagine":
        return refresh_imagines((resolve_skill(args[0], imagines),))
    if kind == "if":
        condition, inner = args
        actions = compile_step(inner, imagines, extra, conditions)
        if not actions:
            return []
        predicate = compile_condition(condition, imagines, conditions)
        return [Guard(predicate, len(actions), actions[0].waits_for_idle)] + actions
    if kind == "if_steps":
        condition, inners = args
        if any(inner[0] == "if_steps" for inner in inners):
            raise ValueError(f"if_steps の中に if_steps は書けません: {step!r}")
        actions = [a for inner in inners for a in compile_step(inner, imagines, extra, conditions)]
        if not actions:
            return []
        predicate = compile_condition(condition, imagines, conditions)
        return [Guard(predicate, len(actions), actions[0].waits_for_idle)] + actions
    if kind == "wait_until":
        predicate = compile_condition(args[0], imagines, conditions)
        return [WaitUntil(predicate, timeout=WAIT_UNTIL_LIMIT)]
    raise ValueError(f"Unknown rotation step: {step!r}")


def compile_script(script, imagines, extra=None, repeats=CYCLE_REPEATS, conditions=None):
    """`RotationScript` を `Rotation` にする。

    `imagines` は装備しているイマジンの名前、`extra` はジョブ固有の手順
    （種類 → 引数を受けて `Action` の列を返す関数）、`conditions` はジョブ固有の条件
    （種類 → 引数を受けて `predicate(simulator)` を返す関数）。`repeats` は戦闘時間の無い
    実行での周回の上限（あれば、打ち切られるまで繰り返す）。
    """
    def expand(steps, offset):
        actions = []
        for index, step in enumerate(steps, start=offset):
            compiled = compile_step(step, imagines, extra, conditions)
            if _probe is not None and is_probed(step):
                fired = _probe
                for action in compiled:
                    if isinstance(action, SkillAction):
                        action.on_accepted = lambda index=index: fired.add(index)
            actions.extend(compiled)
        return actions

    return Rotation(expand(script.opening, 0), expand(script.cycle, script.loop_from), repeats)


# ----------------------------------------------------------------
# 表示
# ----------------------------------------------------------------
def format_step(step, names=None):
    """手順1つを人が読める形にする（`names` はスキル名 → 表示名）。"""
    names = names or {}
    kind, *args = step
    if kind == "press":
        return f"押す {names.get(args[0], args[0])}"
    if kind == "use":
        return f"即押し {names.get(args[0], args[0])}"
    if kind == "wait":
        return f"待つ（{names.get(args[0], args[0])} の残り {args[1]:g}秒まで）"
    if kind == "wait_seconds":
        return f"待つ（{args[0]:g}秒）"
    if kind == "basic_cancel":
        when = f"から{args[1]:g}秒以上あけて" if len(args) > 1 and args[1] else "してすぐ"
        return f"通常攻撃キャンセル（通常攻撃を押{when} {names.get(args[0], args[0])}）"
    if kind == "imagines":
        return "切れたイマジンを入れ直す"
    if kind == "imagine":
        name = names.get(args[0], args[0])
        if name in ("@imagine1", "@imagine2"):
            name = f"{name[-1]}つめのイマジン"
        return f"{name} が切れていれば入れ直す"
    if kind == "if":
        return f"もし {format_condition(args[0], names)} なら: {format_step(args[1], names)}"
    if kind == "if_steps":
        inner = " → ".join(format_step(s, names) for s in args[1])
        return f"もし {format_condition(args[0], names)} なら: {inner}"
    if kind == "wait_until":
        return f"待つ（{format_condition(args[0], names)} まで）"
    if kind == "auto_assist":
        from scenarios.formless_auto_assist import format_auto_assist   # 双炎型の手順（循環 import を避ける）
        return format_auto_assist(args[0] if args else ())
    if (kind,) == step and kind in names:
        return names[kind]
    return " ".join(str(part) for part in step)

