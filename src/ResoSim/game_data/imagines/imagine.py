"""バトルイマジンの共通部品。

イマジンは「共鳴スキル」（`skill_type = "imagine"`）で、装備しているだけで効くパッシブと、
使ったときの攻撃・一定時間のバフ（アクティブ）を持つ。数値は**凸**（0凸〜5凸）で変わる。

凸は因子のグレードと違って ID（`name`）に含めない——ローテーションや集計は `"muku_boss"` の
まま引けるようにしたいので。そのかわり、凸ごとに**数値だけのサブクラス**を1つずつ作る
（`Imagine.at(refine)`）。リキャスト・チャージ・攻撃はクラスの属性として読まれる
（`RecastManager` は型をキーにし、型の属性を読む）ので、インスタンスではなくクラスが凸を持つ。
`MukuBoss(3)` / `MukuBoss(refine=3)` と書くと3凸のサブクラスのインスタンスが返る。
凸を省略すると `DEFAULT_REFINE`（5凸）。

数値は「凸 → 値」の6つ組で書く（1つの数なら凸で変わらない）。ゲームの凸の伸び方は
ほぼ次の4通りなので `grow(無凸の値, 伸び方)` で作る:

| 伸び方 | 1〜5凸 | 使われるところ |
|---|---|---|
| `STEP_DAMAGE` | +15%ずつ（5凸で×1.75） | 攻撃の倍率 |
| `STEP_DAMAGE_B` | +7.5/15/37.5/45/52.5% | 一部の攻撃の倍率（プロビデンスアイ等） |
| `STEP_ACTIVE` | +20%ずつ（5凸で×2） | アクティブのバフ |
| `STEP_PASSIVE` | +30%ずつ（5凸で×2.5） | パッシブ |

効果は2つの表で書ける（どちらも `(行き先, 凸ごとの値)` の並び）:

- `PASSIVE` … 装備しているだけで効く
- `ACTIVE` … 使った後 `DURATION` 秒のあいだ効く（`Buff`）

行き先は `WorkingStat`/`FinalStat` のフィールド名か、下のセンチネル。`WorkingStat` にある名前は
生ステータスの段（`modify_raw`）、無い名前（`crit`・`versatility`・`recast_speed` などの率）は
変換後の段（`modify_final`）で足す。`"dmg_bonus@mastery"` のように `@スキル種別` を付けると、
その種別のスキルの攻撃にだけ足す（変換後の段）。
表で書けない効果は `passive_final` / `active_raw` / `active_final` と Modifier のフック
（`on_hit`・`on_cast`・`on_battle_start`）で書く。表の `PASSIVE` の生ステータスの行は
`constant_raw`（戦闘中ずっと同じ値を足すだけ）なので、条件つきの生ステータスの効果を書く
クラスは `modify_raw` を上書きする（`super().modify_raw(context)` を呼ぶこと）。

**ブレイク値は持つだけ**（`Attack.break_value`。ブレイクのモデルはまだ無い）。
**レア度**（`rarity`）は効果を持たず、最適化の絞り込み条件に使う（`registry.imagines_of`）。

攻撃の種別（物理/魔法）は**ジョブに合わせる**（イマジンの「魔法ダメージ」も物理のジョブなら
物理攻撃力で計算する。仮）。属性はゲームの説明に書いてあるもの（「氷属性物理ダメージ」）だけ
`Skill.element` に入れ、書いていないものは**属性なし**（`NO_ELEMENT`。属性攻撃力も属性ボーナスも乗らない）。
5体のかかしの1分間の実測で、ムークスカウトの1ヒットが火属性の計算より18.3%低く、属性なしの計算と0.8%で合った
（ムークボスも同じ比）。
**発動時間はすべてのイマジンで0.70秒・攻撃速度で縮まない**（`IMAGINE_CAST_TIME`。ムークボス・ムークスカウトの実測。
ほかのイマジンも同じとした——仮）。発動からヒットまでの時間は ムークボス 1.67秒・ムークスカウト 0.87秒・
ロローラ 0.87秒が実測で（`Hit.at`）、書いていないイマジンは発動の終了（0.70秒）に当たる（仮）。
"""

import dataclasses

# 属性なしの攻撃（`Skill.element`。None はジョブの属性なので別の値で表す）
NO_ELEMENT = "none"

from game_data.battle_helpers import cooldown, state_of
from game_data.skills.skill import Attack, Skill
from model.modifier import Modifier
from model.working_stat import WorkingStat


# ---- レア度 --------------------------------------------------------------
SPECIAL_GOLD = "humanoid"   # 特殊金（特殊金品質）。値は保存した条件・コマンドの指定で使うので以前のまま
GOLD = "gold"           # 金
EVENT = "event"         # イベント
PURPLE = "purple"       # 紫
RARITIES = (SPECIAL_GOLD, GOLD, EVENT, PURPLE)
RARITY_DISPLAY_NAMES = {SPECIAL_GOLD: "特殊金", GOLD: "金", EVENT: "イベント", PURPLE: "紫"}


# ---- 凸 ------------------------------------------------------------------
REFINES = 6            # 0凸〜5凸
DEFAULT_REFINE = 5

STEP_DAMAGE = (0.0, 0.15, 0.30, 0.45, 0.60, 0.75)
STEP_DAMAGE_B = (0.0, 0.075, 0.15, 0.375, 0.45, 0.525)
STEP_ACTIVE = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
STEP_PASSIVE = (0.0, 0.3, 0.6, 0.9, 1.2, 1.5)

# リキャスト（チャージ時間）の凸の刻み
RECAST_90 = (90, 90, 90, 75, 75, 60)
RECAST_120 = (120, 120, 120, 100, 100, 80)
RECAST_150 = (150, 150, 150, 125, 125, 100)

# チャージを持つイマジンのリキャスト（チャージが残っていても次を使えるまでの間隔）。
# 既存のムークボスの値（1秒）に揃えてある
CHARGE_RECAST = 1

# 「200%+シーズンLv×1%」のシーズンLv（防御力に比例するダメージ。ファルファラ・黒磊兵団の指揮官）。
# 値が分からないので0にしてある（未入力）
SEASON_LEVEL = 0

# クラススキル（通常攻撃・特殊攻撃・マスタリースキル・究極スキル）
CLASS_SKILL_TYPES = ("basic", "special", "mastery", "ultimate")


def grow(base, steps):
    """無凸の値 `base` から、凸ごとの値の6つ組を作る。"""
    return tuple(base * (1 + step) for step in steps)


def scaled(values, factor):
    """凸ごとの値（6つ組または1つの数）を factor 倍する。"""
    if isinstance(values, tuple):
        return tuple(v * factor for v in values)
    return values * factor


def pick(values, refine):
    """凸ごとの値から、その凸の値を取る（1つの数ならそのまま）。"""
    if isinstance(values, tuple):
        return values[refine]
    return values


def is_class_skill(skill):
    return skill.skill_type in CLASS_SKILL_TYPES


def is_pressed_class_skill(skill, include_basic=True):
    """プレイヤーが押したクラススキルか（発動効果を除く）。

    発動効果（炎舞エリアなど）は `on_cast` にも来るが、「スキルをアクティブ発動するたび」の
    数には入れない。発動効果は幸運の一撃が出ないスキル（`Skill.can_be_lucky = False`）という
    約束なので、それで見分ける。
    """
    if not skill.can_be_lucky:
        return False
    if not include_basic and skill.skill_type == "basic":
        return False
    return is_class_skill(skill)


# ---- 効果の行き先 ----------------------------------------------------------
MAIN_STATS = "@main_stats"          # 「筋力/知力/敏捷 +X%」: 3つの *_up すべて
JOB_MAIN_STAT = "@job_main_stat"    # 「現在の型の筋力/知力/敏捷」: Job.main_stat の *_up
ADAPTIVE_ATK_UP = "@adaptive_atk_up"   # 「攻撃力+X%」（物理/魔法はジョブに合わせる）

_RAW_FIELDS = frozenset(f.name for f in dataclasses.fields(WorkingStat))
_RAW_SENTINELS = frozenset((MAIN_STATS, JOB_MAIN_STAT, ADAPTIVE_ATK_UP))


def add_adaptive_atk_up(context, amount):
    """「適応攻撃力+X%」: ジョブの攻撃の種別（Job.damage_type）の攻撃力アップへ足す。

    炎舞（物理）なら atk_up、Frost Mage（魔法）なら atk_magic_up。
    """
    stat = context.working_stat
    if context.character.job.damage_type == "physical":
        stat.atk_up += amount
    else:
        stat.atk_magic_up += amount


def add_final_atk_up(context, amount):
    """変換後の段で「攻撃力+X%」を足す（`add_adaptive_atk_up` と同じ結果になる）。

    攻撃力は `(攻撃力) × (1 + 攻撃力アップ) + 料理攻撃力` なので、攻撃力アップへ amount を
    足すのは変換後の攻撃力へ `WorkingStat` の攻撃力 × amount を足すのと同じ。ファスト・器用さの
    ような変換後の率を見て量が決まる効果（プレデター）が使う。
    """
    if context.character.job.damage_type == "physical":
        context.final_stat.atk += context.working_stat.atk * amount
    else:
        context.final_stat.atk_magic += context.working_stat.atk_magic * amount


def add_stat(context, target, amount):
    """効果の表の1行を足す（行き先は `Imagine` の説明を参照）。"""
    if not amount:
        return
    if target == MAIN_STATS:
        stat = context.working_stat
        stat.strength_up += amount
        stat.intellect_up += amount
        stat.agility_up += amount
    elif target == JOB_MAIN_STAT:
        main_stat = context.character.job.main_stat
        if main_stat:
            field = f"{main_stat}_up"
            setattr(context.working_stat, field, getattr(context.working_stat, field) + amount)
    elif target == ADAPTIVE_ATK_UP:
        add_adaptive_atk_up(context, amount)
    elif "@" in target:
        field, skill_type = target.split("@")
        if context.skill.skill_type == skill_type:
            setattr(context.final_stat, field, getattr(context.final_stat, field) + amount)
    elif target in _RAW_FIELDS:
        setattr(context.working_stat, target, getattr(context.working_stat, target) + amount)
    else:
        setattr(context.final_stat, target, getattr(context.final_stat, target) + amount)


def is_raw_target(target):
    return target in _RAW_SENTINELS or ("@" not in target and target in _RAW_FIELDS)


# ---- 攻撃 ----------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Hit:
    """イマジンの攻撃1つ。倍率は凸ごとの値（6つ組）か1つの数。固定値は凸で変わらない。"""

    ratio: object
    fixed: float = 0
    break_value: float = 0
    delay: float = 0
    # 発動時間に対する割合でのヒットの位置（`Attack.at`）。None なら発動の終了＋delay
    at: float | None = None
    # 当たる敵の数の上限（`Attack.max_targets`）。None なら全員
    max_targets: int | None = None

    def attack(self, refine):
        return Attack(
            ratio=pick(self.ratio, refine), fixed=self.fixed,
            delay=self.delay, break_value=self.break_value, at=self.at,
            max_targets=self.max_targets,
        )


def split_hit(hit, count):
    """1つの攻撃 `hit` を、倍率・固定値・ブレイク値を等分した `count` ヒットに分ける（時刻は同じ）。"""
    def part(value):
        if isinstance(value, (tuple, list)):
            return tuple(v / count for v in value)
        return value / count

    piece = dataclasses.replace(
        hit, ratio=part(hit.ratio), fixed=hit.fixed / count, break_value=hit.break_value / count,
    )
    return (piece,) * count


# 発動時間（次のスキルを使えるまで）のあるイマジンの発動時間。**攻撃速度で縮まない**
# （実測: 攻撃速度46.78%でも76.78%でも1つ0.70秒）。ヒットの時刻も秒のまま縮まない
IMAGINE_CAST_TIME = 0.70


def measured_at(cast_time, seconds):
    """発動→ヒットの実測の秒を、発動時間 `cast_time`（縮まない）に対する割合（`Hit.at`）に直す。"""
    return seconds / cast_time


class ImagineProc(Skill):
    """イマジンの効果が撃つ追加の攻撃（流星・落雷・燃焼など）。発動効果の扱い:
    幸運の一撃は出ず（`can_be_lucky`）、スキル種別を持たない（クラススキルの数に入らない）。

    `source` は撃ったイマジンの名前で、「ダメージを与えると」系の効果が自分の撃った攻撃で
    自分を再び発動させないように見る。
    """

    skill_type = None
    can_be_lucky = False

    def __init__(self, name, ratio, fixed=0.0, count=1, interval=0.0, element=NO_ELEMENT,
                 luck_effect=False, source=None, scaling="atk", always_crit=False,
                 can_crit=True, weight=1.0, hit_delay=0.0, target_tag="single", max_targets=None):
        self.name = name
        self.attacks = tuple(
            Attack(ratio=ratio, fixed=fixed, delay=interval * i) for i in range(count)
        )
        self.element = element
        self.luck_effect = luck_effect
        self.source = source
        self.scaling = scaling
        self.always_crit = always_crit
        self.can_crit = can_crit
        self.damage_weight = weight
        self.hit_delay = hit_delay
        self.target_tag = target_tag
        self.max_targets = max_targets


def is_own_proc(skill, imagine):
    """その攻撃が、このイマジン自身の効果が撃ったものか。"""
    return getattr(skill, "source", None) == imagine.name


# ---- バフ ----------------------------------------------------------------
class ImagineBuff(Modifier):
    """イマジンのアクティブの効果（`Imagine.ACTIVE` と `active_raw`/`active_final`）。

    イマジンごとに型が作られ（`Imagine.Buff`）、`BuffManager.refresh` で付く（同じイマジンの
    効果は重ならない）。バフのインスタンスは使うたびに作るので、延長の回数などの状態を
    持たせてよい。`strength` は効果の強さ（期待値モードで確率の重みを載せるとき用）。
    """

    owner = None   # イマジンのクラス（Imagine.__init_subclass__ が入れる）

    def __init__(self, imagine=None, strength=1.0, party_share=False):
        self.imagine = imagine if imagine is not None else type(self).owner()
        self.strength = strength
        # 味方が使ったイマジンの「周囲の味方」の分（自身の値より弱い。`receive_party_share`）。
        # 自分のイマジンの効果としては数えない（`Imagine.active_buff`）
        self.party_share = party_share

    def modify_active_raw(self, context):
        self.imagine.apply_active(context, self, raw=True)

    def modify_active_final(self, context):
        self.imagine.apply_active(context, self, raw=False)


# ---- 本体 ----------------------------------------------------------------
class Imagine(Skill):
    skill_type = "imagine"
    # 説明に属性の書いていないイマジンの攻撃は属性なし（モジュールの docstring）
    element = NO_ELEMENT
    display_name = None
    rarity = None
    refine = DEFAULT_REFINE
    # 発動時間（次のスキルを使えるまで）。すべてのイマジンで同じ0.70秒・攻撃速度で縮まない（モジュールの docstring）
    cast_time = IMAGINE_CAST_TIME
    fixed_cast_time = True
    # イマジンの攻撃は召喚されたイマジン（別のエンティティ）のもので、特殊攻撃のスタック（敵が受ける自分のダメージ
    # アップ）は乗らない（S4双炎型の3分間の実測で、乗せたムークスカウトの1ヒットはほかのスキルより約11%高く、
    # 汎用の区分の+15%と合う。流星火と同じ）。イマジンの効果が撃つ追加の攻撃（`ImagineProc`）はそのまま（仮）
    by_summon = True
    # 複数の敵へのダメージのタグ（ゲームのスキルの表示の「範囲」「単体」）。範囲のものが多いので既定は範囲で、
    # 単体のイマジンだけが "single" を書く。実測したムークボス・イゴレウス（範囲）・ヘヴンスカイ（単体）とも合う
    target_tag = "area"

    # リキャスト（チャージを持つものはチャージ時間）。凸ごとの値か1つの数
    RECAST = 0
    CHARGES = 1
    # アクティブの効果時間（0 ならバフを付けない）
    DURATION = 0
    HITS = ()
    PASSIVE = ()
    ACTIVE = ()
    # 「【60秒間は同タイプ効果を受けられない】」の秒数（0なら無し）。自分の使用と味方の使用
    # （game_data/allies.py の味方のイマジン）で共通に数える（`receive_active`）
    PARTY_LOCKOUT = 0

    def __new__(cls, refine=None, **kwargs):
        if refine is not None and refine != cls.refine:
            cls = cls.at(refine)
        return super().__new__(cls)

    def __init__(self, refine=None, **kwargs):
        if kwargs:
            raise TypeError(f"{type(self).__name__} got unexpected arguments: {sorted(kwargs)}")

    @classmethod
    def at(cls, refine):
        """その凸の（数値だけの）サブクラス。既定の凸なら元のクラスそのもの。"""
        base = cls.__dict__.get("_refine_base") or cls
        if not 0 <= refine < REFINES or refine != int(refine):
            raise ValueError(f"{base.name}: 凸は0〜5（{refine!r}）")
        if refine == base.refine:
            return base
        cache = base.__dict__.get("_refined")
        if cache is None:
            cache = {}
            setattr(base, "_refined", cache)
        refined = cache.get(refine)
        if refined is None:
            refined = type(base.__name__, (base,), {
                "refine": refine,
                "_refine_base": base,
                "__module__": base.__module__,
                "__qualname__": f"{base.__qualname__}[{refine}凸]",
            })
            cache[refine] = refined
        return refined

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        refine = cls.refine
        if cls.RECAST:
            if cls.CHARGES > 1:
                cls.max_charges = cls.CHARGES
                cls.charge_time = pick(cls.RECAST, refine)
                cls.recast = CHARGE_RECAST
            else:
                cls.recast = pick(cls.RECAST, refine)
        cls.duration = pick(cls.DURATION, refine)
        if cls.HITS:
            cls.attacks = tuple(hit.attack(refine) for hit in cls.HITS)
        # 表を段ごとに分けておく（攻撃のたびに判定しない）
        cls._passive_raw = tuple(
            (t, pick(v, refine)) for t, v in cls.PASSIVE if is_raw_target(t)
        )
        cls._passive_final = tuple(
            (t, pick(v, refine)) for t, v in cls.PASSIVE if not is_raw_target(t)
        )
        cls._active_raw = tuple(
            (t, pick(v, refine)) for t, v in cls.ACTIVE if is_raw_target(t)
        )
        cls._active_final = tuple(
            (t, pick(v, refine)) for t, v in cls.ACTIVE if not is_raw_target(t)
        )
        # イマジンごとのバフの型（凸違いのサブクラスは元のクラスのものを使う）
        if "Buff" not in cls.__dict__ and getattr(cls, "Buff", None) in (None, ImagineBuff):
            cls.Buff = type(f"{cls.__name__}Buff", (ImagineBuff,), {
                "owner": cls, "__module__": cls.__module__,
                "__qualname__": f"{cls.__qualname__}.Buff",
            })
        elif "Buff" in cls.__dict__ and cls.Buff.owner is None:
            cls.Buff.owner = cls

    Buff = ImagineBuff

    def value(self, values):
        """凸ごとの値から、このイマジンの凸の値を取る。"""
        return pick(values, self.refine)

    # ---- パッシブ ----
    constant_raw = True

    def modify_raw(self, context):
        for target, amount in self._passive_raw:
            add_stat(context, target, amount)

    def modify_final(self, context):
        for target, amount in self._passive_final:
            add_stat(context, target, amount)
        self.passive_final(context)

    def passive_final(self, context):
        """表で書けないパッシブ（変換後の段）。"""

    # ---- アクティブ ----
    def apply_active(self, context, buff, raw):
        table = self._active_raw if raw else self._active_final
        for target, amount in table:
            add_stat(context, target, amount * buff.strength)
        if raw:
            self.active_raw(context, buff)
        else:
            self.active_final(context, buff)

    def active_raw(self, context, buff):
        """表で書けないアクティブの効果（生ステータスの段）。"""

    def active_final(self, context, buff):
        """表で書けないアクティブの効果（変換後の段）。"""

    def on_use(self, simulator):
        if not self.duration:
            return
        # アクティブのバフは押してから `Season.imagine_buff_delay` 秒後に付く（S4 は0.54秒。S3 は押した時点）
        season = getattr(simulator.character.job, "season", None)
        delay = getattr(season, "imagine_buff_delay", 0.0)
        if not delay:
            receive_active(simulator, self)
            return

        def apply(simulator):
            receive_active(simulator, self)
            return False   # 1回だけ
        simulator.schedule_periodic(delay, apply, delay=delay)

    def active_buff(self, battle_state):
        """有効なアクティブのバフ（`ActiveModifier`）。無ければ None。

        味方から受けた弱い分（`ImagineBuff.party_share`）は数えない——自分で使えば強い効果に
        付け直せるので、ローテーションの「切れたイマジンを入れ直す」はそれを切れているとみなす。
        """
        for active in battle_state.active_modifiers:
            if isinstance(active.modifier, type(self).Buff) and not active.modifier.party_share:
                return active
        return None

    def effect_active(self, battle_state):
        """アクティブの効果が続いているか（ローテーションの「切れたイマジンを入れ直す」が見る）。"""
        return self.active_buff(battle_state) is not None

    # ---- 共通の小物 ----
    def state_key(self, suffix):
        """BattleState に持たせる状態の名前（イマジンごと）。"""
        return f"_imagine_{self.name}_{suffix}"

    def ready(self, battle_state, suffix, seconds):
        """内部クールダウン。発動できれば次の時刻を進めて True。"""
        return cooldown(battle_state, self.state_key(suffix)).trigger(battle_state.time, seconds)

    def proc(self, simulator, suffix, ratio, **kwargs):
        """このイマジンの追加の攻撃を撃つ（名前は `<イマジン>_<suffix>`）。"""
        skill = ImagineProc(f"{self.name}_{suffix}", ratio, source=self.name, **kwargs)
        simulator.trigger_skill(skill)
        return skill

    def reduce_recast(self, simulator, seconds, skill=None):
        """リキャストを基準時間で seconds 秒短縮する（既定は自分）。"""
        target = skill if skill is not None else self
        simulator.state.recasts.reduce(target, seconds, simulator.state.time)

    def extend_buff(self, simulator, active, seconds):
        """有効なバフの効果時間を seconds 秒延ばす（状態はバフのインスタンスごと引き継ぐ）。"""
        remaining = active.expire_time - simulator.state.time
        simulator.buff_manager.refresh(active.modifier, remaining + seconds)


def receive_active(simulator, imagine, strength=1.0):
    """イマジンのアクティブの効果を受ける（自分が使ったときも、味方が使ったときも）。

    `PARTY_LOCKOUT` を持つイマジンは、受けてからその秒数のあいだ同じイマジンの効果を受けない
    （凸違いも同じイマジン）。受けられたら True。
    """
    if imagine.PARTY_LOCKOUT:
        until = state_of(simulator.state, f"_imagine_{imagine.name}_lockout", lambda: [float("-inf")])
        if simulator.state.time < until[0] - 1e-9:
            return False
        until[0] = simulator.state.time + imagine.PARTY_LOCKOUT
    simulator.buff_manager.refresh(type(imagine).Buff(imagine, strength), imagine.duration)
    return True


def receive_party_share(simulator, imagine, strength, duration=None):
    """味方が使ったイマジンの「周囲の味方」の分（自身の値の `strength` 倍。1未満）を受ける。

    同じイマジンの効果は重ならない（【スタック不可】）ので、自分の（強い）効果が付いている間は
    付け直さず、それが切れた時点から残りの時間だけ付ける。自分で使えば `refresh` で強い効果に
    付け直される（味方の分の残りは消える）。
    """
    duration = imagine.duration if duration is None else duration
    if duration <= 1e-9:
        return
    own = imagine.active_buff(simulator.state)
    if own is None:
        simulator.buff_manager.refresh(type(imagine).Buff(imagine, strength, party_share=True), duration)
        return
    wait = own.expire_time - simulator.state.time
    if wait >= duration - 1e-9:
        return
    until = simulator.state.time + duration

    def later(sim):
        if sim.battle_ongoing():
            receive_party_share(sim, imagine, strength, until - sim.state.time)
        return False

    simulator.schedule_periodic(wait, later, delay=wait)


def equipped_imagines(character):
    """装備しているイマジン（共鳴スキル）。"""
    return [s for s in (character.skills or ()) if isinstance(s, Imagine)]
