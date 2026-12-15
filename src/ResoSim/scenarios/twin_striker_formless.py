"""双炎型（S4）のビルドの土台: 最適化のテンプレート（`optimizer/presets.py`）とシナリオが使う、装備・アビリティ・モジュール・
ローテーションの組み方と最適化の候補。

**実物のビルドではない**（実測と比べていない）。双炎型の仕組み（双炎ランク・クリムゾンブロウへの派生・イラプション・
鬼火・狂炎・流星火）とアビリティ・心相晶・幻影因子が S4 の戦闘でひととおり働くことを見るためのもので、DPS の目安にはならない。
決め方（どれも**仮**）:

- 装備は武器・防具・アクセサリーすべて極320（金・完成度100）。ステータス1〜3は幸運・器用さを優先し、出現しない部位は
  ファストで埋めた（maxroll の S4 の双炎型ガイドの優先度: 筋力 → 器用さ/幸運 → ファスト → 万能）。金品質の極の武器の
  ステータス1・2はクラスの推奨の組（双炎型は幸運・器用さ）。刻印は S4 のもの（武器・アクセサリーは夢現の宿主、防具は
  流浪の旅人と渓流の異影、腕輪・護符は渓谷の遊猟者）
- 素のステータス・精錬・モジュールは炎舞の土台（`scenarios/twin_striker_crimson.py`）と同じ（同じキャラクターの手持ち）
- アビリティは S3 の動作確認のビルドと同じ39ノード（GameWith のおすすめ20個に届く組。maxroll の S4 の推奨もほぼ同じ）
- 心相晶は maxroll の S4 の推奨のステータスハーモニー（力奏の章・平弦余韻・強拍重奏・完全交響・特異点）。
  幻影因子も maxroll の推奨の組（第六感X1・X2、特異点X1、共通防御X1、クラス防御X2。すべて G3）
- 映痕は maxroll の推奨（属性は攻撃力+%、クラスはイラプションの祈願ダメージ）をエピックくらいの値で
- イマジンは maxroll の「中盤」の組（流浪の旅人＋ヘヴンスカイ）
- 開始状態はすべてのリソースが100%（炎舞の土台と同じ。`setup`）

**ローテーション**は maxroll の S4 の回し（究極スキル → イマジン → バーニングギア → ラースアクス4段 → アクススパイラル →
スパイラルブロウ・ツインラッシュ・通常攻撃でつなぐ → クリムゾンブロウが出たら押す）を手順の列（`RotationScript`）にしたもの。
双炎型は特殊攻撃（スパイラルブロウ）・クリムゾンブロウ・ツインラッシュ・通常攻撃でリキャストの合間を埋めるので、
**待っている間はつなぎのスキルを撃つ**（`FillUntil`）。「押す」「待つ」「条件で待つ」を、条件が成り立つまでつなぎを撃つ手順に
差し替えてある（`compile_script` の `extra`。手順の形は同じなので、最適化が秒数・しきい値を動かせる）。
つなぎの優先順位は S3 の実測のオートアシストと同じ（多段の続き → クリムゾンブロウ → ツインラッシュ → 特殊 → 通常）で、
スタミナが満タンならアクススパイラルを撃つ。アクススパイラルの継続中は何もしない（回し続ける）。
エネルギー回流は maxroll の「撃てるスキルが無く、スタミナが満タンでなければ」を、通常攻撃の前・スタミナが半分以下のときとした（仮）。
派生中のスパイラルブロウはクリムゾンブロウ1段目として出る（`SpiralBlow.derived_ready`）。
ジョブ固有の手順 `("axe_tap",)` は、アクススパイラルを押してすぐ（1ヒット目より前に）つなぎで中止する
（スタミナを払わずに双炎ランクを得る。実測の立ち回り。`axe_tap`）。
"""


from engine.actions import Call, SkillAction, WaitUntil
from game_data.ability_patterns.twin_striker_formless import TWIN_STRIKER_FORMLESS_ABILITY_TREE
from game_data.battle_helpers import resource_is_full
from game_data.character_builder import CharacterBuilder
from game_data.equipment.equipment import make_equipment
from game_data.equipment.equipment_set import equipment_set
from game_data.factor_patterns.element_symphony import ELEMENT_SYMPHONY
from game_data.factors.factor_build import FactorBuild
from game_data.job_passives.twin_striker_formless import FormlessRank, formless_rank
from game_data.jobs.twin_striker_formless import TWIN_STRIKER_FORMLESS
from game_data.skills.twin_striker_common import regenerate_stamina, wrath_axe_follow_up
from game_data.skills.twin_striker_formless import (
    EnergyReflux, crimson_blow_follow_up_ready, crimson_blow_ready, use_crimson_blow,
)
from scenarios import twin_striker_crimson as crimson
from scenarios.rotation_conditions import compile_condition
from scenarios.rotation_script import (
    WAIT_UNTIL_LIMIT, CountedSkillAction, Guard, RotationScript, compile_script, ready_or_hopeless,
    remaining, waitable,
)
from scenarios.scenario import Scenario


LEVEL = 320

STAT = crimson.STAT
REFINEMENT = crimson.REFINEMENT
MODULE_ITEMS = crimson.MODULE_ITEMS
MODULES = crimson.MODULES

EQUIPMENT = equipment_set(
    make_equipment("weapon", LEVEL, ("luck", "mastery", "luck"),
                   rare_stat="weapon_atk_up", gem="s4_predator"),
    make_equipment("head", LEVEL, ("luck", "mastery", "luck"), gem="s4_blood_bowl"),
    make_equipment("body", LEVEL, ("mastery", "fast", "luck"), gem="s4_blood_bowl"),
    make_equipment("arms", LEVEL, ("luck", "mastery", "luck"), gem="s4_blood_bowl"),
    make_equipment("legs", LEVEL, ("luck", "fast", "mastery"), gem="s4_clock_gazer"),
    make_equipment("earring", LEVEL, ("luck", "fast", "mastery"),
                   rare_stat="atk_up", gem="s4_predator"),
    make_equipment("necklace", LEVEL, ("luck", "mastery", "luck"),
                   rare_stat="atk_up", gem="s4_predator"),
    make_equipment("ring", LEVEL, ("mastery", "fast", "luck"),
                   rare_stat="atk_up", gem="s4_predator"),
    make_equipment("bracelet_left", LEVEL, ("luck", "mastery", "luck"), gem="s4_cannibal_bowl"),
    make_equipment("bracelet_right", LEVEL, ("luck", "mastery", "luck"), gem="s4_cannibal_bowl"),
    make_equipment("charm", LEVEL, ("luck", "mastery", "luck"),
                   rare_stat="atk_up", gem="s4_cannibal_bowl"),
)

IMAGINES = ("wandering_traveler", "heaven_sky")

MASTERY = ("twin_rush", "wrath_axe", "axe_spiral", "burning_gear")
ROLE = ("energy_reflux",)

# アビリティツリーの39ノード（前半20・後半19。後半は前半50ポイント——共通・双炎型の31を含む——で開く）
ABILITIES = (
    # 前半
    "formless_endurance_eruption_break", "eruption_break", "formless_endurance_crimson_blow", "crimson_blow",
    "formless_endurance_crimson_blow_2", "eruption_break_luck", "formless_endurance_flame_axe_pact",
    "flame_axe_pact", "formless_fire_atk_6", "formless_fire_atk_eruption_luck", "eruption_luck",
    "formless_strength_3", "double_inferno", "formless_endurance_5", "flare_burst_inferno",
    "formless_fire_atk_4", "formless_lucky_soul", "formless_strength_flame_wheel_return",
    "flame_wheel_return", "inferno",
    # 後半
    "eruption_combo", "formless_endurance_eruption_lucky", "eruption_lucky", "formless_endurance_lucky_soul",
    "formless_strength_11", "eruption_mastery", "formless_strength_ending_flame", "ending_flame",
    "formless_endurance_ending_flame", "formless_strength_flare_burst", "flare_burst_luck",
    "formless_strength_formless_combo", "formless_combo", "formless_strength_soul",
    "formless_endurance_strength_soul", "formless_strength_burn_attack", "burn_attack", "hellfire_meteor",
    "supreme_battlefield",
)

# 心相晶（ステータスハーモニー）の分岐。並びは A・B・D・E・C:
# A 力奏の章・B 平弦余韻・D 強拍重奏・E 完全交響・C 特異点
SELECTIONS = (1, 0, 0, 0, 0)

FACTORS = (
    "twin_striker_s4_sixth_x1_g3",
    "twin_striker_s4_sixth_x2_g3",
    "twin_striker_s4_singularity_x1_g3",
    "s4_stasis_x1_g3",
    "twin_striker_s4_class_stasis_x2_g3",
)

IMPRINTS = (
    *("atk_up:0.022",) * 10,
    *("ts_eruption:0.07",) * 10,
)


def build_character():
    """このビルドを組む（最適化の `BuildSpec` で同じビルドを書いたときと同じ順に組む。`optimizer.spec.build_character`）。"""
    builder = CharacterBuilder(
        job=TWIN_STRIKER_FORMLESS, pattern=ELEMENT_SYMPHONY,
        ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
    )
    builder.apply_factor_build(FactorBuild(pattern=ELEMENT_SYMPHONY, selections=SELECTIONS))
    builder.stat(STAT).equipment(EQUIPMENT)
    for slot, level in REFINEMENT:
        builder.refinement(slot, level)
    # blazing_swing / spiral_blow / vortex_impact は fixed スロットの auto_equip で装備される
    for name in (*IMAGINES, *MASTERY, *ROLE):
        builder.skill(name)
    builder.ability(*ABILITIES)
    for name, link_level in MODULES:
        builder.module(name, link_level)
    for name in FACTORS:
        builder.equip_factor(name)
    for spec in IMPRINTS:
        builder.imprint(spec)
    return builder.build()


# ----------------------------------------------------------------
# ローテーション
# ----------------------------------------------------------------

EPSILON = 1e-9

# つなぎに使うスキル（優先順。多段の続きとクリムゾンブロウは常に先）
FILLERS = ("twin_rush", "spiral_blow", "blazing_swing")


def _usable(simulator, skill):
    state = simulator.state
    return (
        state.recasts.ready(skill, state.time)
        and skill.can_use(simulator)
        and state.resources.can_pay(skill.costs_for(simulator))
    )


def _equipped(character, name):
    try:
        return character.skill(name)
    except (KeyError, ValueError):
        return None


def fill(simulator):
    """操作できる状態なら、つなぎのスキルを1つ撃つ（撃てるものが無ければ何もしない）。"""
    state = simulator.state
    if state.busy_until > state.time + EPSILON:
        return
    activity = state.activity
    if activity is not None and activity.skill.name == "axe_spiral":
        return   # スタミナが切れるまで回し続ける
    character = simulator.character

    regenerate_stamina(simulator)
    spiral = _equipped(character, "axe_spiral")
    if spiral is not None and resource_is_full(state, "stamina") and _usable(simulator, spiral):
        SkillAction("axe_spiral").schedule(simulator, state.time)
        return
    stage = wrath_axe_follow_up(state)
    if stage is not None:
        SkillAction(stage).schedule(simulator, state.time)
        return
    if crimson_blow_follow_up_ready(state) or crimson_blow_ready(state):
        use_crimson_blow(simulator)
        return
    for name in FILLERS:
        if name == "blazing_swing" and _reflux(simulator):
            return
        skill = _equipped(character, name)
        if skill is not None and _usable(simulator, skill):
            SkillAction(name).schedule(simulator, state.time)
            return


def _reflux(simulator):
    """ほかに撃てるスキルが無く、スタミナが半分以下ならエネルギー回流を撃つ（回復が溢れないように。仮）。"""
    state = simulator.state
    skill = _equipped(simulator.character, "energy_reflux")
    if skill is None or not _usable(simulator, skill):
        return False
    stamina = state.resources.get("stamina")
    if stamina.current > stamina.maximum * (1 - EnergyReflux.STAMINA_RATE):
        return False
    SkillAction("energy_reflux").schedule(simulator, state.time)
    return True


class FillUntil(WaitUntil):
    """条件が成り立つまで、操作できるたびにつなぎのスキルを撃つ（`WaitUntil` と同じく poll 秒ごとに判定）。

    つなぎのブレイズスイングは段の終わりまで出す（本命の手で中止しない）。中止すると段の残りのヒットと、そこから出る
    イラプション（イラプション［破攻］）を失う: 最適化のビルドで、押す手が使えるようになったら段のヒットの後に中止する形は
    3分間で −2.6% だった（2026-12-15）。
    """

    def ready(self, simulator, waited):
        if super().ready(simulator, waited):
            return True
        fill(simulator)
        return False


def _press(name):
    """「押す」（`rotation_script.press` と同じ判定で、待つ間はつなぎを撃つ）。"""
    return [
        Guard(waitable(name), 3),
        FillUntil(ready_or_hopeless(name)),
        Guard(waitable(name, waited=True), 1),
        CountedSkillAction(name),
    ]


def _wait(name, seconds):
    left = remaining(name)
    return [FillUntil(lambda s: left(s) <= seconds, timeout=WAIT_UNTIL_LIMIT)]


def _stamina_aware(kind):
    """スタミナは読むときに回復を進めるので、リソースの条件は読む前に回復を確定させる。"""
    def build(*args):
        inner = compile_condition((kind, *args))

        def check(simulator):
            if args[0] == "stamina":
                regenerate_stamina(simulator)
            return inner(simulator)
        return check
    return build


# ジョブ固有の条件（`compile_script(..., conditions=...)`）
CONDITIONS = {
    "resource": _stamina_aware("resource"),
    "resource_pct": _stamina_aware("resource_pct"),
    # 双炎ランクがS
    "formless_rank_s": lambda: (lambda simulator: formless_rank(simulator.state) >= FormlessRank.MAX_RANK),
    # クリムゾンブロウへ派生しているか
    "crimson_blow_ready": lambda: (lambda simulator: crimson_blow_ready(simulator.state)),
}

# 表示（`format_condition` の names に混ぜる）
CONDITION_NAMES = {"formless_rank_s": "双炎ランクS", "crimson_blow_ready": "クリムゾンブロウに派生中"}


def press_wrath_axe_follow_up(simulator):
    """ラースアクスの続きの段を押す（押せる段が無ければ何もしない）。"""
    stage = wrath_axe_follow_up(simulator.state)
    if stage is not None:
        SkillAction(stage).schedule(simulator, simulator.state.time)


# アクススパイラルを中止するつなぎ（優先順）。派生中のスパイラルブロウはクリムゾンブロウ1段目
TAP_CANCELLERS = ("spiral_blow", "twin_rush")


def axe_tap(simulator):
    """アクススパイラルを押し、1ヒット目より前につなぎで中止する（`("axe_tap",)`）。

    スタミナを払わずに双炎ランクを得る（`AxeSpiral.cancelable_by`）。中止するのは派生中のクリムゾンブロウ・
    ツインラッシュ・スパイラルブロウのうち今出せるもの（`TAP_CANCELLERS` の順。派生中ならスパイラルブロウ＝
    クリムゾンブロウを先に）。アクススパイラルか中止するつなぎを今出せなければ何もしない。
    """
    character = simulator.character
    spiral = _equipped(character, "axe_spiral")
    if spiral is None:
        return
    regenerate_stamina(simulator)
    if not _usable(simulator, spiral):
        return
    for name in TAP_CANCELLERS:
        skill = _equipped(character, name)
        if skill is None:
            continue
        if skill.derived_ready(simulator) or _usable(simulator, skill):
            now = simulator.state.time
            SkillAction("axe_spiral").schedule(simulator, now)
            SkillAction(name, interrupt=True).schedule(simulator, now)
            return


def _extra(imagines):
    def wait_until(condition):
        predicate = compile_condition(condition, imagines, CONDITIONS)
        return [FillUntil(predicate, timeout=WAIT_UNTIL_LIMIT)]

    return {
        "press": _press,
        "wait": _wait,
        "wait_until": wait_until,
        # ラースアクスの続きの段・クリムゾンブロウ（派生していれば1段目、押せる間は2段目）を押す
        "wrath_axe": lambda: [Call(press_wrath_axe_follow_up)],
        "crimson_blow": lambda: [Call(use_crimson_blow)],
        "axe_tap": lambda: [Call(axe_tap)],
    }


SPIRAL_DONE = ("not", ("channeling", "axe_spiral"))

ROTATION = RotationScript(
    steps=(
        # 開幕
        ("use", "twin_rush"),
        ("imagines",),
        ("use", "vortex_impact"),
        ("press", "burning_gear"),
        ("press", "axe_spiral"),
        ("wait_until", SPIRAL_DONE),
        # 周回
        ("imagines",),
        ("if", ("ready", "vortex_impact"), ("use", "vortex_impact")),
        ("if", ("ready", "burning_gear"), ("use", "burning_gear")),
        ("press", "wrath_axe"),
        ("wrath_axe",),
        ("wrath_axe",),
        ("wrath_axe",),
        ("press", "axe_spiral"),
        ("wait_until", SPIRAL_DONE),
    ),
    loop_from=6,
)

ROTATION_MOVES = (
    (("press", "burning_gear"),),
    (("use", "burning_gear"),),
    (("press", "wrath_axe"), ("wrath_axe",), ("wrath_axe",), ("wrath_axe",)),
    (("wrath_axe",),),
    (("press", "twin_rush"),),
    (("use", "twin_rush"),),
    (("press", "axe_spiral"), ("wait_until", SPIRAL_DONE)),
    (("press", "axe_spiral"),),
    (("press", "spiral_blow"),),
    (("press", "vortex_impact"),),
    (("use", "energy_reflux"),),
    (("crimson_blow",),),
    (("axe_tap",),),
    (("imagines",),),
    (("wait_until", ("resource_pct", "stamina", ">=", 1.0)),),
    (("wait_until", ("formless_rank_s",)),),
    (("wait_seconds", 1.0),),
)

ROTATION_CONDITIONS = (
    ("ready", "burning_gear"),
    ("active", "burning_gear"),
    ("ready", "vortex_impact"),
    ("resource_pct", "stamina", ">=", 0.8),
    ("resource", "frame_energy", ">=", 85),       # ラースアクスを4段まで続けられる
    ("charges", "twin_rush", ">=", 2),
    ("channeling", "axe_spiral"),
    ("formless_rank_s",),                           # 双炎ランクS（流星火・二重烈焔の狂炎）
    ("crimson_blow_ready",),
)

ROTATION_WAIT_TARGETS = ("burning_gear", "wrath_axe", "twin_rush", "axe_spiral", "spiral_blow", "vortex_impact")

# マスタリースキル枠の候補（最適化が1つずつ差し替える）
MASTERY_SKILLS = (
    "twin_rush", "wrath_axe", "axe_spiral", "burning_gear",
    "burning_rush", "lava_impact", "burning_cross", "ignition",
)

# マスタリースキルを枠に入れたときに挿してみる手順（書いていないスキルは「押す」だけ）
MASTERY_MOVES = (
    ("wrath_axe", ((("press", "wrath_axe"), ("wrath_axe",), ("wrath_axe",), ("wrath_axe",)),)),
    ("burning_gear", ((("use", "burning_gear"),), (("press", "burning_gear"),))),
    ("axe_spiral", ((("press", "axe_spiral"), ("wait_until", SPIRAL_DONE)),)),
    ("ignition", ((("use", "ignition"),),)),
)

# 名前を書かずにスキルに頼る手順（そのスキルを外したらローテーションから取り除く）
ROTATION_STEP_SKILLS = (("wrath_axe", "wrath_axe"), ("axe_tap", "axe_spiral"))


def setup(simulator):
    """開始状態: すべてのリソースを上限まで（炎舞の土台と同じ）。"""
    crimson.setup(simulator)


SETUP_LABEL = crimson.SETUP_LABEL


def rotation(imagines=IMAGINES, script=ROTATION):
    """ローテーションを組む。`imagines` は装備しているイマジンの名前、`script` は手順の列（最適化が差し替える）。"""
    return compile_script(script, imagines, _extra(imagines), conditions=CONDITIONS)


SCENARIO = Scenario(
    id="s4_twin_striker_formless",
    display_name="Twin Striker (Formless・最適化のテンプレートの土台のビルド)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=60,
)
