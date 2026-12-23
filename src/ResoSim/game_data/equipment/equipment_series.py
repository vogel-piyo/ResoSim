"""装備のシリーズと、そのセット効果。

同じ種別（`EquipmentKind`）の中でも、着けている**シリーズ**が何部位揃っているかで
追加の効果が付く。虚妄（`kyomou`）には「幻夢」と「虚蝕」の2シリーズがあり、
部位・レベル・段構成・数値はどちらも同じでシリーズだけが違う。そのためシリーズは
種別を分けるのではなく `Equipment.series`（サブステータスと同じ「選択」）が持つ。

セット効果は「スキルXのダメージ+Y%」のような**条件付き**の効果なので、装備の数値集約
（`EquipmentSet.contributions`＝純粋な足し算）には混ぜられない。`Modifier` として
`gather_modifiers` に流す（`CharacterBuilder.build` が `EquipmentSet.set_modifiers()` を
1度だけ評価して `Character.equipment_modifiers` へ入れる）。

発動元のスキルは**名前の文字列**で見る。`equipment` から `skills` を import すると
依存の向きが増えるためで、アビリティ側（`abilities/twin_striker_crimson.py` の
`TARGET_SKILL`）と同じ書き方。`context.skill` が `NO_SKILL` のときは `name` が None なので
どの効果も発動しない（＝戦闘開始時の最大HP算出には影響しない）。

**未確定の数値には `# 仮` を付けてある。**
"""

from dataclasses import dataclass

from game_data.battle_helpers import (
    add_stacks, equipped_skill, formless_rank_ever_gained, state_of, target_state,
)
from model.modifier import Modifier


# ---------------------------------------------------------------------------
# セット効果（幻夢）
# ---------------------------------------------------------------------------

class GenmuTwoPiece(Modifier):
    """幻夢2部位：バーニングクロスの最終ダメージが対象の失ったHPに応じて強化される。
    対象のHPが30%未満だった場合は、最終ダメージが最大の300%になる。

    失ったHPの割合に**比例**して 0% → +300% と伸び、失ったHPが70%（残りHPが30%）で
    頭打ちになる。測定対象の最大HP（1,775,030）をゲームで実測したあと、新品の対象への
    バーニングクロス2ヒット目の実測4件から求めた傾きが 4.286（= 3.00 ÷ 0.70）で、
    効果文の「残りHP30%未満で最大」と**ちょうど一致する**（＝比例の直線が頭打ちの点に
    そのまま届く）。傾きと閾値が独立に合うので、比例という形はかなり確からしい。

    ただし**残りHP 70%〜30% の間はまだ1点も測っていない**（実測は削り幅の小さい4件と、
    頭打ち側の残り10%だけ）。途中で立ち上がる形でも同じ4件を通せるので、形の確定には
    中間の残りHPでの測定が要る。
    最終ダメージは他の全ての倍率の後に掛かる区分で、アビリティの最終ダメージ
    （炎舞連撃など。final_dmg_bonus）とは**別枠で掛け算**される（equipment_final_dmg_bonus）。

    対象のモデル（BattleState.target）が無いときは最大の +300% とする。
    """

    TARGET_SKILL = "burning_cross"
    MAX_FINAL_DMG_BONUS = 3.00
    # 残りHPがこの割合を下回ると最大になる
    MAX_BELOW_HP_RATIO = 0.30

    def modify_final(self, context):
        if context.skill.name != self.TARGET_SKILL:
            return
        context.final_stat.equipment_final_dmg_bonus += self.bonus(context.battle_state)

    def bonus(self, battle_state):
        target = target_state(battle_state)
        if target is None:
            return self.MAX_FINAL_DMG_BONUS
        full_at = 1.0 - self.MAX_BELOW_HP_RATIO
        return self.MAX_FINAL_DMG_BONUS * min(target.lost_ratio / full_at, 1.0)


class GenmuFourPiece(Modifier):
    """幻夢4部位：フレイムスピンの物理防御無視+55%。"""

    TARGET_SKILL = "flame_spin"
    DEFENSE_IGNORE = 0.55       # 仮（出典が「+55」で単位が確定していない）

    def modify_final(self, context):
        if context.skill.name != self.TARGET_SKILL:
            return
        context.final_stat.defense_ignore += self.DEFENSE_IGNORE


# ---------------------------------------------------------------------------
# セット効果（虚蝕）
# ---------------------------------------------------------------------------

class KyoshokuTwoPiece(Modifier):
    """虚蝕2部位：ラーヴァインパクト／クリムゾンインパクト／バーニングクロスのダメージ+25%。"""

    # 炎舞エリアのダメージも発生元スキルの一部として扱う
    # （game_data/skills/twin_striker_crimson.py の FlameArea 参照）。
    TARGET_SKILLS = ("lava_impact", "crimson_impact", "burning_cross", "flame_area")
    DAMAGE_UP = 0.25

    def modify_final(self, context):
        if context.skill.name not in self.TARGET_SKILLS:
            return
        context.final_stat.skill_dmg_bonus += self.DAMAGE_UP


class KyoshokuFourPiece(Modifier):
    """虚蝕4部位：バーニングラッシュが会心のとき物理防御無視+42%。

    `defense_ignore_crit` は会心の一撃のときだけ無視率へ加算される分で、
    アビリティ「炎舞破甲」（会心時の物理防御無視+22%）と**加算**される。
    """

    TARGET_SKILL = "burning_rush"
    DEFENSE_IGNORE_CRIT = 0.42

    def modify_final(self, context):
        if context.skill.name != self.TARGET_SKILL:
            return
        context.final_stat.defense_ignore_crit += self.DEFENSE_IGNORE_CRIT


# ---------------------------------------------------------------------------
# S4 のレイド装備のセット効果（日本版のゲーム内の説明）
#
# 2部位: Wildfire Dance（迷狂炎舞＝バーニングラッシュ）と Great Crimson Lotus（大紅蓮丸＝フレイムスピン）が防御30%無視。
# 4部位: Bloodboil（熱き戦意）の発動時に Endless Hellfire（無盡之炎魔＝イグニッション）の効果時間を 5秒×(1+ファスト%) 延長。
#        イグニッションがリキャスト中なら代わりにリキャストを短縮する。
# 双炎型の効果は下の「双炎型のセット効果」。
# ---------------------------------------------------------------------------

class S4CrimsonTwoPiece(Modifier):
    """S4 レイド・炎舞2部位: バーニングラッシュ（最後の一撃を含む）とフレイムスピンの防御力無視+30%。"""

    TARGET_SKILLS = ("burning_rush", "final_strike", "flame_spin")
    DEFENSE_IGNORE = 0.30

    def modify_final(self, context):
        if context.skill.name not in self.TARGET_SKILLS:
            return
        context.final_stat.defense_ignore += self.DEFENSE_IGNORE


class _BoilingIgnition:
    def __init__(self):
        self.boiling = False            # いま熱き戦意か
        self.used_in_boiling = False    # 直前のイグニッションを熱き戦意の間に使ったか


class S4CrimsonFourPiece(Modifier):
    """S4 レイド・炎舞4部位: 熱き戦意に入るとイグニッションの効果時間が 5秒×(1+ファスト%) 延びる（熱き戦意の間に
    使ったイグニッションも）。熱き戦意が終わると、イグニッションのリキャストを同じ秒数だけ縮める。

    **仮**: 1回のイグニッションが延びるのは熱き戦意1回につき1度。使ってからバフが付くまでの間に熱き戦意へ入った・
    終わったときも延びる。リキャストの短縮は基準時間の秒（`RecastManager.reduce`）。ファスト% は延びる・縮む時点の値
    （スキルに依らない `FinalStat.fast`）。合図は、熱き戦意の始まりと終わり（`job_passives/twin_striker_crimson.py` の
    `start_boiling`）と、イグニッションを使ったとき・バフが付いたとき（`skills/twin_striker_crimson.py` の `Ignition`）。
    """

    TARGET_SKILL = "ignition"
    BUFF_QUALNAME = "Ignition.Buff"      # equipment から skills を import しないよう型の名前で探す
    SECONDS = 5.0

    @staticmethod
    def _state(battle_state):
        return state_of(battle_state, "_s4_crimson_four_piece", _BoilingIgnition)

    def _seconds(self, simulator):
        return self.SECONDS * (1 + simulator.final_stat().fast)

    def _extend(self, simulator):
        state = simulator.state
        for active in state.active_modifiers:
            if type(active.modifier).__qualname__ == self.BUFF_QUALNAME:
                remaining = active.expire_time - state.time
                # 同じインスタンスで付け直す（火焔奥義の延長の数がバフのインスタンスにある）
                simulator.buff_manager.refresh(active.modifier, remaining + self._seconds(simulator))
                return

    def on_crimson_boiling(self, simulator):
        self._state(simulator.state).boiling = True
        self._extend(simulator)

    def on_ignition_use(self, simulator):
        state = self._state(simulator.state)
        state.used_in_boiling = state.boiling

    def on_ignition_buff(self, simulator):
        state = self._state(simulator.state)
        if state.boiling or state.used_in_boiling:
            self._extend(simulator)

    def on_crimson_boiling_end(self, simulator):
        self._state(simulator.state).boiling = False
        ignition = equipped_skill(simulator.character, self.TARGET_SKILL)
        if ignition is not None:
            simulator.state.recasts.reduce(ignition, self._seconds(simulator), simulator.state.time)


# ---------------------------------------------------------------------------
# 双炎型のセット効果
#
# S3（幻夢・虚蝕）: maxroll の S3 の双炎型ガイドとゲーム内の表示。幻夢の2/4部位はアクススパイラルの2つ（ゲーム内で確認）、
# 虚蝕の2/4部位は双炎ランクで火属性攻撃力。過去のシーズンのレイド装備なので S4 でも働く（炎舞の幻夢・虚蝕と同じ扱い）。
# S4（`s4_raid`）: maxroll の S4 の双炎型ガイド（日本版のゲーム内の説明とも一致）。
# セット効果は型ごとに違うので、`SetBonus.job` でその型のジョブにだけ働かせる（炎舞の効果は双炎型で働かない）。
# ---------------------------------------------------------------------------

CRIMSON_JOB_ID = "twin_striker_crimson"
FORMLESS_JOB_ID = "twin_striker_formless"


def _formless_rank(battle_state):
    # equipment から job_passives を import しないよう、双炎ランクのバフを型の名前で探す
    for active in battle_state.active_modifiers:
        if type(active.modifier).__name__ == "FormlessRankBuff":
            return active.modifier.rank
    return 0


def _gear_buff(battle_state):
    # equipment から skills を import しないよう、バーニングギアのバフを型の名前で探す
    for active in battle_state.active_modifiers:
        if type(active.modifier).__qualname__ == "BurningGear.Buff":
            return active
    return None


class FormlessKyoshokuTwoPiece(Modifier):
    """双炎型・虚蝕2部位: 双炎ランクの効果中、筋力32につき火属性攻撃力+1。

    **ゲームでは一度ランクを獲得すると、ランクが消えた後も戦闘中ずっと残る**（S3 の実測: 筋力6000で
    火属性攻撃力 25 → 212 のまま。実際の挙動に合わせた）。

    筋力は「筋力+X%」を掛けた後の値。火属性攻撃力は変換後の値へ足すので、火属性攻撃力+% を掛けてから足す。
    """

    affects_recast_speed = False
    STRENGTH_PER_FIRE_ATK = 32

    def modify_final(self, context):
        if not formless_rank_ever_gained(context.battle_state):
            return
        s = context.working_stat
        strength = s.strength * (1 + s.strength_up + s.main_stat_up)
        bonus = (strength // self.STRENGTH_PER_FIRE_ATK) * (1 + s.atk_fire_element_up)
        context.final_stat.atk_fire_element += bonus


class FormlessKyoshokuFourPiece(Modifier):
    """双炎型・虚蝕4部位: 双炎ランク1段階につき火属性攻撃力+10%（そのときのランクの段数で。仮）。"""

    FIRE_ATK_UP_PER_RANK = 0.10

    def modify_raw(self, context):
        context.working_stat.atk_fire_element_up += (
            self.FIRE_ATK_UP_PER_RANK * _formless_rank(context.battle_state)
        )


class FormlessGenmuTwoPiece(Modifier):
    """双炎型・幻夢2部位: アクススパイラルでダメージを与えると、10秒間ラースアクスのダメージ+7%（3スタックまで）。

    タイマーはスタック全体で1つで、付くたびに（上限でも）10秒へ戻る（ゲームの仕様）。「ダメージ+7%」は `skill_dmg_bonus`。
    """

    DURATION = 10
    MAX_STACKS = 3
    DAMAGE_UP = 0.07

    class Stack(Modifier):
        affects_recast_speed = False

        def __init__(self, stacks=1):
            self.stacks = stacks

        def modify_active_final(self, context):
            name = context.skill.name or ""
            if name == "wrath_axe" or name.startswith("wrath_axe_"):
                context.final_stat.skill_dmg_bonus += FormlessGenmuTwoPiece.DAMAGE_UP * self.stacks

    def on_hit(self, context, result, simulator):
        if context.skill.name != "axe_spiral":
            return
        add_stacks(simulator, self.Stack, self.Stack, 1, self.MAX_STACKS, self.DURATION)


class FormlessGenmuFourPiece(Modifier):
    """双炎型・幻夢4部位: アクススパイラルがダメージを与えてから15秒間、イラプションのダメージ+13%。

    重ならず付け直す（`refresh`）。「ダメージ+13%」は `skill_dmg_bonus`。
    """

    DURATION = 15
    DAMAGE_UP = 0.13

    class Buff(Modifier):
        affects_recast_speed = False

        def modify_active_final(self, context):
            if context.skill.name == "eruption":
                context.final_stat.skill_dmg_bonus += FormlessGenmuFourPiece.DAMAGE_UP

    def on_hit(self, context, result, simulator):
        if context.skill.name != "axe_spiral":
            return
        simulator.buff_manager.refresh(self.Buff(), self.DURATION)


class S4FormlessTwoPiece(Modifier):
    """S4 レイド・双炎型2部位: 究極スキルを使うと、直ちに双炎ランクSになり、15秒間攻撃力+12%。

    **仮**: ランクSにするのは双炎型の常在機構（`FormlessRank.grant_rank_s`）で、獲得1回と数える。
    「攻撃力+12%」は攻撃力+%（`atk_up`）。重ならず付け直す。
    """

    DURATION = 15

    class Buff(Modifier):
        ATK_UP = 0.12

        def modify_active_raw(self, context):
            context.working_stat.atk_up += self.ATK_UP

    def on_cast(self, skill, simulator):
        if skill.skill_type != "ultimate":
            return
        for passive in simulator.character.job.passives:
            grant = getattr(passive, "grant_rank_s", None)
            if grant is not None:
                grant(simulator)
        simulator.buff_manager.refresh(self.Buff(), self.DURATION)


class _GearCut:
    def __init__(self):
        self.pending = 0.0
        self.waiting = False


class S4FormlessFourPiece(Modifier):
    """S4 レイド・双炎型4部位: バーニングギアの効果中、双炎ランクを1つ獲得するごとにバーニングギアのリキャスト-1.5秒
    （最大10秒）。短縮はバーニングギアの効果が終わった後に適用する。

    **仮**: 最大10秒は1回の効果ごと（バーニングギアを使うと数え直す）。短縮は基準時間の秒（`RecastManager.reduce`）。
    効果の終わりは、効果が切れた後の最初の確認（効果の期限の直後、延長されていれば0.1秒ごと）で見る。
    """

    TARGET_SKILL = "burning_gear"
    STEP = 1.5
    MAX_CUT = 10.0
    POLL = 0.1

    @staticmethod
    def _state(battle_state):
        return state_of(battle_state, "_s4_formless_four_piece", _GearCut)

    def on_cast(self, skill, simulator):
        if skill.name == self.TARGET_SKILL:
            state = self._state(simulator.state)
            if not state.waiting:
                state.pending = 0.0

    def on_formless_rank_gain(self, rank, simulator):
        battle_state = simulator.state
        active = _gear_buff(battle_state)
        if active is None:
            return
        state = self._state(battle_state)
        state.pending = min(self.MAX_CUT, state.pending + self.STEP)
        if state.waiting:
            return
        state.waiting = True

        def apply(sim):
            if _gear_buff(sim.state) is not None:
                return True                   # まだ効果中（延長された）
            gear = equipped_skill(sim.character, self.TARGET_SKILL)
            if gear is not None and state.pending > 0:
                sim.state.recasts.reduce(gear, state.pending, sim.state.time)
            state.pending = 0.0
            state.waiting = False
            return False

        simulator.schedule_periodic(
            self.POLL, apply, delay=max(active.expire_time - battle_state.time, 0.0) + 1e-6,
        )


# ---------------------------------------------------------------------------
# カタログ
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SetBonus:
    """「そのシリーズを `pieces` 部位以上着けていれば `modifier` が働く」1件。

    `job` はその効果が働くジョブ（型）の id（None ならどのジョブでも）。セット効果は型ごとに違う。
    """

    pieces: int
    modifier: Modifier
    job: str | None = None


@dataclass(frozen=True)
class EquipmentSeries:
    """装備のシリーズ。`kind` はこのシリーズが乗る種別の名前。"""

    name: str
    display_name: str
    kind: str
    bonuses: tuple[SetBonus, ...] = ()
    # このシリーズが付く装備のシーズン（`tables.LevelValues.season`）。S3 の幻夢・虚蝕は S4 のレベルの装備に付かない
    season: str = "s3"

    def active_bonuses(self, count, job_id=None):
        """`count` 部位着けているときに働く Modifier を返す。

        `job_id` を渡すと、そのジョブで働くもの（`SetBonus.job` が None か同じ）だけ。省略するとすべて。
        """
        return tuple(
            b.modifier for b in self.bonuses
            if count >= b.pieces and (job_id is None or b.job is None or b.job == job_id)
        )


GENMU = EquipmentSeries(
    name="genmu",
    display_name="幻夢",
    kind="kyomou",
    bonuses=(
        SetBonus(2, GenmuTwoPiece(), CRIMSON_JOB_ID),
        SetBonus(4, GenmuFourPiece(), CRIMSON_JOB_ID),
        SetBonus(2, FormlessGenmuTwoPiece(), FORMLESS_JOB_ID),
        SetBonus(4, FormlessGenmuFourPiece(), FORMLESS_JOB_ID),
    ),
)

KYOSHOKU = EquipmentSeries(
    name="kyoshoku",
    display_name="虚蝕",
    kind="kyomou",
    bonuses=(
        SetBonus(2, KyoshokuTwoPiece(), CRIMSON_JOB_ID),
        SetBonus(4, KyoshokuFourPiece(), CRIMSON_JOB_ID),
        SetBonus(2, FormlessKyoshokuTwoPiece(), FORMLESS_JOB_ID),
        SetBonus(4, FormlessKyoshokuFourPiece(), FORMLESS_JOB_ID),
    ),
)


# S4 のレイド防具（種別 `kyomou` の S4 のレベル 350/370）のシリーズ。ゲームでの名前は未確認なので仮の名前
S4_RAID = EquipmentSeries(
    name="s4_raid",
    display_name="S4 レイド（仮称）",
    kind="kyomou",
    bonuses=(
        SetBonus(2, S4CrimsonTwoPiece(), CRIMSON_JOB_ID),
        SetBonus(4, S4CrimsonFourPiece(), CRIMSON_JOB_ID),
        SetBonus(2, S4FormlessTwoPiece(), FORMLESS_JOB_ID),
        SetBonus(4, S4FormlessFourPiece(), FORMLESS_JOB_ID),
    ),
    season="s4",
)


# シリーズの一覧（最適化がシリーズを探索するときの列挙口）
EQUIPMENT_SERIES = (GENMU, KYOSHOKU, S4_RAID)


def equipment_series(spec):
    """名前（str）/ EquipmentSeries インスタンスのどちらでも受け取る。"""
    if isinstance(spec, EquipmentSeries):
        return spec
    for candidate in EQUIPMENT_SERIES:
        if candidate.name == spec:
            return candidate
    raise ValueError(
        f"Unknown equipment series: {spec!r}. "
        f"available: {sorted(s.name for s in EQUIPMENT_SERIES)}"
    )


def allowed_series(kind, level=None):
    """その種別が取りうるシリーズ（最適化の探索空間）。

    `level` を渡すと、そのレベルの装備に付くものだけ（シリーズの `season` と装備のレベルのシーズンが同じもの。
    幻夢・虚蝕は S3 のレベル、S4 のレイドのシリーズは S4 のレベルの装備にだけ付く）。
    """
    candidates = tuple(s for s in EQUIPMENT_SERIES if s.kind == kind.name)
    if level is None:
        return candidates
    from game_data.equipment import tables

    season = tables.level_values(kind, level).season
    return tuple(s for s in candidates if s.season == season)
