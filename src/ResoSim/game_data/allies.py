"""味方（パーティメンバー）から受けるバフ。

自分では選べない「戦闘の条件」なので、最適化は動かさず（`BuildSpec.allies`）、キャラクターに
`CharacterBuilder.ally(...)` で載せる。`Character.allies` から `gather_modifiers` が拾うので、
効果の書き方は他の Modifier と同じ:

- ずっと効く効果は `modify_raw`/`modify_final`（戦闘開始時の最大HPにも入る）
- 味方のスキルの使用で付く時限の効果は、`on_battle_start` で味方の行動の予定を組み、
  その時刻に `BuffManager.refresh` でバフを付ける（`refresh` なので同じ効果は重ならない）

味方の行動は**自分の行動と無関係な決まった周期**で起きるものとする（味方のローテーションは
持たない）。周期や味方のステータスは引数で変えられる: `make_ally("beat_performer_resonance:
intellect=8000:encore_interval=45")`。引数の既定値はどれも**仮**（実測していない）。

味方の行動は `Simulator.schedule_periodic` で回し、**戦闘が続いている間だけ**動く
（`battle_ongoing`。バフの失効と周期の効果しか残っていなければ止まる——そうしないと、
味方が付けたバフの失効イベントが残る限り戦闘が終わらない）。

Modifier のインスタンスは設定（引数）だけを持ち、戦闘中の状態は持たない
（「Modifierの可変状態」）。時限の効果は使うたびに新しいバフのインスタンスを作る。
"""

from game_data.imagines.gold import (
    Basilisk, ClockGazer, ForeignBanditChief, Gatogriff, RagingGold, Tina, VenomineNest,
)
from game_data.imagines.imagine import DEFAULT_REFINE, receive_active, receive_party_share
from game_data.imagines.new_s4 import DreamHost, ValleyVanguard
from game_data.imagines.purple import GoblinGuard
from game_data.modules.power_cores import KiwamiLuckCrit
from model.modifier import Modifier


def battle_ongoing(simulator):
    """自分の戦闘がまだ続いているか（`Simulator.battle_ongoing`）。"""
    return simulator.battle_ongoing()


def every(simulator, interval, action, start=0.0):
    """`start` 秒から `interval` 秒ごとに `action(simulator, 回数)` を呼ぶ（回数は0から）。

    `start` が0なら最初の1回は戦闘開始の時点（`on_battle_start` の中）でその場で呼ぶ。
    """
    count = [0]

    def tick(sim):
        if not battle_ongoing(sim):
            return False
        action(sim, count[0])
        count[0] += 1
        # 戦闘が終わっていれば次を積まない（積むと、何もしない次の回まで時刻が進む）
        return sim.battle_ongoing()

    if start <= 0:
        action(simulator, 0)
        count[0] = 1
        simulator.schedule_periodic(interval, tick)
    else:
        simulator.schedule_periodic(interval, tick, delay=start)


def later(simulator, delay, action):
    """`delay` 秒後に1回だけ `action(simulator)` を呼ぶ。"""
    def once(sim):
        if battle_ongoing(sim):
            action(sim)
        return False

    simulator.schedule_periodic(delay, once, delay=delay)


def extend_to(simulator, buff_type, seconds, make):
    """`buff_type` のバフの残りを `seconds` 秒以上にする（足りていればそのまま）。"""
    remaining = 0.0
    for active in simulator.state.active_modifiers:
        if type(active.modifier) is buff_type:
            remaining = max(remaining, active.expire_time - simulator.state.time)
    if remaining < seconds:
        simulator.buff_manager.refresh(make(), seconds)


def add_main_stat(context, amount):
    """「味方に適したステータス（筋力/知力/敏捷）+N」: 自分の型のメインステータスへ足す。"""
    field = context.character.job.main_stat
    if field:
        setattr(context.working_stat, field, getattr(context.working_stat, field) + amount)


class Ally(Modifier):
    """味方1人ぶんのバフ。`PARAMS` は `引数名 → (既定値, 説明)`。"""

    display_name = None
    PARAMS = {}

    def __init__(self, **params):
        unknown = set(params) - set(self.PARAMS)
        if unknown:
            raise ValueError(
                f"{self.name}: 不明な引数 {sorted(unknown)}（使えるもの: {sorted(self.PARAMS)}）"
            )
        for key, (default, _) in self.PARAMS.items():
            setattr(self, key, params.get(key, default))
        self.params = tuple(sorted(params.items()))

    @property
    def spec(self):
        """`make_ally` に渡すと同じものが組める文字列。"""
        return ":".join([self.name] + [f"{k}={_format(v)}" for k, v in self.params])

    def describe(self):
        """レポート用の1行（既定値でない引数も出す）。"""
        values = ", ".join(f"{k}={_format(getattr(self, k))}" for k in self.PARAMS)
        return f"{self.display_name}" + (f"（{values}）" if values else "")


def _format(value):
    return f"{value:g}" if isinstance(value, float) else str(value)


# ---------------------------------------------------------------- 潜在心相晶「無限思考」

def own_infinite_thought(character):
    """自分の潜在心相晶が無限思考か（そのときは味方から付与される無限思考を受けない）。"""
    return any(
        getattr(m, "blocks_party_infinite_thought", False)
        for m in character.factor_modifiers or ()
    )


class InfiniteThought(Ally):
    """無限思考＋分輝: 最大HP+3%・器用さ+2%（1スタックあたり）。分輝で味方にも付くが最大スタック-1。

    味方はダメージを与えるたびに付け直すので、**常に最大スタック**として扱う（戦闘開始から）。
    自分の潜在心相晶が無限思考なら受けない（`factor_patterns/infinite_thought.py`）。
    """

    name = "infinite_thought"
    display_name = "無限思考（分輝）"
    HP_UP = 0.03
    MASTERY = 0.02
    PARAMS = {"stacks": (2, "スタック数（3スタック − 分輝の1）")}

    # スキル・戦闘状態を見ず同じ値を足すだけ
    constant_raw = True

    def modify_raw(self, context):
        if own_infinite_thought(context.character):
            return
        context.working_stat.hp_up += self.HP_UP * self.stacks
        context.working_stat.mastery_bonus += self.MASTERY * self.stacks


class InfiniteThoughtLateChant(InfiniteThought):
    """無限思考＋分輝＋終盤速唱: 味方が究極スキルを使った後の10秒間、無限思考の効果が2倍。

    2倍になった分のうち**最大HPは入れていない**（最大HPは戦闘開始時に確定する。
    時限バフによる最大HPの変動は未対応）。器用さの分だけ時限のバフで足す。
    「ただちに1スタック獲得」は、常に最大スタックとしているので何もしない。
    """

    name = "infinite_thought_late_chant"
    display_name = "無限思考（分輝＋終盤速唱）"
    DOUBLE_DURATION = 10
    PARAMS = {
        **InfiniteThought.PARAMS,
        "ultimate_interval": (60.0, "味方が究極スキルを使う間隔（秒）"),
        "ultimate_start": (0.0, "味方が最初に究極スキルを使う時刻（秒）"),
    }

    class LateChantDouble(Modifier):
        """終盤速唱: 無限思考の器用さの分をもう1回（＝2倍）。"""

        def __init__(self, amount):
            self.amount = amount

        def modify_active_raw(self, context):
            context.working_stat.mastery_bonus += self.amount

    def on_battle_start(self, simulator):
        if own_infinite_thought(simulator.character):
            return
        amount = self.MASTERY * self.stacks

        def ultimate(sim, _):
            sim.buff_manager.refresh(self.LateChantDouble(amount), self.DOUBLE_DURATION)

        every(simulator, self.ultimate_interval, ultimate, start=self.ultimate_start)


# ---------------------------------------------------------------- ヴァーダントオラクル

class VerdantOracle(Ally):
    """鼓舞: 知力・筋力・敏捷・耐久力+135（S4 は175）、会心・ファスト・幸運・器用さ・万能+1.5%（ずっと効く）。

    率は変換後の率へそのまま足す（ファストと器用さは速度・属性ボーナスへの換算より前の
    `fast_bonus`/`mastery_bonus`、会心・幸運・万能は `FinalStat` の率）。
    """

    name = "verdant_oracle"
    display_name = "ヴァーダントオラクル（鼓舞）"
    STATS = 135
    RATE = 0.015
    # 鼓舞強化（追加の能力値）と鼓舞の極意（効果2倍）
    EXTRA_STATS = 0
    MULTIPLIER = 1
    # S4（日本版のアップデート予告）: 鼓舞・鼓舞強化の能力値 135 → 175。率は変わらないとした
    STATS_S4 = 175
    EXTRA_STATS_S4 = 0

    constant_raw = True

    @property
    def stats(self):
        return (self.STATS + self.EXTRA_STATS) * self.MULTIPLIER

    def stats_for(self, context):
        """受け取る側のジョブのシーズンの能力値（S4 なら引き上げ後の値）。"""
        season = getattr(getattr(context.character, "job", None), "season", None)
        if season is not None and season.id == "s4":
            return (self.STATS_S4 + self.EXTRA_STATS_S4) * self.MULTIPLIER
        return self.stats

    @property
    def rate(self):
        return self.RATE * self.MULTIPLIER

    def modify_raw(self, context):
        stat = context.working_stat
        stats = self.stats_for(context)
        for field in ("intellect", "strength", "agility", "endurance"):
            setattr(stat, field, getattr(stat, field) + stats)
        stat.fast_bonus += self.rate
        stat.mastery_bonus += self.rate

    def modify_final(self, context):
        stat = context.final_stat
        stat.crit += self.rate
        stat.luck += self.rate
        stat.versatility += self.rate


class VerdantOracleForest(VerdantOracle):
    """森癒型: 鼓舞強化（能力値+135）と鼓舞の極意（鼓舞の効果2倍）。

    極意の2倍は鼓舞強化の分にも掛かるものとする（仮）: 能力値 (135+135)×2=540、率 3%。
    S4 は鼓舞・鼓舞強化とも175で (175+175)×2=700。
    """

    name = "verdant_oracle_forest"
    display_name = "ヴァーダントオラクル・森癒型（鼓舞＋鼓舞強化＋鼓舞の極意）"
    EXTRA_STATS = 135
    EXTRA_STATS_S4 = 175
    MULTIPLIER = 2


# ---------------------------------------------------------------- ビートパフォーマー

class BeatPerformerResonance(Ally):
    """響奏型: ヒーリングメロディー（常時）の能力共鳴で、メインステータス+味方の知力の8%。

    - 会心共鳴: パッショネート/レイジパッショネートの発動後10秒間、能力共鳴が2倍。
      レイジパッショネートの詠唱中は2倍の効果時間を更新し、0.2秒ごとに+0.4秒延ばす
    - 能力共鳴オーバーロード: アンコールの使用から15秒間、能力共鳴+100%

    2倍と+100%が重なったときは**足し算**（基本の1 + 2倍の1 + オーバーロードの1 = 3倍。仮）。

    味方の行動は簡易的に決まった周期とする: パッショネートは
    `passionate_interval` 秒ごと（リキャスト20秒をアビリティ「響奏型」が1秒ごとに1秒縮めるので
    10秒）に使い、1分間に `rage_per_minute` 回が等間隔にレイジパッショネートになる。
    アンコールは `encore_interval` 秒ごと（0ならオーバーロードなし）。
    """

    name = "beat_performer_resonance"
    display_name = "ビートパフォーマー・響奏型（能力共鳴＋会心共鳴＋オーバーロード）"
    RATE = 0.08
    DOUBLE_DURATION = 10
    RAGE_TICK = 0.2
    RAGE_EXTENSION = 0.4
    OVERLOAD_DURATION = 15
    PARAMS = {
        "intellect": (6000.0, "味方の知力"),
        "passionate_interval": (10.0, "パッショネートを使う間隔（秒）"),
        "chant": (2.1, "パッショネート/レイジパッショネートの詠唱時間（秒）"),
        "rage_per_minute": (5.0, "1分間にレイジパッショネートになる回数"),
        "encore_interval": (45.0, "アンコールを使う間隔（秒。リキャスト45秒。0ならオーバーロードなし）"),
        "start": (0.0, "味方が最初にパッショネートとアンコールを使う時刻（秒）"),
    }

    @property
    def amount(self):
        return self.intellect * self.RATE

    constant_raw = True

    def modify_raw(self, context):
        add_main_stat(context, self.amount)

    class ResonanceBoost(Modifier):
        """能力共鳴をもう1回ぶん（会心共鳴の2倍・オーバーロードの+100%）。"""

        def __init__(self, amount):
            self.amount = amount

        def modify_active_raw(self, context):
            add_main_stat(context, self.amount)

    class ResonanceDouble(ResonanceBoost):
        """会心共鳴の2倍の分。"""

    class ResonanceOverload(ResonanceBoost):
        """能力共鳴オーバーロードの+100%の分。"""

    def is_rage(self, index):
        """index 回目（0から）のパッショネートがレイジパッショネートか（1分間の回数を等間隔に配る）。"""
        per_cast = self.rage_per_minute * self.passionate_interval / 60
        return int((index + 1) * per_cast + 1e-9) > int(index * per_cast + 1e-9)

    def on_battle_start(self, simulator):
        amount = self.amount

        def make_double():
            return self.ResonanceDouble(amount)

        def passionate(sim, index):
            if self.is_rage(index):
                # 詠唱の開始で更新し、詠唱中の延長（0.2秒ごとに+0.4秒）をまとめて足す
                ticks = int(self.chant / self.RAGE_TICK + 1e-9)
                extend_to(sim, self.ResonanceDouble, self.DOUBLE_DURATION + ticks * self.RAGE_EXTENSION,
                          make_double)
            # 発動（詠唱の完了）の後の10秒間
            later(sim, self.chant,
                  lambda s: extend_to(s, self.ResonanceDouble, self.DOUBLE_DURATION, make_double))

        every(simulator, self.passionate_interval, passionate, start=self.start)

        if self.encore_interval > 0:
            def encore(sim, _):
                sim.buff_manager.refresh(self.ResonanceOverload(amount), self.OVERLOAD_DURATION)

            every(simulator, self.encore_interval, encore, start=self.start)


class BeatPerformerFinale(Ally):
    """狂音型の終幕指令（S4 で追加。日本版のアップデート予告）: アンコールの発動後10秒間、
    メインステータス（筋力/知力/敏捷のうち味方に適したもの）+ビートパフォーマー自身の知力の10%。

    - 響奏型と重複せず、響奏型が優先される（予告）: 響奏型の味方（`beat_performer_resonance`）も載っていれば何もしない
    - 音爆延長: 音符を付けるたびに0.3秒延び、延びた間は効果が50%。音符の付き方のモデルは無いので、
      延びた秒数の合計を `extension` で渡す（既定0）。10秒の後に続けて50%で付くとした（仮）
    - S4 のジョブでだけ働く（S3 には無い効果）
    - アンコールは `encore_interval` 秒ごと（リキャスト45秒）
    """

    name = "beat_performer_finale"
    display_name = "ビートパフォーマー・狂音型（終幕指令）"
    # 働くシーズン（受け取る側のジョブのシーズン）。None ならすべて
    SEASONS = ("s4",)
    RATE = 0.10
    DURATION = 10
    EXTENSION_RATE = 0.5
    PARAMS = {
        "intellect": (6000.0, "ビートパフォーマーの知力"),
        "encore_interval": (45.0, "アンコールを使う間隔（秒。リキャスト45秒）"),
        "extension": (0.0, "音爆延長で延びる秒数（その間は効果50%）"),
        "start": (0.0, "味方が最初にアンコールを使う時刻（秒）"),
    }

    @property
    def amount(self):
        return self.intellect * self.RATE

    class FinaleBuff(Modifier):
        """終幕指令のステータスバフ（延長の間は `amount` が半分のインスタンス）。"""

        def __init__(self, amount):
            self.amount = amount

        def modify_active_raw(self, context):
            add_main_stat(context, self.amount)

    def active(self, character):
        """この味方の効果が働くか（S4 のジョブで、響奏型の味方がいないとき）。"""
        season = getattr(character.job, "season", None)
        if season is None or season.id not in self.SEASONS:
            return False
        return not any(isinstance(a, BeatPerformerResonance) for a in character.allies or ())

    def on_battle_start(self, simulator):
        if not self.active(simulator.character):
            return
        amount = self.amount

        def encore(sim, _):
            sim.buff_manager.refresh(self.FinaleBuff(amount), self.DURATION)
            if self.extension > 0:
                later(sim, self.DURATION, lambda s: s.buff_manager.refresh(
                    self.FinaleBuff(amount * self.EXTENSION_RATE), self.extension))

        every(simulator, self.encore_interval, encore, start=self.start)


# ---------------------------------------------------------------- 戦闘の状況（被弾・回復）

class BattleCondition(Ally):
    """味方のバフではなく、被弾・回復の**状況**を表す条件（モジュールの価値の測り分け用）。

    ステータスには何も足さない。被ダメージ・回復のモデルが無いので、それで動く効果の扱いを
    ここで決める（いま見ているのはモジュール「極・HP変動」「極・適応力」だけ）:

    - `hp_wave_uptime` … 自分のHPの払い・回復で極・HP変動が付いていない間を、被弾・味方の回復が補う割合
      （0〜1）。1なら常時発動、0なら自分のHPが動いたときだけ。間の値は、その割合を掛けた平均として足す
    - `adaptability_uptime` … 極・適応力（攻撃を受けると消え、5秒被弾しなければ戻る）の
      攻撃力+%が付いている割合。付いている間の攻撃力の平均として掛ける

    どの条件も載っていなければ、HPは自分の払いと回復でしか動かず、適応力は常時ON（`DummyCondition` で
    `hp_wave=0`・`adaptability=1` としたときと同じ）。
    """

    hp_wave_uptime = 0.0
    adaptability_uptime = 1.0


HP_WAVE_LABEL = "極・HP変動を被弾・味方の回復で補う割合（0〜1）"


def _set_uptimes(condition):
    for value, label in ((condition.hp_wave, "極・HP変動を補う割合"), (condition.adaptability, "極・適応力の稼働率")):
        if not 0 <= value <= 1:
            raise ValueError(f"{label}は 0〜1 にしてください")
    condition.hp_wave_uptime = condition.hp_wave
    condition.adaptability_uptime = condition.adaptability


class DummyCondition(BattleCondition):
    """測定用のかかし。極・HP変動を補う割合（`hp_wave`）と、極・適応力の稼働率（`adaptability`）を選ぶ。

    かかしは攻撃を受けるかどうかを立つ位置などで選べるので、攻撃の有無ではなく効果の維持で表す。
    引数なしは、以前の「攻撃してくるかかし」（HPが常に変化し、極・適応力は付かない）と同じ。保存したビルドが
    引数なしで持っているので、名前と既定値は変えない。
    """

    name = "dummy_attacking"
    display_name = "かかし（極・HP変動と極・適応力の稼働率）"

    PARAMS = {
        "hp_wave": (1.0, HP_WAVE_LABEL),
        "adaptability": (0.0, "極・適応力の稼働率（0〜1）"),
    }

    def __init__(self, **params):
        super().__init__(**params)
        _set_uptimes(self)


class RealCombat(BattleCondition):
    """実戦。味方の回復と被弾でHPが変化し、極・HP変動は `hp_wave` の割合を補い（既定は常時発動）、極・適応力は
    `adaptability` の割合だけ付く（既定の50%は仮）。"""

    name = "real_combat"
    display_name = "実戦"

    PARAMS = {"hp_wave": (1.0, HP_WAVE_LABEL), "adaptability": (0.5, "極・適応力の稼働率（仮）")}

    def __init__(self, **params):
        super().__init__(**params)
        _set_uptimes(self)


# ---------------------------------------------------------------- 極限空間（団結の力・誓約の儀）

# `ALLY_REGISTRY` には入れない（戦闘の条件 `unity`・`vow` が載せる。`optimizer/battle.py`）

class UnityPower(Ally):
    """団結の力: 与ダメージ×1.25。ほかの区分と足し合わない独立した掛け算。

    極限空間で、PTメンバーのロールの条件を満たすと常に付く（条件のモデルは無く、付くかどうかだけを選ぶ）。
    幸運の一撃・祈り強度に比例する固定ダメージ・イマジンの攻撃にも掛かるものとした（仮）。与ダメージから決まる
    追加発動（`Skill.flat_damage`）は、元のダメージに掛かっているので二重には掛からない。
    """

    name = "unity_power"
    display_name = "団結の力"
    DAMAGE_UP = 0.25

    def modify_final(self, context):
        context.final_stat.damage_multiplier *= 1 + self.DAMAGE_UP


class VowRite(Ally):
    """誓約の儀: 選んだステータス（会心・ファスト・幸運・器用さ・万能）の率+0.5%×誓約レベル（1〜6。戦闘中は変わらない）。

    変換後の率へそのまま足す（鼓舞の率と同じ行き先。ファスト・器用さは速度・属性ボーナスへの換算より前）。
    """

    name = "vow_rite"
    display_name = "誓約の儀"
    PER_LEVEL = 0.005
    MAX_LEVEL = 6
    STATS = {"crit": "会心", "fast": "ファスト", "luck": "幸運", "mastery": "器用さ", "versatility": "万能"}

    constant_raw = True

    def __init__(self, stat, level):
        super().__init__()
        if stat not in self.STATS:
            raise ValueError(f"誓約の儀のステータスが不明です: {stat}（{tuple(self.STATS)}）")
        if level not in range(1, self.MAX_LEVEL + 1):
            raise ValueError(f"誓約の儀のレベルは 1〜{self.MAX_LEVEL} にしてください")
        self.stat = stat
        self.level = int(level)
        self.amount = self.PER_LEVEL * self.level

    def describe(self):
        return f"{self.display_name}（{self.STATS[self.stat]}+{self.amount * 100:g}%・Lv{self.level}）"

    def modify_raw(self, context):
        if self.stat in ("fast", "mastery"):
            name = f"{self.stat}_bonus"
            setattr(context.working_stat, name, getattr(context.working_stat, name) + self.amount)

    def modify_final(self, context):
        if self.stat not in ("fast", "mastery"):
            stat = context.final_stat
            setattr(stat, self.stat, getattr(stat, self.stat) + self.amount)


# ---------------------------------------------------------------- 味方が使うイマジン

class AllyImagine(Ally):
    """味方が使うイマジンのうち、周囲の味方（最大10名）にも効果が付くもの（スタレゾ Wiki
    「バトルイマジン」の一覧で「自身と周囲の味方最大10名」と書かれているもの）。

    味方は `interval` 秒ごと（0ならそのイマジンのリキャスト）に使い、自分は**アクティブの効果だけ**
    を受ける（攻撃・パッシブは味方のもの）。効果は自分で使ったときと同じバフの型なので、自分も同じ
    イマジンを使うと付け直しになり（重ならない）、「60秒間は同タイプ効果を受けられない」も
    自分の使用と共通に数える（`receive_active`）。

    味方の値が自身の値より弱いもの（`STRENGTH` < 1）は `receive_party_share` で受ける: 自分の
    （強い）効果が付いている間は付け直さず、自分のイマジンの効果としても数えない（ローテーションの
    「切れたイマジンを入れ直す」は、味方の分だけが付いていれば自分のイマジンを使う）。
    """

    IMAGINE = None
    # 味方が受ける効果の強さ（自分が使ったときの値に対する比）
    STRENGTH = 1.0
    PARAMS = {
        "refine": (float(DEFAULT_REFINE), "味方のイマジンの凸（0〜5）"),
        "interval": (0.0, "味方が使う間隔（秒。0ならそのイマジンのリキャスト）"),
        "start": (0.0, "味方が最初に使う時刻（秒）"),
    }

    def on_battle_start(self, simulator):
        imagine = self.IMAGINE(int(self.refine))
        interval = self.interval or (
            imagine.charge_time if imagine.max_charges > 1 else imagine.recast
        )

        def use(sim, _):
            if self.STRENGTH < 1.0:
                receive_party_share(sim, imagine, self.STRENGTH)
            else:
                receive_active(sim, imagine, self.STRENGTH)

        every(simulator, interval, use, start=self.start)


class AllyGatogriff(AllyImagine):
    """ガトグリフ: 15秒間メインステータス+%（60秒間は同タイプ効果を受けられない）。被回復量は入れていない。"""
    name = "imagine_gatogriff"
    display_name = "味方のイマジン: ガトグリフ"
    IMAGINE = Gatogriff


class AllyTina(AllyImagine):
    """ティナ: 20秒間リキャスト速度+%（60秒間は同効果を受けられない）。"""
    name = "imagine_tina"
    display_name = "味方のイマジン: ティナ"
    IMAGINE = Tina


class AllyBasilisk(AllyImagine):
    """バジリスク: 10秒間全属性ボーナス+%（60秒間は同タイプ効果を受けられない）。"""
    name = "imagine_basilisk"
    display_name = "味方のイマジン: バジリスク"
    IMAGINE = Basilisk


class AllyRagingGold(AllyImagine):
    """猛る金色: 15秒間バリア。バリアを持つ間、自分がダメージを与えると自分の攻撃力で雷撃
    （0.5秒に1回）。バリアそのものは入れていない。"""
    name = "imagine_raging_gold"
    display_name = "味方のイマジン: 猛る金色"
    IMAGINE = RagingGold


class AllyVenomineNest(AllyImagine):
    """ヴェノミーンの巣: 8秒間、与ダメージ+%（脆弱/与ダメージアップの「味方」の値。自身の値の半分）。"""
    name = "imagine_venomine_nest"
    display_name = "味方のイマジン: ヴェノミーンの巣"
    IMAGINE = VenomineNest
    STRENGTH = 0.5


class AllyForeignBanditChief(AllyImagine):
    """異国の山賊長ヒグマ: 15秒間、範囲内のPT全員の攻撃力+%（PTの値＝自身の値の1/3。5凸でPT10%・自身30%）。
    常に範囲内にいるものとする。【スタック不可】なので自分もヒグマを使えば強い方が付く。"""
    name = "imagine_foreign_bandit_chief"
    display_name = "味方のイマジン: 異国の山賊長ヒグマ"
    IMAGINE = ForeignBanditChief
    STRENGTH = 1 / 3


class AllyClockGazer(AllyImagine):
    """クロックゲイザー: 15秒間、エリア内のPTの攻撃力・攻撃速度・詠唱速度+%（自身は2.5倍なので、
    PTの値はその 1/2.5）。常にエリアの中にいるものとする。【スタック不可】"""
    name = "imagine_clock_gazer"
    display_name = "味方のイマジン: クロックゲイザー"
    IMAGINE = ClockGazer
    STRENGTH = 1 / ClockGazer.SELF


class AllyValleyVanguard(AllyImagine):
    """渓谷の尖兵: 15秒間全属性ボーナス+%（自身と同じ値）。レジストで増える分は入れていない。【スタック不可】"""
    name = "imagine_valley_vanguard"
    display_name = "味方のイマジン: 渓谷の尖兵"
    IMAGINE = ValleyVanguard


class AllyDreamHost(AllyImagine):
    """夢現の宿主: 15秒間攻撃力+%（自身と同じ値）。使った味方のバリアは最後まで残るものとする（仮）。【スタック不可】"""
    name = "imagine_dream_host"
    display_name = "味方のイマジン: 夢現の宿主"
    IMAGINE = DreamHost


class AllyGoblinGuard(AllyImagine):
    """ゴブリン衛士: 命中した敵の物理防御力ダウン（10秒）。敵に付く効果なので、物理のジョブなら自分の攻撃にも効く。
    常に自分と同じ敵に当たるものとする。【スタック不可】"""
    name = "imagine_goblin_guard"
    display_name = "味方のイマジン: ゴブリン衛士"
    IMAGINE = GoblinGuard


# ---------------------------------------------------------------- 味方のモジュール

class AllyKiwamiLuckCrit(Ally):
    """味方のモジュール「極・幸運会心」: パーティ全員の会心ダメージ+3.1%/+5.2%・幸運の一撃ダメージ
    +2%/+3.4%（効果 Lv5/Lv6。Lv4 以下はパーティへの効果なし）。値は自分のモジュールの表
    （`KiwamiLuckCrit.VALUES`。自身は2倍）の半分。

    **同時に複数は有効にならない**（効果の説明。ゲーム内で確認）ので、自分も極・幸運会心を着けていれば
    項目ごとに強い方だけが効く（自分の値は2倍なので、自分が Lv5 以上ならふつうは自分の方）。
    """

    name = "kiwami_luck_crit"
    display_name = "味方のモジュール: 極・幸運会心"
    PARAMS = {"level": (6.0, "味方のモジュールの効果レベル（5か6。4以下はパーティへの効果なし）")}
    # 自分のモジュールの値はパーティへの値の2倍
    SELF = 2

    constant_raw = True

    def _value(self, key):
        level = int(self.level)
        if not 1 <= level <= 6:
            raise ValueError(f"{self.name}: level は 1〜6（{self.level}）")
        return KiwamiLuckCrit.VALUES[key][level - 1] / self.SELF

    def modify_raw(self, context):
        # 自分の極・幸運会心の分は自分のモジュールが足しているので、それを超える分だけ足す
        own = [m for m in context.character.modules or () if isinstance(m, KiwamiLuckCrit)]
        for key in ("dmg_crit", "dmg_luck"):
            mine = max((m.value(key) for m in own), default=0.0)
            extra = max(0.0, self._value(key) - mine)
            setattr(context.working_stat, key, getattr(context.working_stat, key) + extra)


# 名前で引くための唯一の一覧。味方のバフを足したらここにも足す
ALLY_REGISTRY = (
    InfiniteThought,
    InfiniteThoughtLateChant,
    VerdantOracle,
    VerdantOracleForest,
    BeatPerformerResonance,
    BeatPerformerFinale,
    AllyGatogriff,
    AllyTina,
    AllyBasilisk,
    AllyRagingGold,
    AllyVenomineNest,
    AllyForeignBanditChief,
    AllyClockGazer,
    AllyValleyVanguard,
    AllyDreamHost,
    AllyGoblinGuard,
    AllyKiwamiLuckCrit,
    DummyCondition,
    RealCombat,
)

# 画面の味方のバフの欄に出すもの（被弾・回復の状況は戦闘の条件で選ぶ）
PARTY_ALLIES = tuple(cls for cls in ALLY_REGISTRY if not issubclass(cls, BattleCondition))


def make_ally(spec):
    """`"名前"` / `"名前:引数=値:引数=値"` / クラス / インスタンス → `Ally` のインスタンス。"""
    if isinstance(spec, Ally):
        return spec
    if isinstance(spec, type):
        return spec()
    name, *items = spec.split(":")
    candidates = {cls.name: cls for cls in ALLY_REGISTRY}
    if name not in candidates:
        raise ValueError(f"Unknown ally: {name!r}. available: {sorted(candidates)}")
    params = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"{spec!r}: 引数は `名前=値` で書く（{item!r}）")
        params[key] = float(value)
    return candidates[name](**params)
