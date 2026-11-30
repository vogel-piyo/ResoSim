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

from game_data.battle_helpers import equipped_skill, target_state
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
# S4 のレイド装備のセット効果（maxroll の S4 の炎舞ガイド。グローバル版の英語の説明。仮）
#
# 2部位: Wildfire Dance（迷狂炎舞＝バーニングラッシュ）と Great Crimson Lotus（大紅蓮丸＝フレイムスピン）が防御30%無視。
# 4部位: Bloodboil（熱き戦意）の発動時に Endless Hellfire（無盡之炎魔＝イグニッション）の効果時間を 5秒×(1+ファスト%) 延長。
#        イグニッションがリキャスト中なら代わりにリキャストを短縮する。
# 双炎型の効果は双炎型のジョブが無いので入れていない。
# ---------------------------------------------------------------------------

class S4CrimsonTwoPiece(Modifier):
    """S4 レイド・炎舞2部位: バーニングラッシュとフレイムスピンの防御力無視+30%。"""

    TARGET_SKILLS = ("burning_rush", "flame_spin")
    DEFENSE_IGNORE = 0.30

    def modify_final(self, context):
        if context.skill.name not in self.TARGET_SKILLS:
            return
        context.final_stat.defense_ignore += self.DEFENSE_IGNORE


class S4CrimsonFourPiece(Modifier):
    """S4 レイド・炎舞4部位: 熱き戦意に入ったとき、イグニッションのバフが付いていればその効果時間を
    5秒×(1+ファスト%) 延ばし、付いていなければイグニッションのリキャストを同じ秒数だけ縮める。

    **仮**: 「リキャスト中なら」は「バフが付いていない（＝リキャストだけが残っている）とき」と読んだ
    （バフが付いている間もリキャストは進んでいるので、両方が成り立つときは延長とした）。リキャストの短縮は
    基準時間の秒（`RecastManager.reduce`）。ファスト% は熱き戦意に入った時点の値（スキルに依らない
    `FinalStat.fast`）。熱き戦意に入った合図は `on_crimson_boiling(simulator)`（`job_passives/twin_striker_crimson.py` の
    `start_boiling` が呼ぶ）。
    """

    TARGET_SKILL = "ignition"
    BUFF_QUALNAME = "Ignition.Buff"      # equipment から skills を import しないよう型の名前で探す
    SECONDS = 5.0

    def on_crimson_boiling(self, simulator):
        character = simulator.character
        ignition = equipped_skill(character, self.TARGET_SKILL)
        if ignition is None:
            return
        seconds = self.SECONDS * (1 + simulator.final_stat().fast)
        state = simulator.state
        for active in state.active_modifiers:
            if type(active.modifier).__qualname__ == self.BUFF_QUALNAME:
                remaining = active.expire_time - state.time
                # 同じインスタンスで付け直す（火焔奥義の延長の数がバフのインスタンスにある）
                simulator.buff_manager.refresh(active.modifier, remaining + seconds)
                return
        state.recasts.reduce(ignition, seconds, state.time)


# ---------------------------------------------------------------------------
# カタログ
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SetBonus:
    """「そのシリーズを `pieces` 部位以上着けていれば `modifier` が働く」1件。"""

    pieces: int
    modifier: Modifier


@dataclass(frozen=True)
class EquipmentSeries:
    """装備のシリーズ。`kind` はこのシリーズが乗る種別の名前。"""

    name: str
    display_name: str
    kind: str
    bonuses: tuple[SetBonus, ...] = ()
    # このシリーズが付く装備のシーズン（`tables.LevelValues.season`）。S3 の幻夢・虚蝕は S4 のレベルの装備に付かない
    season: str = "s3"

    def active_bonuses(self, count):
        """`count` 部位着けているときに働く Modifier を返す。"""
        return tuple(b.modifier for b in self.bonuses if count >= b.pieces)


GENMU = EquipmentSeries(
    name="genmu",
    display_name="幻夢",
    kind="kyomou",
    bonuses=(
        SetBonus(2, GenmuTwoPiece()),
        SetBonus(4, GenmuFourPiece()),
    ),
)

KYOSHOKU = EquipmentSeries(
    name="kyoshoku",
    display_name="虚蝕",
    kind="kyomou",
    bonuses=(
        SetBonus(2, KyoshokuTwoPiece()),
        SetBonus(4, KyoshokuFourPiece()),
    ),
)


# S4 のレイド防具（種別 `kyomou` の S4 のレベル 350/370）のシリーズ。ゲームでの名前は未確認なので仮の名前
S4_RAID = EquipmentSeries(
    name="s4_raid",
    display_name="S4 レイド（仮称）",
    kind="kyomou",
    bonuses=(
        SetBonus(2, S4CrimsonTwoPiece()),
        SetBonus(4, S4CrimsonFourPiece()),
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
