"""祈願心相晶「ステータスハーモニー」（大陸版の名前は属性交响。スキルを満遍なく回すアタッカー向け）。

固有効果: 通常攻撃・特殊攻撃・マスタリースキル・究極スキルの使用で、それぞれ「ステータスハーモニー」を1スタック（4種類は
独立して重なり、時間も別々）。1スタックにつき会心/幸運/ファスト/器用さのうち最も高い1つの最終値+1.5%（5秒）。

分岐の選択肢と効果は下のノードの定義に書いてある。

**仮**:
- 「使用」は押したスキル（発動効果は数えない。`is_pressed_class_skill`）。同じ種類を押し直すと時間が更新される
- 転調共鳴の追加の1スタックは5つめの種類（5秒）として持つ。倍率の効果（D）は受けない
- 余韻残響で戻ったスタックは、消えた時点から元の持続でもう一度付く。期待値モードでは戻る率の平均（約54%）で積む
- A・D・E の倍率はスタックの最終値の分にだけ掛ける（攻撃速度・攻撃力は D・E で増えない）
"""

from game_data.battle_helpers import progress, state_of
from game_data.factor_patterns.oath import branch, has_node_modifier, node, oath_pattern
from game_data.imagines.imagine import add_adaptive_atk_up, is_pressed_class_skill
from model.modifier import Modifier
from model.plain_sum import plain_sum


PREFIX = "element_symphony"
TYPES = ("basic", "special", "mastery", "ultimate")
MODULATION = "modulation"


class _SymphonyState:
    def __init__(self):
        self.until = {}             # 種類 → 消える時刻
        self.durations = {}         # 種類 → そのスタックの持続（余韻残響で戻すときに使う）
        self.echo_chance = Echo.BASE_CHANCE
        self.three_since = None
        self.perfect_until = None
        self.last_non_basic = None

    def active(self, now):
        return [kind for kind, until in self.until.items() if until > now + 1e-9]


def _state(battle_state):
    return state_of(battle_state, "_element_symphony_state", _SymphonyState)


def _settle(simulator):
    """消えるスタックの余韻残響と、完全交響の進み具合を今の時刻まで進める。"""
    state = _state(simulator.state)
    now = simulator.state.time
    character = simulator.character
    if has_node_modifier(character, Echo):
        for kind, until in list(state.until.items()):
            while until <= now + 1e-9 and until > 0:
                if not _echo(simulator, state):
                    state.until[kind] = 0.0     # 戻らなかったスタックは消える（次に押すまで抽選しない）
                    break
                until += state.durations[kind]
                state.until[kind] = until
    if has_node_modifier(character, Perfect):
        if state.perfect_until is not None and now + 1e-9 >= state.perfect_until:
            state.until.clear()
            state.perfect_until = None
            state.three_since = None
        count = len(state.active(now))
        if state.perfect_until is None:
            if count >= Perfect.STACKS:
                if state.three_since is None:
                    state.three_since = now
                elif now - state.three_since >= Perfect.HOLD - 1e-9:
                    state.perfect_until = state.three_since + Perfect.HOLD + Perfect.DURATION
            else:
                state.three_since = None


def _echo(simulator, state):
    if simulator.accumulate_events:
        return progress(simulator.state, "_element_symphony_echo").take(Echo.MEAN_CHANCE, 1.0)
    if simulator.random("element_symphony_echo").random() < state.echo_chance:
        state.echo_chance = Echo.BASE_CHANCE
        return True
    state.echo_chance = min(1.0, state.echo_chance + Echo.STEP)
    return False


def _kind_scale(character, kind):
    if kind == "basic" and has_node_modifier(character, StrongBeat):
        return StrongBeat.MULTIPLIER
    if kind == "ultimate" and has_node_modifier(character, GrandFinale):
        return GrandFinale.MULTIPLIER
    return 1.0


class ElementSymphonyCore(Modifier):
    PER_STACK = 0.015
    # 通常攻撃を押すとスタックが付く（モーションを出さない通常攻撃キャンセルでも。最適化がその手を試す印）
    rewards_basic_use = True
    DURATION = 5.0

    def on_cast(self, skill, simulator):
        _settle(simulator)
        if not is_pressed_class_skill(skill) or skill.skill_type not in TYPES:
            return
        character = simulator.character
        now = simulator.state.time
        state = _state(simulator.state)
        kind = skill.skill_type
        duration = self.DURATION
        if kind == "basic" and has_node_modifier(character, Sustain):
            duration += Sustain.EXTRA
        if kind == "ultimate" and has_node_modifier(character, Reprise):
            duration += Reprise.EXTRA
        state.until[kind] = now + duration
        state.durations[kind] = duration
        if kind != "basic":
            if (has_node_modifier(character, Modulation)
                    and state.last_non_basic is not None and state.last_non_basic != kind):
                state.until[MODULATION] = now + self.DURATION
                state.durations[MODULATION] = self.DURATION
            state.last_non_basic = kind

    def on_hit(self, context, result, simulator):
        _settle(simulator)

    def modify_raw(self, context):
        character = context.character
        if not (has_node_modifier(character, Tempo) or has_node_modifier(character, Power)):
            return
        count = len(_state(context.battle_state).active(context.battle_state.time))
        if has_node_modifier(character, Tempo):
            context.working_stat.attack_speed_bonus += Tempo.PER_STACK * count
        if has_node_modifier(character, Power):
            add_adaptive_atk_up(context, Power.PER_STACK * count)

    def modify_final(self, context):
        character = context.character
        now = context.battle_state.time
        state = _state(context.battle_state)
        kinds = state.active(now)
        if not kinds:
            return
        amount = plain_sum(self.PER_STACK * _kind_scale(character, kind) for kind in kinds)
        if state.perfect_until is not None and now < state.perfect_until:
            amount *= Perfect.MULTIPLIER
        context.final_stat.add_to_highest_primary(amount)
        if has_node_modifier(character, Quartet) and len(kinds) >= Quartet.STACKS:
            context.final_stat.dmg_genmou += Quartet.DMG_GENMOU


class Tempo(Modifier):
    """疾走リズム: 1スタックにつき攻撃速度+1%。"""

    PER_STACK = 0.01


class Power(Modifier):
    """力奏の章: 1スタックにつき攻撃力+1.12%。"""

    PER_STACK = 0.0112


class Sustain(Modifier):
    """平弦余韻: 通常攻撃の分の持続+5秒。"""

    EXTRA = 5.0


class Reprise(Modifier):
    """終章残響: 究極スキルの分の持続+8秒。"""

    EXTRA = 8.0


class Echo(Modifier):
    """余韻残響: スタックが消えるとき35%で戻る（外れるごとに+35%、戻ると35%に戻る）。"""

    BASE_CHANCE = 0.35
    STEP = 0.35
    # 35%→70%→100% の繰り返しで、1回あたりの率の平均は 1 / (1 + 0.65 + 0.65*0.3)
    MEAN_CHANCE = 1 / (1 + 0.65 + 0.65 * 0.3)


class StrongBeat(Modifier):
    """強拍重奏: 通常攻撃の分の効果1.6倍。"""

    MULTIPLIER = 1.6


class GrandFinale(Modifier):
    """終曲爆奏: 究極スキルの分の効果2倍。"""

    MULTIPLIER = 2.0


class Perfect(Modifier):
    """完全交響: 3スタックを5秒保つと10秒間2倍、その後すべて消える。"""

    STACKS = 3
    HOLD = 5.0
    DURATION = 10.0
    MULTIPLIER = 2.0


class Modulation(Modifier):
    """転調共鳴: 直前と違う通常攻撃以外のスキルを続けて使うと追加で1スタック。"""


class Quartet(Modifier):
    """四重絶奏: 3スタック以上で祈願ダメージ+20%。"""

    STACKS = 3
    DMG_GENMOU = 0.20


ELEMENT_SYMPHONY = oath_pattern(
    id=PREFIX,
    display_name="ステータスハーモニー",
    core=node(f"{PREFIX}_core", "ステータスハーモニー", ElementSymphonyCore()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_tempo", "疾走リズム", Tempo()),
               node(f"{PREFIX}_power", "力奏の章", Power())),
        branch(PREFIX, "b",
               node(f"{PREFIX}_sustain", "平弦余韻", Sustain()),
               node(f"{PREFIX}_reprise", "終章残響", Reprise()),
               node(f"{PREFIX}_echo", "余韻残響", Echo())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_strong_beat", "強拍重奏", StrongBeat()),
               node(f"{PREFIX}_grand_finale", "終曲爆奏", GrandFinale())),
        branch(PREFIX, "e",
               node(f"{PREFIX}_perfect", "完全交響", Perfect()),
               node(f"{PREFIX}_modulation", "転調共鳴", Modulation())),
    ),
    capstone=node(f"{PREFIX}_final", "四重絶奏", Quartet()),
)
