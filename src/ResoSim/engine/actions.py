from abc import ABC, abstractmethod
from engine.events.event import SkillUseEvent, channel_blocks


class Action(ABC):

    # 実行中の発動/詠唱が終わる（＝操作可能になる）のを待ってから実行するか。
    # Rotation がこのフラグを見る。
    waits_for_idle = True

    def blocked_by_channel(self, simulator):
        """実行中の発動の継続を中止できない手か（`Rotation` は継続が終わるまで待つ）。"""
        return False

    @abstractmethod
    def schedule(self, simulator, now):
        """Schedule the action at the specified time and return the resulting time."""
        pass


class SkillAction(Action):
    """スキルを1回使用する。

    「発動/詠唱が終わるまで次の操作ができない」ブロックは、この戻り値ではなく
    SkillUseEvent が設定する BattleState.busy_until が担う（Rotation がそれを見て待つ）。
    使用がリキャスト等でブロックされた場合は busy_until が動かないので、ローテーションは
    そのまま次のアクションへ進む。

    interrupt=True にすると操作可能になるのを待たずに使用する。詠唱中に別のスキルを
    押して詠唱を中止する、といった操作を表現するためのもので、delay は「前のアクションの
    時点から何秒後に押すか」になる。

    skill は名前（str）でもインスタンスでも指定できる。名前の場合は実行時に
    Character.skill() で装備済みインスタンスへ解決されるので、装備リストと
    ローテーションが必ず一致する（未装備のスキル名は ValueError になる）。
    インスタンス指定は、どのジョブの候補一覧にも載らないアドホックなスキル
    （テストでその場で作るスキルなど）のために残してある。

    `on_accepted` は使用が受理されたときに引数なしで呼ばれる（出なかったときは呼ばれない）。
    """

    def __init__(self, skill, delay: float = 0, interrupt: bool = False, on_accepted=None):
        self.skill = skill
        self.delay = delay
        self.waits_for_idle = not interrupt
        self.on_accepted = on_accepted

    def blocked_by_channel(self, simulator):
        skill = self.skill
        if isinstance(skill, str):
            skill = simulator.character.skill(skill)
        return self.waits_for_idle and channel_blocks(simulator, skill)

    def schedule(self, simulator, now):
        skill = self.skill
        if isinstance(skill, str):
            skill = simulator.character.skill(skill)

        start_time = now + self.delay
        simulator.schedule(
            SkillUseEvent(
                time=start_time,
                skill=skill,
                on_accepted=self.on_accepted,
            )
        )
        return start_time


class WaitAction(Action):

    def __init__(self, seconds):
        self.seconds = seconds

    def schedule(self, simulator, now):
        return now + self.seconds


class WaitUntil(Action):
    """条件が満たされるまでローテーションの次の手を待たせる（何も押さない）。

    `predicate(simulator)` を `poll` 秒ごとに判定し、真になった時点で次の手へ進む。
    発動の継続（バーニングラッシュなど）は押しっぱなしのまま続くので、
    「ラッシュを○○になるまで続ける」は `SkillAction("burning_rush")` の直後にこれを置く。
    `timeout` 秒たっても真にならなければ諦めて進む。
    """

    waits_for_idle = False

    def __init__(self, predicate, poll=0.05, timeout=None):
        self.predicate = predicate
        self.poll = poll
        self.timeout = timeout

    def ready(self, simulator, waited):
        if self.timeout is not None and waited >= self.timeout:
            return True
        return bool(self.predicate(simulator))

    def schedule(self, simulator, now):
        return now


class When(Action):
    """条件が真のときだけ中の行動を実行する（偽なら何もせず次の手へ進む）。"""

    def __init__(self, predicate, action):
        self.predicate = predicate
        self.action = action
        self.waits_for_idle = action.waits_for_idle

    def blocked_by_channel(self, simulator):
        return self.action.blocked_by_channel(simulator) and self.predicate(simulator)

    def schedule(self, simulator, now):
        if not self.predicate(simulator):
            return now
        return self.action.schedule(simulator, now)


class Call(Action):
    """任意の処理 `fn(simulator)` をその時点で呼ぶ（派生スキルの使用など、スキルの
    「使用」では表せない操作用）。操作可能になるのを待ってから呼ぶ。"""

    def __init__(self, fn):
        self.fn = fn

    def schedule(self, simulator, now):
        self.fn(simulator)
        return now



class Guard(Action):
    """条件が偽なら、続く `count` 個の行動を飛ばす（ローテーションの手順1つを条件付きにする）。

    `When` は行動1つしか包めないが、手順1つは「待ってから押す」のように複数の行動になるので、
    まとめて飛ばすのはこちらで表す。`Rotation` が判定し、真なら**同じイベントの中で**包んだ最初の
    行動へ進む（包まない場合とイベントの数も順番も変わらない）。偽なら偽の `When` と同じく、
    同時刻の次のイベントで包んだ行動の後へ進む。判定する時刻は包んだ最初の行動と
    同じにする（`waits_for_idle` を揃える——押す手順なら発動が終わる前に、即押しなら終わってから）。
    """

    def __init__(self, predicate, count, waits_for_idle=False):
        self.predicate = predicate
        self.count = count
        self.waits_for_idle = waits_for_idle

    def schedule(self, simulator, now):
        return now
