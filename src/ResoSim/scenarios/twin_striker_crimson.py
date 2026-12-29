"""炎舞のビルドの土台: 最適化のテンプレート（`optimizer/presets.py`）とシナリオが使う、装備・アビリティ・モジュール・
ローテーションの組み方と最適化の候補。

ビルドはゲームで使っていた炎舞のビルド（Lv240台の装備。以前の `twin_striker_crimson_geared`）を写したもの。
最適化の出発点は、これを装備レベルを上げた形に、心相儀（夢幻アローレイン）・幻影因子・映痕を着けたもの
（`presets.crimson_start`）。

装備を選ぶときの手掛かり:

- 選べるものは `game_data/equipment/tables.py` の `allowed_sub_stats` /
  `allowed_rare_stats` / `allowed_gems` が返す。外れていればエラーメッセージが候補を列挙する
- 筋力（炎舞のメインステータス）では、部位ごとに1種だけ出現しない規則がステータス1・2に
  掛かり、その2つは同じにできない。ステータス3と武器はどの5種からも自由
- **種別を変えると sub_stats の個数が変わる**（極3個・匠2個・虚妄1個・レイド武器0個）ので
  入れ直すこと

ローテーション（`ROTATION`）の既定の手順・ジョブ固有の手順（クリムゾン・ラースアクスの続きの段）と、最適化の候補:

- **「ゲージが満タンならヴォルテクスインパクトを押す」手**。紅蓮の覚悟は満タンでも自動では熱き戦意に
  入らず、究極スキルの使用時に満タンなら入るので、この手が無いとアビリティを取っても熱き戦意にほぼ入れない
  （1分間の最適解で、紅蓮の覚悟を取るだけ −27.0%・この手を足すと −11.3%。手が無いとアビリティのブロックと
  ランキングが紅蓮の覚悟を過小に見る）。条件の山登りは1歩 ±0.2 なので、50% の候補から満タンへは届かない
- 条件の候補に**ゲージ満タン**と**熱き戦意の最中**（ジョブ固有の条件 `("boiling",)`）。熱き戦意の条件は
  調べたところ1分間・3分間とも今の候補を超える伸びが無かったが、S4 のレイド4部位（熱き戦意に入ると
  イグニッションを延長）や紅蓮の覚悟と組むと入るタイミングを選べるので、候補に置く
- ラッシュはゲージを払わないので、「ラッシュ → 炎舞ゲージ≦30%まで待つ」は候補に無い（熱き戦意でゲージが
  減るのを待つ形は「炎舞ゲージ≦X%まで待つ」で書ける）
- **心相晶の固有効果のリキャストの残り**で待つ手と条件（`("psychoscope", "<=", 秒)`）。maxroll の S4 の回しの
  「Phantom Arrow Psychoscope（夢幻アローレイン）が残り約1.25秒になるまでラッシュ」。調べたところ、
  `s4_twin_striker_crimson_oath`（夢幻アローレイン・力溜め連射）の標準ローテーションの周回のラッシュ2つの後に入れると
  32本の平均で 0.5秒 +2.2%・1.25秒 +1.7%・2.5秒 ±0%（標準誤差 0.8%）。リキャストを持たない投影では常に0なので、待たずに進む

ラッシュを HP・霊火・イグニッションのバフで止める手（ラッシュは霊火か HP で払う）は、足しても +0.24%
以内だったので入れていない。
"""

from dataclasses import replace

from engine.actions import Call, SkillAction
from game_data.abilities.twin_striker_crimson import (
    final_strike_ready, use_crimson_impact, use_final_strike,
)
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.battle_helpers import crimson_boiling
from game_data.character_builder import CharacterBuilder
from game_data.equipment.equipment import make_equipment
from game_data.equipment.equipment_set import equipment_set
from game_data.factor_patterns.dream_arrow_rain import DREAM_ARROW_RAIN
from game_data.factors.factor_build import FactorBuild
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from game_data.modules.module_item import module_totals, parse_module_item
from game_data.skills.twin_striker_common import wrath_axe_follow_up
from scenarios.base_stat import BARE_STAT
from scenarios.rotation_script import RotationScript, compile_script
from scenarios.scenario import Scenario


LEVEL = 240

STAT = replace(BARE_STAT, endurance=35_775)

# 精錬（武器・耳飾り・首飾り・指輪・護符を Lv30。精錬攻撃力 224＋112×4＝672 で、ゲームのステータス画面の値と一致する。
# 防具の精錬は精錬防御力・耐久力だけで、どちらもダメージ・最大HPの計算に使わないので入れていない）
REFINEMENT = tuple((slot, 30) for slot in ("weapon", "earring", "necklace", "ring", "charm"))

EQUIPMENT = equipment_set(
    make_equipment("weapon", 250, kind="raid",
                   rare_stat="raid_crit_damage_up", gem="predator"),
    make_equipment("head", 250, ("crit",), kind="kyomou", series="genmu",
                   gem="clock_gazer"),
    make_equipment("body", 250, ("fast",), kind="kyomou", series="genmu",
                   gem="kyouritsu_fang"),
    make_equipment("arms", 250, ("crit",), kind="kyomou", series="kyoshoku",
                   gem="touge_fang"),
    make_equipment("legs", 250, ("mastery",), kind="kyomou", series="kyoshoku",
                   gem="clock_gazer"),
    make_equipment("earring", LEVEL, ("fast", "crit", "mastery"),
                   rare_stat="atk_up", gem="fire_kanikumo"),
    make_equipment("necklace", LEVEL, ("crit", "versatility", "fast"),
                   rare_stat="atk_up", gem="fire_kanikumo"),
    make_equipment("ring", LEVEL, ("fast", "crit", "mastery"),
                   rare_stat="atk_up", gem="fire_kanikumo"),
    make_equipment("bracelet_left", 250, ("fast",), kind="kyomou", series="kyoshoku",
                   gem="providence_eye:sei"),
    make_equipment("bracelet_right", 250, ("fast",), kind="kyomou", series="kyoshoku",
                   gem="providence_eye"),
    make_equipment("charm", LEVEL, ("crit", "fast", "mastery"),
                   rare_stat="atk_up", gem="providence_eye"),
)


FIRST_HALF_ABILITIES = (
    "crimson_endurance_1_1",
    "crimson_burning_charge",
    "crimson_strength_flame_armor_break",
    "crimson_flame_armor_break",
    "crimson_endurance_1_2",
    "crimson_raging_flame_edge_2",
    "crimson_strength_raging_flame_edge_2",
    "crimson_soul_flame",
    "crimson_endurance_soul_flame",
    "crimson_flame_secret_art",
    "crimson_fire_atk_raging_flame_edge_2",
    "crimson_raging_flame_edge_1",
    "crimson_endurance_1_3",
    "crimson_falling_flame_dance_first",
    "crimson_fire_atk_falling_flame_dance_first",
    "crimson_impact_combo",
    "crimson_endurance_impact_combo",
    "crimson_flame_area_haste",
    "crimson_endurance_flame_focus",
    "crimson_flame_focus",
    "crimson_strength_flame_area_spirit_fire",
)

SECOND_HALF_ABILITIES = (
    "crimson_endurance_3_1",
    "crimson_fire_atk_burn_attack",
    "crimson_burn_attack",
    "crimson_cross_rush",
    "crimson_endurance_4_1",
    "crimson_flame_chain",
    "crimson_fire_atk_4_1",
    "crimson_inferno_mastery",
    "crimson_strength_eruption",
    "crimson_eruption",
    "crimson_flame_area_spirit_fire",
    "crimson_falling_flame_dance_second",
    "crimson_endurance_flame_acceleration",
    "crimson_flame_acceleration",
    "crimson_fire_atk_4_2",
    "crimson_flame_dance_ultimate",
    "crimson_strength_4_1",
    "crimson_fallen_flame_fate",
)


# 手持ちのモジュール5個（左から1・2・3枠目。`modules/module_item.py`）
MODULE_ITEMS = (
    parse_module_item("極ダメ10 会心2 筋力5", "A"),
    parse_module_item("極ダメ2 攻速9 詠唱4", "B"),
    parse_module_item("極ダメ9 筋力5 敏捷3", "C"),
    parse_module_item("会心10 特攻2 筋力4", "D"),
    parse_module_item("会心8 筋力6", "E"),       # 紫品質（2枠）
)

MODULES = module_totals(MODULE_ITEMS)


IMAGINES = ("muku_boss", "emerald_horn")


# 心相儀（夢幻アローレイン）・幻影因子・映痕の例（maxroll の S4 ガイドの構成を参考にしたもの。**仮**）。
# 分岐の並びは A・B・D・E・C（`oath_pattern` が C を最後に足す）: A 会心の矢・B 力溜め連射・D 疾風矢影・E 鋭利の矢・C 特異点
SELECTIONS = (0, 1, 1, 1, 0)

# 第六感X6・X7、特異点X4、共通防御X1、クラス防御X2（すべて G3＝属性2・クラス2の回路）
FACTORS = (
    "twin_striker_s4_sixth_x6_g3",
    "twin_striker_s4_sixth_x7_g3",
    "twin_striker_s4_singularity_x4_g3",
    "s4_stasis_x1_g3",
    "twin_striker_s4_class_stasis_x2_g3",
)

# 例としてエピックくらいの値（属性は攻撃力+%と筋力+%、クラスはラッシュ・クリムゾン・フレイムスピン）
IMPRINTS = (
    *("atk_up:0.022",) * 6,
    *("main_stat_up:0.011",) * 4,
    *("ts_burning_rush:0.07",) * 4,
    *("ts_crimson_impact:0.10",) * 3,
    *("ts_flame_spin:0.07",) * 3,
)


def build_character():
    """このビルドを組む（最適化の `BuildSpec` で同じビルドを書いたときと同じ順に組む。`optimizer.spec.build_character`）。"""
    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON, pattern=DREAM_ARROW_RAIN, ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    )
    builder.apply_factor_build(FactorBuild(pattern=DREAM_ARROW_RAIN, selections=SELECTIONS))
    builder.stat(STAT).equipment(EQUIPMENT)
    for slot, level in REFINEMENT:
        builder.refinement(slot, level)
    for name in (*IMAGINES, "burning_rush", "lava_impact", "burning_cross", "ignition"):
        builder.skill(name)
    builder.ability(*FIRST_HALF_ABILITIES).ability(*SECOND_HALF_ABILITIES)
    for name, link_level in MODULES:
        builder.module(name, link_level)
    for name in FACTORS:
        builder.equip_factor(name)
    for spec in IMPRINTS:
        builder.imprint(spec)
    return builder.build()


RUSH_UNTIL_LAVA_REMAINING = 1.5     # ラッシュはラーヴァのリキャストがこの残りになるまで
IMAGINE_AT_IGNITION_REMAINING = 2.0  # 切れたイマジンを入れ直すのはイグニの残りがこのとき

ROTATION = RotationScript(
    steps=(
        ("imagines",),
        ("use", "ignition"),
        ("press", "blaze_axe"),
        ("press", "burning_cross"),
        ("press", "lava_impact"),
        ("press", "burning_rush"),
        ("wait", "lava_impact", RUSH_UNTIL_LAVA_REMAINING),
        ("press", "blaze_axe"),
        ("press", "burning_cross"),
        ("press", "lava_impact"),
        ("press", "burning_rush"),
        ("wait", "ignition", IMAGINE_AT_IGNITION_REMAINING),
        ("imagines",),
        ("wait", "ignition", 0.0),
        ("use", "ignition"),
        ("press", "blaze_axe"),
        ("crimson",),
    ),
    loop_from=3,
)


def press_wrath_axe_follow_up(simulator):
    """ラースアクスの続きの段を押す（押せる段が無ければ何もしない）。

    2〜4段目は装備していないスキルなので名前では引けず、押せるときだけ
    その段のインスタンスを普通に使う（発動時間の占有もそのまま）。
    """
    stage = wrath_axe_follow_up(simulator.state)
    if stage is not None:
        SkillAction(stage).schedule(simulator, simulator.state.time)


# ジョブ固有の手順（scenarios/rotation_script.py の compile_script に渡す）
EXTRA_STEPS = {
    "crimson": lambda: [Call(use_crimson_impact)],   # 派生したクリムゾンインパクトを押す
    "wrath_axe": lambda: [Call(press_wrath_axe_follow_up)],   # ラースアクスの続きの段を押す
    # 派生した最後の一撃だけを押す（「押す バーニングラッシュ」は、派生していれば最後の一撃の後にラッシュも押す）
    "final_strike": lambda: [Call(use_final_strike)],
}

GAUGE_FULL = ("resource_pct", "crimson_gauge", ">=", 1.0)
BOILING = ("boiling",)
FINAL_STRIKE_READY = ("final_strike_ready",)
PSYCHOSCOPE_NEARLY_READY = ("psychoscope", "<=", 1.25)

# ジョブ固有の条件（`compile_script(..., conditions=...)`）
CONDITIONS = {
    "boiling": lambda: (lambda simulator: crimson_boiling(simulator.state)),
    "final_strike_ready": lambda: (lambda simulator: final_strike_ready(simulator.state)),
}

# 表示（`format_condition` の names に混ぜる）
CONDITION_NAMES = {"boiling": "熱き戦意中", "final_strike_ready": "最後の一撃に派生中"}

# 最適化がローテーションへ挿し込む手順の候補（optimizer/ の Template.rotation_moves）
# 「ラーヴァの残りが1.5秒になるか、ラッシュが止まるまで待つ」（ラッシュの後の「待つ」の代わり）
RUSH_OR_STOPPED = (
    "or",
    ("remaining", "lava_impact", "<=", RUSH_UNTIL_LAVA_REMAINING),
    ("not", ("channeling", "burning_rush")),
)

# クロスラッシュ（ラッシュのダメージ+50%）が切れる直前で、付け直すクロスを撃てる
CROSS_RUSH_ENDING = (
    "and",
    ("effect_remaining", "cross_rush", "<=", 0.3),
    ("charges", "burning_cross", ">=", 1),
)
# 「クロスラッシュを付け直せるか、イグニッションが明けるまでラッシュを続ける」。クロスの次のチャージまでの
# 残りで止めると、クロスラッシュが切れている時間と、明けたイグニッションを待たせる時間ができる
RUSH_UNTIL_CROSS_RUSH_ENDS = (
    "or", CROSS_RUSH_ENDING, ("remaining", "ignition", "<=", 0.0),
)

# マスタリースキルを枠に入れたときに挿してみる手順（optimizer/ の Template.mastery_moves。
# 書いていないスキルは「押す」だけ）。ラースアクスは続きの段まで押す
MASTERY_MOVES = (
    ("wrath_axe", ((("press", "wrath_axe"), ("wrath_axe",), ("wrath_axe",), ("wrath_axe",)),)),
    ("burning_gear", ((("use", "burning_gear"),), (("press", "burning_gear"),))),
    ("twin_rush", ((("press", "twin_rush"),),)),
    ("axe_spiral", ((("press", "axe_spiral"),),)),
)

ROTATION_MOVES = (
    (("press", "blaze_axe"),),
    (("press", "burning_cross"),),
    (("press", "lava_impact"),),
    (("press", "vortex_impact"),),
    (("press", "blazing_swing"),),
    (("use", "ignition"),),
    (("crimson",),),
    (("final_strike",),),       # 炎舞一閃を取ったビルドでだけ試す（`Optimizer._rotation_neighbors`）
    (("imagines",),),
    (("press", "burning_rush"), ("wait", "lava_impact", RUSH_UNTIL_LAVA_REMAINING)),
    (("press", "burning_rush"), ("wait", "ignition", 0.0)),
    # ラッシュが払えなくなって止まったら、ラーヴァを待たずに次の手へ進む
    (("press", "burning_rush"), ("wait_until", RUSH_OR_STOPPED)),
    (("wait_until", RUSH_OR_STOPPED),),
    # アビリティ「クロスラッシュ」を取ったビルドでだけ試す（`Optimizer._rotation_neighbors`）
    (("press", "burning_rush"), ("wait_until", RUSH_UNTIL_CROSS_RUSH_ENDS)),
    (("wait_until", RUSH_UNTIL_CROSS_RUSH_ENDS),),
    # 条件で待つ（しきい値は最適化が動かす。書き方は scenarios/rotation_conditions.py）
    (("wait_until", ("resource", "frame_energy", ">=", 50)),),
    # 秒数だけ待つ（直前のラッシュは押しっぱなし。秒数は最適化が動かす）
    (("wait_seconds", 1.0),),
    (("wait_seconds", 3.0),),
    # 双炎型のマスタースキル（装備していなければ最適化が候補から外す）
    *(moves for _, group in MASTERY_MOVES for moves in group),
    # 熱き戦意で減るゲージを待つ（ラッシュを続けてゲージを払う形ではなく、待つだけ）
    (("wait_until", ("resource_pct", "crimson_gauge", "<=", 0.3)),),
    # 紅蓮の覚悟: 満タンのときに究極スキルを使うと熱き戦意に入る
    (("if", GAUGE_FULL, ("press", "vortex_impact")),),
    # 心相晶（夢幻アローレインなど）の固有効果が明ける少し前まで待つ（直前のラッシュは押しっぱなし）
    (("wait_until", PSYCHOSCOPE_NEARLY_READY),),
    # 通常攻撃キャンセル: 通常攻撃を押してすぐ次のスキルを押す（モーションは出ず、ステータスハーモニーの
    # 通常攻撃のスタックだけが付く）。最適化は通常攻撃の使用に効果のあるビルドでだけ試す（`Modifier.rewards_basic_use`）
    *((("basic_cancel", name),) for name in ("burning_cross", "blaze_axe", "burning_rush", "lava_impact")),
)

# マスタリースキル枠の候補（最適化が1つずつ差し替える。optimizer/ の Template.mastery_skills）
MASTERY_SKILLS = (
    "burning_rush", "lava_impact", "burning_cross", "ignition",
    "twin_rush", "wrath_axe", "axe_spiral", "burning_gear",
)

# 名前を書かずにスキルに頼る手順（そのスキルを外したらローテーションから取り除く）。
# ラースアクスの続きの段は、ラースアクスを外すと押せる段が無くなる
ROTATION_STEP_SKILLS = (("crimson", "lava_impact"), ("wrath_axe", "wrath_axe"),
                        ("final_strike", "burning_rush"))

# 最適化が手順に付けてみる条件の候補（("if", 条件, 手順) で包む。optimizer/ の
# Template.rotation_conditions）。付けた後の向きの反転（not）と、しきい値の増減は最適化が行う
ROTATION_CONDITIONS = (
    ("active", "ignition"),                          # イグニッションのバフ中
    ("buff", "ignition", ">", 3.0),                  # イグニッションのバフが3秒より多く残る
    ("remaining", "ignition", ">", 5.0),             # イグニッションがすぐには明けない
    # 次のクロスのチャージが表示で残り9秒以内に戻る（満タンなら常に真）。周回でクロスを2回押すと
    # チャージが足りず、後のクロスの「待つ」で止まる週が出る
    ("charge_remaining", "burning_cross", "<=", 9.0),
    ("resource", "frame_energy", ">=", 100),         # 霊火100以上
    ("resource", "frame_soul", ">=", 5),             # 炎魂5
    ("resource_pct", "crimson_gauge", ">=", 0.5),    # 炎舞ゲージ50%以上
    ("resource_pct", "hp", ">=", 0.5),               # HP50%以上
    ("channeling", "burning_rush"),                  # ラッシュの継続中（not で「止まった」）
    GAUGE_FULL,
    BOILING,
    PSYCHOSCOPE_NEARLY_READY,
    FINAL_STRIKE_READY,                              # 炎舞一閃を取ったビルドでだけ試す
    CROSS_RUSH_ENDING,                               # クロスラッシュを取ったビルドでだけ試す
)

# 「待つ」の対象に選べるスキル
ROTATION_WAIT_TARGETS = (
    "lava_impact", "ignition", "burning_cross", "blaze_axe", "vortex_impact",
    "twin_rush", "wrath_axe", "axe_spiral", "burning_gear",
)


def setup(simulator):
    """最適化の開始状態: すべてのリソースを上限まで（HP・霊火・炎魂・炎舞ゲージ・スタミナ）。

    熱き戦意（ゲージ満タンの次のダメージで入る）があり、開始のゲージで結果が大きく変わるので、仮に揃えた状態を
    既定にする。戦闘の条件の `start_<リソース>`（`optimizer/battle.py`）で上書きできる。ゲージが満タンなので、
    紅蓮の覚悟が無ければ最初のダメージで熱き戦意に入る。
    """
    resources = simulator.state.resources
    for name in [r.name for r in simulator.character.job.resources]:
        resource = resources.get(name)
        resource.current = resource.maximum


SETUP_LABEL = "すべてのリソースが100%"


def rotation(imagines=IMAGINES, script=ROTATION):
    """ローテーションを組む。`imagines` は装備しているイマジンの名前、`script` は手順の列（最適化が差し替える）。"""
    return compile_script(script, imagines, EXTRA_STEPS, conditions=CONDITIONS)


# 出発点のローテーション（プリセットの出発点。`optimizer/presets.py` の `PRESET`）。
# マスタリースキルはラーヴァの代わりにバーニングギア（maxroll の S4 の構成も同じ）。
# 上の標準ローテーション（ラーヴァ2回の後にイグニッションの残り2秒まで待つ）のままではラッシュが早く止まり、
# 3分間のうち約63秒は何も押していなかった。手で組んだ「イグニッション・バーニングギアを明けたら使い、
# クロスの次のチャージまでの残り1.5秒までラッシュを続ける」周回から、
# 映痕・アビリティ・ローテーションを最適化した結果（`optimize.py s4_twin_striker_crimson_320_3min
# --only abilities,imprints,rotation`。177.3M。1024本の平均）。クロスを2回続けて押し、次のチャージまでラッシュを続ける
START_ROTATION = RotationScript(
    steps=(
        ('use', 'burning_gear'),
        ('use', 'ignition'),
        ('imagines',),
        ('press', 'burning_cross'),
        ('press', 'burning_cross'),
        ('press', 'burning_rush'),
        ('wait_until', ('charge_remaining', 'burning_cross', '<=', 0.25)),
        ('use', 'burning_gear'),
        ('use', 'ignition'),
        ('if', ('active', 'ignition'), ('imagines',)),
        ('press', 'blaze_axe'),
        ('press', 'burning_cross'),
        ('press', 'burning_cross'),
        ('press', 'burning_rush'),
        ('wait_until', ('charge_remaining', 'burning_cross', '<=', 1.75)),
    ),
    loop_from=7,
)


# 最適化が、今のローテーションとは別に登ってみる出発点（optimizer/ の Template.rotation_starts）。
# 使えるものを順に押してラッシュを3秒続けるだけの素朴な周回を2周ぶん並べたもので、これ自体は良いローテーションではない。
# クロスは「即押し」（チャージが無ければ待たずに飛ばす）。「押す」クロスの周回からは1手ずつではこの形に届かない
_SKELETON_LAP = (
    ("use", "ignition"),
    ("use", "burning_gear"),
    ("press", "blaze_axe"),
    ("imagines",),
    ("use", "burning_cross"),
    ("press", "burning_rush"),
    ("wait_seconds", 3.0),
)
ROTATION_STARTS = (
    RotationScript(
        steps=(("use", "ignition"), ("use", "burning_gear"), ("imagines",)) + _SKELETON_LAP * 2,
        loop_from=3,
    ),
)


SCENARIO = Scenario(
    id="twin_striker_crimson",
    display_name="Twin Striker (Crimson・最適化のテンプレートの土台のビルド)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=60,
)
