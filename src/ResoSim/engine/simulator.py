from engine.damage_calculator import DamageCalculator
from engine.events.event import BuffExpireEvent, PeriodicEvent, SkillUseEvent
from engine.events.event_queue import EventQueue
from engine.battle.battle_state import BattleState
from engine.results.simulation_result import SimulationResult
from engine.stat_calculator import StatCalculator
from engine.attack_resolver import AttackResolver
from engine.battle.buff_manager import BuffManager
from engine.battle.target import TargetState
from engine.battle.activity import ActivityManager
from engine.timing import TimingCalculator
from engine.debug_log import DebugLog
from engine.random_streams import RandomStreams
from engine.modifier_sources import gather_hook_modifiers, gather_modifiers
from model.damage_context import NO_SKILL


class Simulator:

    def __init__(self, character, debug_log=None, seed=None, expected_damage=False,
                 target=None, sample_events=False):
        self.character = character
        self.state = BattleState.from_character(character)
        # 攻撃する対象（engine/battle/target.py の Target）。省略すると対象のモデル無しで、
        # 対象のHPを見る効果は条件が常に最大で成立しているものとして振る舞う。
        if target is not None:
            self.state.target = TargetState(target)
        self.result = SimulationResult()
        self.events = EventQueue()
        # 戦闘を打ち切る時刻の指定（`run` が書く。`deadline` で読む）
        self.run_until = None
        self.run_from_first_hit = False
        # このシミュレーション専用の乱数源。会心/幸運の判定と、発動効果（proc）などの
        # 乱数を使う Modifier は必ずこれを使う（modifier からは simulator.random(用途) で辿れる）。
        # seed を渡せば実行が完全に再現するので、テストやビルド比較に使える。
        # 乱数は用途ごとの流れに分かれている（engine/random_streams.py。ビルドが少し違っても
        # 同じ出来事に同じ乱数が当たり、seed を揃えた比較がよく揃う）。
        self.random_streams = RandomStreams(seed)
        # 用途を分けていない乱数（旧来の入口。新しく使うときは random(用途) にすること）
        self.rng = self.random_streams.stream("default")
        # ダメージだけを期待値に差し替えるモード。乱数で発動する追加効果を確率で
        # 重み付けした確定発動へ切り替えるために、Modifier からも読めるようにしてある
        # （game_data/procs.py の ProcOnHit 参照）。
        self.expected_damage = expected_damage
        # 出来事（会心で数える効果・確率の抽選・確率で発動する追加攻撃）を期待値モードでも
        # 乱数で決めるか。False（既定）なら期待値モードは確率を積む決定論の1本道になる。
        # True は「ダメージだけ期待値・出来事は乱択」で、Scenario.mean() が固定 seed の
        # 平均を取るのに使う（1本道は閾値つきの出来事の連鎖で平均からずれるため）。
        # Modifier は出来事の判定でこちら（accumulate_events）を見ること。
        self.accumulate_events = expected_damage and not sample_events
        # debug_log parameter:
        #  - True -> create and enable a DebugLog
        #  - DebugLog instance -> use it
        #  - None or False -> disable logging
        if debug_log is True:
            self.debug_log = DebugLog()
        elif isinstance(debug_log, DebugLog):
            self.debug_log = debug_log
        else:
            self.debug_log = None

        stat_calculator = StatCalculator()
        self.attack_resolver = AttackResolver(
            stat_calculator,
            DamageCalculator(
                streams=self.random_streams, expected=expected_damage,
                stat_calculator=stat_calculator,
            ),
            self.debug_log,
        )
        self.buff_manager = BuffManager(
            self.state,
            self.events,
            self.debug_log,
        )
        self.activity_manager = ActivityManager(
            self.state,
            self.debug_log,
        )
        self.timing = TimingCalculator(stat_calculator)
        # リキャスト/チャージの進行速度は FinalStat.recast_speed から引く。RecastManager が
        # 時間を進めるたびにこれを呼ぶので、バフによる短縮は進行中のリキャストにも遡って効く。
        self.state.recasts.rate_provider = lambda skill: self.timing.recast_speed(self, skill)
        # recast_speed は modifier_version ごとに同じ値を返すので、版が同じ間は呼ばずに済ませる
        self.state.recasts.rate_version_source = self.state

        # 戦闘開始時に1度だけ反映すればよい効果（例: アビリティ「クロスラッシュ」の
        # 「バーニングクロスのチャージ+1」）。ここまでで state / manager 類が
        # 全て揃っているので、Modifier からは simulator 経由で何でも触れる。
        for modifier in gather_modifiers(self.character, NO_SKILL, self.state):
            modifier.on_battle_start(self)


    def schedule(self, event):
        self.events.schedule(event)
        if self.debug_log is not None:
            self.debug_log.log_event(event, "schedule")

    def run(self, until=None, from_first_hit=False):
        """イベントを尽きるまで処理する。`until` を渡すとその時刻より後のイベントは処理しない
        （「1分間の総ダメージ」のように戦闘時間で打ち切るため）。

        `from_first_hit=True` なら `until` を**最初のヒットから**数える（ゲームのダメージの
        計測は最初のヒットで始まる。3分間の実測がそう）。ヒットが出るまでは打ち切らない。
        """
        self.run_until = until
        self.run_from_first_hit = from_first_hit
        while not self.events.empty():
            deadline = self.deadline()
            if deadline is not None and self.events.peek_time() > deadline:
                break
            event = self.events.pop()
            if self.debug_log is not None:
                self.debug_log.log_event(event, "execute")
            dt = event.time - self.state.time
            self.advance(dt)
            event.execute(self)
    
    def deadline(self):
        """戦闘を打ち切る時刻。決まっていなければ None（戦闘時間が無い・最初のヒットから数えるのにまだヒットが無い）。"""
        if self.run_until is None or not self.run_from_first_hit:
            return self.run_until
        first = self.result.first_hit_time
        return None if first is None else first + self.run_until

    def battle_continues(self):
        """ローテーションの周回を続けてよいか（戦闘が必ずどこかで打ち切られるか）。

        戦闘時間が無ければ偽。最初のヒットから数えるのにまだヒットが無ければ、戦闘時間が過ぎるまで
        （一度もヒットしないローテーションでも終わるように）。
        """
        if self.run_until is None:
            return False
        return self.deadline() is not None or self.state.time <= self.run_until

    def advance(self, dt):
        self.state.advance(dt)
        # HPが時間で減る対象は、時刻が進むたびに最初のヒットからの経過でHPを決め直す
        target, first = self.state.target, self.state.first_hit_time
        if target is not None and first is not None and target.target.decline_seconds is not None:
            target.decline(self.state.time - first)

    def execute_action(self, action):
        self.state.time = action.schedule(self, self.state.time)

    def gain_resource(self, name, amount, source=None):
        """リソースを増やす（上限で頭打ち）。デバッグログと集計はここに一本化する。

        戻り値は上限で切られた後に実際に入った量。frame_soul/frame_energy など
        今後のリソース獲得も ResourceManager.gain を直接叩かずこの入口を通すこと。
        """
        resource = self.state.resources.get(name)
        before = resource.current
        self.state.resources.gain(name, amount)
        gained = resource.current - before

        self.result.record_resource_gain(name, amount, gained)
        if self.debug_log is not None:
            self.debug_log.log_resource_gain(
                self.state.time, name, amount, gained, resource, source
            )

        # 「リソースAをN獲得するたびにリソースBを得る」ような連鎖のためのディスパッチ。
        # DamageContext がまだ無い（＝どの攻撃の話でもない）ので、on_cast と同じく
        # 素の引数を直接渡す。ハンドラが gain_resource を呼び返すことがあるが、
        # 自分の見ているリソース以外を名前で弾く規約なので1段で止まる。
        for modifier in gather_hook_modifiers(self.character, NO_SKILL, self.state, "on_resource_gain"):
            modifier.on_resource_gain(name, gained, self)

        return gained

    def spend_resource(self, name, amount, source=None):
        """リソースを減らす（0で頭打ち）。gain_resource と対になる消費の入口。

        戻り値は実際に減った量。デバッグログと集計をここに一本化するので、
        ResourceManager.consume を直接叩かないこと。
        """
        resource = self.state.resources.get(name)
        before = resource.current
        resource.current = max(0.0, resource.current - amount)
        spent = before - resource.current

        self.result.record_resource_spend(name, spent)
        if self.debug_log is not None:
            self.debug_log.log_resource_spend(
                self.state.time, name, amount, spent, resource, source
            )

        # 消費に反応する効果へのディスパッチ（gain_resource と同じ形）。
        # ハンドラは自分の見ているリソース以外を名前で弾く規約なので1段で止まる。
        for modifier in gather_hook_modifiers(self.character, NO_SKILL, self.state, "on_resource_spend"):
            modifier.on_resource_spend(name, spent, self)

        return spent

    def final_stat(self, skill=None):
        """今のステータスのスナップショット（特定の攻撃に紐づかない）。

        「発動時のステータスを見て量が決まる」効果（霊火の獲得量に
        WorkingStat.frame_energy_up を掛ける、など）から使う。
        """
        return self.timing.final_stat(self, skill if skill is not None else NO_SKILL)

    def schedule_periodic(self, interval, callback, delay=None):
        """一定間隔で `callback(self)` を呼ぶ（`PeriodicEvent`）。

        スキルの実行とは無関係な周期を持つ効果（「N秒ごとに〜」）のための入口。
        `delay` を省略すると最初の呼び出しは `interval` 後。`callback` が False を
        返すか、キューに他のイベントが無くなった時点で止まる。
        """
        self.schedule(
            PeriodicEvent(
                time=self.state.time + (interval if delay is None else delay),
                interval=interval,
                callback=callback,
            )
        )

    def battle_ongoing(self):
        """戦闘がまだ続いているか: バフの失効・周期の効果以外のイベントが残っているか。

        自分の行動と無関係に動き続けるもの（味方の行動。`game_data/allies.py`）は、これが偽なら
        止まること。止まらないと、自分が付けたバフの失効イベントが残る限り戦闘が終わらない。
        """
        return self.events.any(
            lambda event: not isinstance(event, (BuffExpireEvent, PeriodicEvent))
        )

    def random(self, key):
        """用途 `key`（文字列）の乱数源（`RandomStreams.stream`）。

        乱数を使う Modifier は、効果ごとに一意な名前を付けてここから引く（例:
        `simulator.random("crimson_eruption").random()`）。グレード違いの因子のように
        「同じ効果の別の数値」は同じ名前にしておくと、比べるときに同じ乱数が当たる。
        """
        return self.random_streams.stream(key)

    def trigger_skill(self, skill, delay=0):
        """リキャスト/コストを無視してスキルを即時発動させる（発動効果=procなどから呼ぶ）。

        実行中の発動/詠唱/発動の継続を中断しない「追加効果」として扱うため、
        発動時間/詠唱時間の占有機構は通らず、攻撃だけが発生する。
        """
        self.schedule(
            SkillUseEvent(
                time=self.state.time + delay,
                skill=skill,
                free=True,
            )
        )

