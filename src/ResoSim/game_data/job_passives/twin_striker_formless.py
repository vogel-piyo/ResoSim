"""双炎型（Twin Striker Formless）の常在機構。

- `TwinStrikerFormlessPassive` … 共通アビリティ前半（`TwinStrikerCommonPassive`）＋
  「紅蓮」の双炎型の分（炎魂が最大なら攻撃力+8%）
- `FormlessRank` … アビリティ「双炎型」（型を選べば必ず取るので Job.passives に置く）:
  双炎ランクとイラプション

**双炎ランク**（VIP Wiki・maxroll）: 異なる特殊攻撃・マスタリースキルを発動するとEからSまで上がる（全6段階）。
最後の更新から10秒経つとすべて消える（ゲーム内で確認）。1段階ごとにツインラッシュ・ラースアクス・アクススパイラルのリキャスト加速+2%。
仮に決めたこと:

- 「異なる」は**直前に発動した特殊攻撃/マスタリースキルと違う**こと。ラースアクスの2〜4段目は
  ラースアクスと同じスキルとして数える（段ごとに名前が違うので、そのままだと続けて押すだけで3段上がる）
- **クリムゾンブロウ（1段目・2段目）はスパイラルブロウと同じスキルとして数える**（派生してボタンが入れ替わるだけ。`rank_skill_name`）。
  スパイラルブロウ→クリムゾンブロウ、クリムゾンブロウ→スパイラルブロウでは獲得しない。S4双炎型の3分間の実測2つで、
  バーニングギア以外のクリムゾンブロウへの派生（Soaring Flame）39回の間の獲得の数が、この形でちょうど6回にそろう
  （最後の1回だけ5回。戦闘の終わりの記録が欠けたと見ている）。クリムゾンブロウを別のスキルと数えると6〜8回にばらつく。
  そろうのは、ヒットの無いアクススパイラル（1ヒット目より前にほかのスキルで中止したもの。`AxeSpiral.cancelable_by`）の使用も
  獲得と数えたとき（ゲーム内で確認。数えないと3〜6回）
- 公式の紹介の「段階数に応じて攻撃が加速し」の攻撃速度は、実測では上がらなかった（入れていない）
  （maxroll の説明にはリキャスト加速しか無い）
- 「獲得」（炎輪回帰・クリムゾンブロウの派生・燃焼加速が数える）は、Sに達した後の発動（期限の更新）も1回と数える（実測）
- ゲーム内の説明は「持続する8秒間」だが、実測では最後の更新から10秒で消えた（10秒にしてある）

**イラプション**（maxroll の Formless Flame Slash）: 段ごとの確率は炎舞と同じ 20/10/5%、
倍率は「発動元スキル倍率×(30%＋器用さ%)」。**発動元の固定値はそのまま乗る**（「30%＋器用さ%」を掛けない）——
S4 の炎舞のイラプション［炎舞］の実測で固定値が縮まずに乗っていたのに合わせた（双炎型では未確認。仮。S3 では掛けていた）。
**発動元はアビリティで決まる**（`ERUPTION_SOURCES`。［破攻］で通常攻撃・スパイラルブロウ・クリムゾンブロウ、
［極意］でラースアクス・ツインラッシュ・アクススパイラル）。アビリティが無ければ出ない（仮）。
幸運の一撃は「イラプション・破」で出るようになる（maxroll）。ランクで確率が変わるかは分からない。
抽選は発動元のヒットごと（ラースアクスも段の2ヒットともそれぞれ抽選する）。S4 の双炎型の3分間の実測2つ（敵に付く記録が
発動元のアビリティごとにイラプションを分けている）から: 特異点X1（ラースアクスの確率2倍）の測定で、ラースアクスの段の
1ヒット目 60/84＝0.71・2ヒット目 68/84＝0.81（2つのヒットは独立）、ほかの発動元は1ヒットあたり 0.35〜0.39 で、2倍の約0.78 と合う。
X1 の無い測定ではラースアクスが 1ヒット目 0.36・2ヒット目 0.21（全体 0.28）とほかの発動元（0.38〜0.42）より低く、
一時は「段の2ヒット目は確率が半分」にしていたが、X1 の測定で2ヒット目が半分でないことがはっきりしたので外した
（X1 の無い測定の低さは偶然と見ている——ヒットごとに0.39 なら 44回以下の確率は約0.5%。仮）。
ゲームの内部の名前では特異点X1 は「ラースアクスの確率2倍・ほかのダメージの確率半分」だが、X1 の測定でほかの発動元は半分になっていない。
"""


from game_data.abilities.twin_striker_crimson import (
    eruption_stage_chances,
    trigger_eruptions,
)
from game_data.battle_helpers import factor_product, mark_formless_rank_gained, state_of
from game_data.job_passives.twin_striker_common import TwinStrikerCommonPassive
from model.modifier import Modifier


ERUPTION = "eruption"

# 双炎ランクのリキャスト加速が効くスキル
RANK_RECAST_SKILLS = ("twin_rush", "wrath_axe", "axe_spiral")

# 双炎ランクを上げるスキル種別
RANK_SKILL_TYPES = ("special", "mastery")

# 双炎ランクS
RANK_S = 6


def base_skill_name(skill):
    """続きの段を1段目と同じスキルとして扱う名前（ラースアクスの wrath_axe_2〜4、クリムゾンブロウの crimson_blow_2）。

    違う段を続けて撃っても双炎ランクは上がらない（実測）。
    """
    name = skill.name
    if name and name.startswith("wrath_axe_"):
        return "wrath_axe"
    if name == "crimson_blow_2":
        return "crimson_blow"
    return name


def rank_skill_name(skill):
    """双炎ランクの「異なるスキル」の判定に使う名前。`base_skill_name` に加えて、クリムゾンブロウ（派生）をスパイラルブロウと同じに数える。

    `base_skill_name` はイラプションの発動元・リキャスト加速の判定にも使うので、こちらは分けてある。
    """
    name = base_skill_name(skill)
    if name == "crimson_blow":
        return "spiral_blow"
    return name


class FormlessRankBuff(Modifier):
    """双炎ランク（1〜6。6がS）。ランクが変わるたびに付け直す（`BuffManager.refresh`）。"""

    RECAST_SPEED_PER_RANK = 0.02

    def __init__(self, rank):
        self.rank = rank

    def modify_active_final(self, context):
        if base_skill_name(context.skill) in RANK_RECAST_SKILLS:
            context.final_stat.recast_speed += self.RECAST_SPEED_PER_RANK * self.rank


def formless_rank(battle_state):
    """今の双炎ランク（0〜6）。"""
    for active in battle_state.active_modifiers:
        if isinstance(active.modifier, FormlessRankBuff):
            return active.modifier.rank
    return 0


class _RankState:
    def __init__(self):
        self.last_skill = None   # 直前に発動した特殊攻撃/マスタリースキル（rank_skill_name）
        self.primed = False      # ランクが無い状態で最初のスキルを撃ったか
        self.had_rank = False    # 最後に見たときランクが付いていたか（消えたら primed を戻す）


def _rank_state(battle_state):
    return state_of(battle_state, "_formless_rank_state", _RankState)


def eruption_sources(character):
    """イラプションを発動するスキルの名前（アビリティ・因子の `ERUPTION_SOURCES` を集める。因子は第六感X2 の流星火）。"""
    sources = set()
    for source in (*(character.abilities or ()), *(character.factors or ())):
        sources.update(getattr(source, "ERUPTION_SOURCES", ()))
    return sources


def eruption_chances(simulator):
    """その時点の段ごとの確率。

    因子の `eruption_stage_bonus(simulator)`（各段に足す。炎舞と共通の入口
    `eruption_stage_chances`）に、アビリティの `eruption_luck_bonus(final_stat)`（段ごとに足す。
    イラプション［幸運］）を足す。
    """
    chances = eruption_stage_chances(simulator)
    final = None
    bonuses = None
    for ability in simulator.character.abilities or ():
        hook = getattr(ability, "eruption_luck_bonus", None)
        if hook is None:
            continue
        if final is None:
            final = simulator.final_stat()
            bonuses = [0.0] * len(chances)
        for i, bonus in enumerate(hook(final)):
            bonuses[i] += bonus
    if bonuses is None:
        return chances
    return tuple(chance + bonus for chance, bonus in zip(chances, bonuses))


class FormlessRank(Modifier):
    """アビリティ「双炎型」（双炎ランク・イラプション）。"""

    name = "formless_rank"

    MAX_RANK = 6
    # 最後の更新から10秒ですべて消える
    DURATION = 10
    ERUPTION_BASE_RATIO = 0.30
    # 最適化の重みは影の評価ではなくシミュレーションで測る項目（`optimizer.stat_weights.simulated_outputs`）:
    # イラプションの倍率（30%＋器用さ）は発動の時点で決まり、器用さはスキルごとのリキャスト加速も変える
    SIMULATED_STATS = ("mastery",)

    # アビリティ「双炎型」: 器用さ1%につきツインラッシュ・ラースアクス・アクススパイラルのリキャスト加速+3.2%、
    # 物理攻撃力+0.2%（ゲーム内の表示）。器用さは率（0〜1）なので率1あたりの値で持つ
    RECAST_SPEED_PER_MASTERY = 3.2
    ATK_UP_PER_MASTERY = 0.2

    def modify_raw(self, context):
        context.working_stat.atk_up_per_mastery += self.ATK_UP_PER_MASTERY

    def on_cast(self, skill, simulator):
        if skill.skill_type not in RANK_SKILL_TYPES:
            return
        state = _rank_state(simulator.state)
        name = rank_skill_name(skill)
        # ランクが無い状態で最初に撃つスキルでは獲得しない（ゲーム内で確認）。直前のスキルとして覚えるだけで、
        # 次に違うスキルを撃つとランク1。ランクが消えた後も同じ（消えた後の最初のスキルは獲得しない）
        if formless_rank(simulator.state) == 0:
            if state.had_rank:
                state.had_rank = False
                state.primed = False
            if not state.primed:
                state.primed = True
                state.last_skill = name
                return
        if name == state.last_skill:
            return
        state.last_skill = name
        state.had_rank = True
        self._gain(simulator)

    def _gain(self, simulator, rank=None):
        battle_state = simulator.state
        if rank is None:
            rank = min(formless_rank(battle_state) + 1, self.MAX_RANK)
        simulator.buff_manager.refresh(FormlessRankBuff(rank), self.DURATION)
        mark_formless_rank_gained(battle_state)

        # 「双炎ランクを獲得した際」の効果（アビリティ「炎輪回帰」「クリムゾンブロウ」・装備のセット効果）
        character = simulator.character
        for source in (*(character.abilities or ()), *(character.equipment_modifiers or ())):
            hook = getattr(source, "on_formless_rank_gain", None)
            if hook is not None:
                hook(rank, simulator)

    def grant_rank_s(self, simulator):
        """直ちに双炎ランクSにする（S4 のレイド装備・双炎型2部位「究極スキルで即座に双炎ランクS」）。

        **仮**: ランクの獲得1回と数える（炎輪回帰・クリムゾンブロウの6回・燃焼加速・4部位が見る）。
        直前のスキルの記憶はそのまま（次に違うスキルを撃てば、Sのまま獲得が1回入る）。
        """
        state = _rank_state(simulator.state)
        state.primed = True
        state.had_rank = True
        self._gain(simulator, self.MAX_RANK)

    def modify_final(self, context):
        if base_skill_name(context.skill) in RANK_RECAST_SKILLS:
            context.final_stat.recast_speed += self.RECAST_SPEED_PER_MASTERY * context.final_stat.mastery
        # イラプションには幸運の一撃が出ない（アビリティ「イラプション・破」で出るようになる。maxroll）
        if context.skill.name != ERUPTION:
            return
        for ability in context.character.abilities or ():
            if getattr(ability, "ERUPTION_CAN_BE_LUCKY", False):
                return
        context.final_stat.lucky_disabled = True

    def on_hit(self, context, result, simulator):
        skill = context.skill
        if base_skill_name(skill) not in eruption_sources(simulator.character):
            return
        attack = context.attack
        scale = self.ERUPTION_BASE_RATIO + context.final_stat.mastery
        ratio = attack.ratio * scale
        if ratio <= 0:
            return
        # 発動元の固定値はそのまま（S4 の炎舞の実測に合わせた。仮）
        fixed = attack.fixed
        if base_skill_name(skill) == "axe_spiral":
            # 特異点X2 を着けているとアクススパイラルの1ヒットは 4/7（`SingularityX2.AXE_SPIRAL_HIT_SHARE`）。
            # イラプションも同じ割合の倍率・固定値になる（実測）
            share = factor_product(simulator.character, "AXE_SPIRAL_HIT_SHARE")
            ratio *= share
            fixed *= share

        # 当たった敵ごとに抽選する（炎舞と同じ形）
        chances = eruption_chances(simulator)
        if base_skill_name(skill) == "wrath_axe":
            # 特異点X1「ラースアクスによるイラプションの発生確率2倍」（各段の確率を2倍）
            multiplier = factor_product(simulator.character, "WRATH_AXE_ERUPTION_CHANCE_MULTIPLIER")
            if multiplier != 1:
                chances = tuple(chance * multiplier for chance in chances)
        trigger_eruptions(simulator, context, ratio, fixed, chances,
                          "formless_eruption", source_skill=skill.name)


def set_start_rank(simulator, rank):
    """双炎ランク rank（1〜6）を持った状態で戦闘を始める（戦闘の条件の開始状態 `start_formless_rank`）。

    開始の時点で付いていた扱い: ランクのバフ（最後の更新から10秒）を付け、獲得したことがあるとする
    （虚蝕2部位）。**獲得ではない**ので「獲得した際」の効果（炎輪回帰・クリムゾンブロウの6回・装備の4部位）は
    呼ばない。直前のスキルは無いので、最初の特殊攻撃・マスタリースキルで1段上がる。
    双炎型の常在効果（`FormlessRank`）を持たないジョブ・0 なら何もしない。
    """
    if rank <= 0 or not any(isinstance(p, FormlessRank) for p in simulator.character.job.passives):
        return
    rank = min(rank, FormlessRank.MAX_RANK)
    battle_state = simulator.state
    state = _rank_state(battle_state)
    state.primed = True
    state.had_rank = True
    simulator.buff_manager.refresh(FormlessRankBuff(rank), FormlessRank.DURATION)
    mark_formless_rank_gained(battle_state)


class TwinStrikerFormlessPassive(TwinStrikerCommonPassive):
    """双炎型の共通アビリティーツリー前半（共通部分＋「紅蓮」の双炎型の分）。"""

    MAX_SOUL_ATK_UP = 0.08

    def apply_max_soul_bonus(self, context):
        # 「紅蓮」: 炎魂が最大（5）なら、双炎型は攻撃力+8%（ゲーム内の表示）
        context.working_stat.atk_up += self.MAX_SOUL_ATK_UP


# Job.passives へ載せる共有インスタンス（可変状態を持たせないこと）
FORMLESS_RANK = FormlessRank()
TWIN_STRIKER_FORMLESS_PASSIVE = TwinStrikerFormlessPassive()

TWIN_STRIKER_FORMLESS_PASSIVES = (
    FORMLESS_RANK,
    TWIN_STRIKER_FORMLESS_PASSIVE,
)
