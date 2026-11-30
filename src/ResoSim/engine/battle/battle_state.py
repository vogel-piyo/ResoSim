from dataclasses import dataclass, field

from engine.battle.active_modifier import ActiveModifier
from engine.battle.activity import Activity
from engine.battle.recast_manager import RecastManager
from engine.battle.resource_manager import ResourceManager
from engine.battle.target import TargetState

@dataclass
class BattleState:
    """戦闘状態"""
    time: float = 0
    active_modifiers: list[ActiveModifier] = field(default_factory=list)
    recasts: RecastManager = field(default_factory=RecastManager)
    resources: ResourceManager = field(default_factory=ResourceManager)

    # 実行中の発動/詠唱/発動の継続。None なら何もしていない
    activity: Activity | None = None
    # この時刻まで他の操作は禁止（発動中/詠唱中のブロック）
    busy_until: float = 0
    # 最後にプレイヤーが押して出たスキル（使用が受理されたもの。発動効果＝free は含まない）。
    # 「連続で使ったときだけ段が進む」（ブレイズスイング）のように、直前の手を見る効果が読む。
    # 押して出す派生スキル（trigger_skill で撃つクリムゾンインパクトなど）は撃つ側が書く
    last_pressed: object = None

    # 有効なバフの並び（active_modifiers）が変わるたびに1つ進む番号。
    # リキャスト速度はバフの増減でしか変わらない前提なので、同じ番号の間は
    # 求めたリキャスト速度を使い回せる（TimingCalculator.recast_speed）。
    # リキャスト速度を変えないと宣言したバフ（Modifier.affects_recast_speed）の増減では進まない。
    modifier_version: int = 0

    # 攻撃する対象のHP。None なら対象のモデル無し（対象のHPを見る効果は
    # 条件が常に最大で成立しているものとして振る舞う）。Simulator が入れる。
    target: TargetState | None = None

    # 最初のヒットの時刻（まだ無ければ None）。`SimulationResult.first_hit_time` と同じ値で、
    # 「戦闘開始から」を最初のヒットから数える効果（累功の刻傷）が読む。AttackResolver が入れる
    first_hit_time: float | None = None

    def advance(self, dt):
        self.time += dt

    def snapshot(self):
        return {
            "time": self.time,
            "active_modifiers": [
                {
                    "modifier": getattr(active.modifier, "name", None) or type(active.modifier).__name__,
                    "expire_time": active.expire_time,
                }
                for active in self.active_modifiers
            ],
            "recasts": self.recasts.snapshot(self.time),
            "resources": self.resources.snapshot(),
            "activity": self.describe_activity(),
            "busy_until": self.busy_until,
            "target": self.describe_target(),
        }

    def describe_target(self):
        target = self.target
        if target is None:
            return None
        return {"hp": target.hp, "max_hp": target.max_hp, "ratio": target.ratio}

    def describe_activity(self):
        activity = self.activity
        if activity is None:
            return None
        return {
            "skill": getattr(activity.skill, "name", None) or type(activity.skill).__name__,
            "kind": activity.kind.value,
            "end_time": activity.end_time,
        }

    @classmethod
    def from_character(cls, character):
        # model.damage_context が BattleState を import するので、モジュール先頭では
        # 循環する。ステータスの算出は戦闘開始時の1回だけなのでここで import する。
        from engine.stat_calculator import StatCalculator
        from model.damage_context import NO_SKILL, DamageContext

        state = cls()

        # 最大HP はステータスから決まるので、戦闘開始時に一度だけ算出する。
        # skill/attack の無い空コンテキストは TimingCalculator.final_stat と同じ手口。
        # この時点で active_modifiers は空なので、因子/アビリティ/モジュール/
        # 所持スキルのパッシブ（→ WorkingStat.hp_up）だけが乗る。
        final = StatCalculator().build(
            DamageContext(
                battle_state=state,
                character=character,
                skill=NO_SKILL,
                attack=None,
            )
        )

        for definition in character.job.resources:
            # 「上限+X」（アビリティ等）は resolved_maximum の外で足す。
            # HP と同じく戦闘開始時の1度きりで、以後の変動には追従しない。
            atk = final.atk if character.job.damage_type == "physical" else final.atk_magic
            state.resources.add(
                definition.name,
                definition.resolved_maximum(final.hp, atk)
                + definition.maximum_bonus(final),
                definition.initial,
            )
        return state
