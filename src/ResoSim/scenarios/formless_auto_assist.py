"""双炎型のオートアシスト（ゲーム内の機能）をローテーションの手順で入れたり切ったりする。

ゲームのオートアシストは、スキルごとに有効かどうかを先に設定しておき、戦闘中にオンにすると、設定したスキルを
優先順位に従って自動で使う。ローテーションでは `("auto_assist", (有効にするスキル, ...))` でオン、
`("auto_assist", ())` でオフにする（`twin_striker_formless._extra`）。有効にするスキルはオンの手順に書く
（ゲームの事前設定に当たる）。書けるのは `AUTO_SKILLS` で、装備していないものは無視する。

優先順位（ゲーム内で確認）:

- 双炎ランクがS未満: クリムゾンブロウ → ツインラッシュ → 特殊攻撃 → イマジン左 → 右 → アクススパイラル → バーニングギア → 通常攻撃。
  究極スキルとラースアクスは出さない
- 双炎ランクがS: バーニングギア → ラースアクス → イマジン左 → 右 → 究極スキル → クリムゾンブロウ → ツインラッシュ → 特殊攻撃 →
  アクススパイラル → 通常攻撃

振る舞い:

- 操作できる（前の手の発動が終わった）たびに、順位の一番高い使えるスキルを押す（使えるか＝リキャスト・使用条件・コスト）
- **アクススパイラルは途中で止める**: 発動した直後から、止められるスキル（ほかのマスタースキル・特殊攻撃・究極スキル。
  `AxeSpiral.CANCELED_BY`）が使えれば、順位の一番高いものをすぐ押す。順位がアクススパイラルより低いバーニングギア（ランクS未満）でも
  止める。イマジン・通常攻撃では止められないので、使えるものがそれだけなら最後まで回す（ゲーム内で確認）。
  アクススパイラルの1ヒット目より前に止めればスタミナは払わない（`AxeSpiral.cancelable_by`。ギアでも同じ）。
- **通常攻撃は途中で止める**: 実行中に、より順位の高いスキルが使えるようになったらすぐ押す。
  通常攻撃は押してから `BlazingSwing.CANCEL_MIN_GAP` たてば止められる（`BlazingSwing.cancelable_by`）
- **アクススパイラルのリキャストが明けていてスタミナだけが足りない間は、順位の低いスキル（通常攻撃と、ランクS未満のバーニングギア）を
  押さずに待つ**（`_axe_spiral_waits`。ゲーム内で確認）。待っている間にギアが使えるようになっても、アクススパイラルを出してから
  それを止めてギアを出す。順位の高いスキル（ランクSのギアも）は押す——仮。
  スタミナが満タンから回しきった（18ヒット）後は、終わるのとほぼ同時にリキャストが明ける。6分間の実測4つで、
  その後に0.45秒以上何も出ない回が1戦闘あたり4.5回あり、短く終わった回（明けるまで間がある）の後には1回も無い。
- クリムゾンブロウはスパイラルブロウの派生で同じボタンなので、特殊攻撃を有効にすると一緒に有効になる（別には選べない）。
  順位は上のクリムゾンブロウの位置。クリムゾンブロウの2段目もクリムゾンブロウの順位で押す。スパイラルブロウがクリムゾンブロウへ派生している間は、
  特殊攻撃のボタンはクリムゾンブロウなので特殊攻撃としては押さない
- ラースアクスの2〜4段目は、ラースアクスと同じ順位で押す（ランクがS未満なら押さない）。**仮**（確かめられていない）
- イマジンは効果が切れているかに関係なく、使えるようになったら押す。**仮**（確かめられていない）
- エネルギー回流は対象外
- 手で書いた手順（押す・待つなど）はそのまま動き、オートアシストと同じ時刻に押せるときは手で書いた方が先に押す
  （判定と押すのを同じ時刻の2つのイベントに分け、押す方をキューの後ろに置く——その時刻にすでに積まれているローテーションの手が先に動く）
- 判定は、操作できるようになった時刻と、`POLL` 秒ごと（止められるアクススパイラル・通常攻撃の最中もこの間隔）。
  どの判定も 0〜`JITTER` 秒の一様な乱数だけ遅れる（実測の手の間隔のばらつきから。乱数の用途は `auto_assist`）。
  遅れが無いと押し方が1通りになり、合計がその1通りに左右される

オートアシストのイベント（`AutoAssistEvent`）はオフにするまで止まらない（戦闘時間の打ち切りで終わる）。
Rust の版は `native/src/content/formless.rs` の `auto_assist_*`（同じ順で判定し、ビット単位で同じ結果になる）。
"""

from dataclasses import dataclass, field

from engine.actions import Action, SkillAction
from engine.battle.activity import ActivityKind
from engine.events.event import Event
from game_data.battle_helpers import state_of
from game_data.job_passives.twin_striker_formless import FormlessRank, formless_rank
from game_data.skills.twin_striker_common import _stamina_state, regenerate_stamina, wrath_axe_follow_up
from game_data.skills.twin_striker_formless import (
    crimson_blow_follow_up_ready, crimson_blow_ready, use_crimson_blow,
)
from scenarios.rotation_conditions import resolve_skill


EPSILON = 1e-9

# 判定の間隔（秒）
POLL = 0.05

# 判定が遅れる時間の上限（秒）。判定ごとに 0〜この値の一様な乱数だけ遅れる
JITTER = 0.05

CRIMSON_BLOW = "crimson_blow"
WRATH_AXE = "wrath_axe"
AXE_SPIRAL = "axe_spiral"
BASIC = "blazing_swing"
SPECIAL = "spiral_blow"

# 有効にできるスキル（GUI の並び。ゲームの設定の画面の左から）。クリムゾンブロウはスパイラルブロウの派生で同じボタンなので、
# 特殊攻撃を有効にすれば一緒に有効になり、別には選べない
AUTO_SKILLS = (
    BASIC, SPECIAL, "vortex_impact", "twin_rush", WRATH_AXE, AXE_SPIRAL, "burning_gear", "@imagine1", "@imagine2",
)

# 表示名（`format_step`）
AUTO_SKILL_NAMES = {
    BASIC: "通常攻撃", SPECIAL: "特殊攻撃", "vortex_impact": "究極スキル", "twin_rush": "ツインラッシュ",
    WRATH_AXE: "ラースアクス", AXE_SPIRAL: "アクススパイラル", "burning_gear": "バーニングギア",
    "@imagine1": "イマジン左", "@imagine2": "イマジン右",
}

PRIORITY_BELOW_S = (
    CRIMSON_BLOW, "twin_rush", SPECIAL, "@imagine1", "@imagine2", AXE_SPIRAL, "burning_gear", BASIC,
)
PRIORITY_S = (
    "burning_gear", WRATH_AXE, "@imagine1", "@imagine2", "vortex_impact", CRIMSON_BLOW, "twin_rush", SPECIAL,
    AXE_SPIRAL, BASIC,
)


def normalize(skills):
    """オンの手順に書いたスキルを `AUTO_SKILLS` の並びに揃える（知らない名前はエラー）。

    以前はクリムゾンブロウを別に選べたので、書いてあれば読み飛ばす（特殊攻撃を有効にしていれば一緒に有効）。
    """
    unknown = [name for name in skills if name not in AUTO_SKILLS and name != CRIMSON_BLOW]
    if unknown:
        raise ValueError(f"オートアシストで有効にできないスキル: {unknown}（書けるのは {AUTO_SKILLS}）")
    return tuple(name for name in AUTO_SKILLS if name in skills)


def format_auto_assist(skills):
    if not skills:
        return "オートアシストをオフ"
    return "オートアシストをオン（" + "・".join(AUTO_SKILL_NAMES[name] for name in normalize(skills)) + "）"


class _AutoState:
    def __init__(self):
        self.enabled = None    # 有効なスキル（`AUTO_SKILLS` の名前）の集合。None ならオフ
        self.names = {}        # "@imagine1" などを装備しているイマジンの名前に直したもの
        self.running = False   # `AutoAssistEvent` が積まれているか


def auto_state(battle_state):
    return state_of(battle_state, "_formless_auto_assist", _AutoState)


class AutoAssistToggle(Action):
    """オートアシストを入れる/切る手順。押す操作ではないので発動の終わりを待たない。"""

    waits_for_idle = False

    def __init__(self, skills, imagines):
        self.skills = normalize(skills)
        self.imagines = tuple(imagines)

    def schedule(self, simulator, now):
        auto = auto_state(simulator.state)
        if not self.skills:
            auto.enabled = None
            return now
        auto.enabled = frozenset(self.skills)
        auto.names = {
            name: resolve_skill(name, self.imagines) for name in self.skills
            if not name.startswith("@") or int(name[-1]) <= len(self.imagines)
        }
        if not auto.running:
            auto.running = True
            simulator.schedule(AutoAssistEvent(time=now))
        return now


def _equipped(character, name):
    try:
        return character.skill(name)
    except (KeyError, ValueError):
        return None


def _usable(simulator, skill):
    state = simulator.state
    return (
        state.recasts.ready(skill, state.time)
        and skill.can_use(simulator)
        and state.resources.can_pay(skill.costs_for(simulator))
    )


# 選んだ手: (押すもの, 中止できるかを確かめるスキル)。押すものは CRIMSON（`use_crimson_blow`）かスキル
CRIMSON = object()


def _choice(simulator, auto, key):
    """有効なスキル `key` を今押せるなら (押すもの, 確かめるスキル)、押せなければ None。"""
    state = simulator.state
    character = simulator.character
    if key == CRIMSON_BLOW:
        if crimson_blow_follow_up_ready(state) or crimson_blow_ready(state):
            return CRIMSON, character.skill(SPECIAL)
        return None
    if key == WRATH_AXE:
        stage = wrath_axe_follow_up(state)
        skill = _equipped(character, WRATH_AXE)
        if stage is not None and skill is not None:
            return stage, skill
    if key == SPECIAL and crimson_blow_ready(state):
        return None   # ボタンはクリムゾンブロウ
    name = auto.names.get(key)
    if name is None:
        return None
    skill = _equipped(character, name)
    if skill is None or not _usable(simulator, skill):
        return None
    return skill, skill


def _axe_spiral_waits(simulator, auto):
    """アクススパイラルが有効で、リキャストは明けているのにスタミナが足りないか（この間は順位の低いスキルを押さない）。"""
    name = auto.names.get(AXE_SPIRAL)
    skill = None if name is None else _equipped(simulator.character, name)
    if skill is None:
        return False
    state = simulator.state
    return state.recasts.ready(skill, state.time) and not skill.can_use(simulator)


def _candidate(simulator, auto, stopping=None):
    """順位の一番高い押せる手（`stopping` は実行中で止めるもの。アクススパイラルなら止められるものだけ、通常攻撃なら順位の高いものだけ）。"""
    rank_s = formless_rank(simulator.state) >= FormlessRank.MAX_RANK
    order = PRIORITY_S if rank_s else PRIORITY_BELOW_S
    if stopping == BASIC:
        order = order[:order.index(BASIC)]
    activity = simulator.state.activity
    for key in order:
        if (SPECIAL if key == CRIMSON_BLOW else key) not in auto.enabled:
            continue
        if key == AXE_SPIRAL and stopping != AXE_SPIRAL and _axe_spiral_waits(simulator, auto):
            return None
        choice = _choice(simulator, auto, key)
        if choice is None:
            continue
        if stopping == AXE_SPIRAL and not activity.skill.cancelable_by(simulator, activity, choice[1]):
            continue
        return choice
    return None


def _interruptible(state):
    """実行中のものが、順位の高いスキルで止めるもの（アクススパイラル・発動中の通常攻撃）なら、その名前。"""
    activity = state.activity
    if activity is None:
        return None
    if activity.skill.name == AXE_SPIRAL:
        return AXE_SPIRAL
    if activity.kind is ActivityKind.CAST and activity.skill.skill_type == "basic":
        return BASIC
    return None


def _decide(simulator, auto):
    """今押す手（無ければ None）。状態はスタミナの回復を確定させる以外は変えない。"""
    regenerate_stamina(simulator)
    state = simulator.state
    activity = state.activity
    stopping = _interruptible(state)
    if stopping is not None:
        choice = _candidate(simulator, auto, stopping)
        if choice is None:
            return None
        if activity.kind is ActivityKind.CAST and not activity.skill.cancelable_by(simulator, activity, choice[1]):
            return None
        return choice
    if state.busy_until > state.time + EPSILON or activity is not None:
        return None
    return _candidate(simulator, auto)


def _jitter(simulator):
    """判定の遅れ（秒）。期待値の1本道では抽選せず平均だけ遅らせる。"""
    if simulator.accumulate_events:
        return JITTER / 2
    return simulator.random("auto_assist").random() * JITTER


def _next_check(simulator):
    return _next_opportunity(simulator) + _jitter(simulator)


def _next_opportunity(simulator):
    """次に判定できる時刻（遅れを含まない）。"""
    state = simulator.state
    now = state.time
    if state.busy_until > now + EPSILON:
        if _interruptible(state) is not None:
            return min(now + POLL, state.busy_until)
        return state.busy_until
    recovery = _stamina_state(state).recovery_until
    if recovery > now + EPSILON:
        return min(now + POLL, recovery)
    return now + POLL


def _press(simulator, choice):
    target = choice[0]
    if target is CRIMSON:
        use_crimson_blow(simulator)
    else:
        SkillAction(target).schedule(simulator, simulator.state.time)


@dataclass(order=True)
class AutoAssistEvent(Event):
    """オートアシストの判定（"check"）・押す（"press"）・押した後の次の判定の予約（"settle"）。"""

    stage: str = field(default="check", compare=False)

    def execute(self, simulator):
        auto = auto_state(simulator.state)
        if auto.enabled is None:
            auto.running = False
            return
        now = simulator.state.time
        if self.stage == "settle":
            simulator.schedule(AutoAssistEvent(time=_next_check(simulator)))
            return
        choice = _decide(simulator, auto)
        if choice is None:
            simulator.schedule(AutoAssistEvent(time=_next_check(simulator)))
        elif self.stage == "check":
            # 押すのは同じ時刻のイベントの後ろで（その時刻にすでに積まれている手で書いた手を先に）
            simulator.schedule(AutoAssistEvent(time=now, stage="press"))
        else:
            _press(simulator, choice)
            simulator.schedule(AutoAssistEvent(time=now, stage="settle"))


def auto_assist_step(imagines):
    """`("auto_assist", (スキル, ...))` の手順を組む関数（`compile_script` の `extra`）。"""
    def build(skills=()):
        return [AutoAssistToggle(skills, imagines)]
    return build
