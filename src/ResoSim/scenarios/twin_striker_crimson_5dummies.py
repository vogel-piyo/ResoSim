"""S4 の炎舞・極320（金と紫）・かかし5体・3分間の実測（2026-11-23）を、実測で押した順と時刻のまま回すもの。

ビルドは測定時のビルド（`measured_builds/s4_crimson_3min_5dummies.json`。GUI のビルドの `spec` の形）をそのまま読む:
極320 の金と紫の装備（完成度はばらばら・ジェムなし）・心相晶ステータスハーモニー Lv26（分岐A 力奏の章・分岐B 余韻残響）・
第六感X7 G2・恒常性X1 G2・映痕 フレイムスピン4.48%×2/3.84%/2.72%・祈願ダメージ1.4%・火属性攻撃力72・マスタリースキルはバーニングギア・
イマジンはイゴレウス＋ヘヴンスカイ・料理と薬なし・対象はかかし5体（`FIVE_DUMMIES`。精鋭ではない）・開始状態は炎舞ゲージ0・炎魂0（ほかは100%）。
S4炎舞3分320紫（`twin_striker_crimson_320_purple.py`）との違いは、イマジン・心相晶のレベルと分岐B・恒常性X1・映痕・装備の一部・対象。

**この測定はバフの記録がダメージの記録より1.21秒早い**（`BUFF_LOG_OFFSET`。アクスのHP吸収のバフ・クロスラッシュのバフが、
320紫 ではヒットと同じ時刻なのに、この測定では35回・30回とも1.16〜1.31秒前に記録されている。戦闘の最初から最後まで一定）。
バフから読んだ時刻（`PRESSES` の `end`/`imagine`）はこの分を足してある。**早いのは付いた時刻だけで、消えた時刻はダメージと同じ時計**
（クロスラッシュのバフ Flowing Splendor Rotation は、記録の消えた時刻が次のクロスを押した時刻とちょうど同じ。ヘヴンスカイ・イゴレウスのバフは
付いた時刻に1.21秒を足すと、消えた時刻までちょうど20秒）。

**ローテーションは規則ではなく、実測で押した順と時刻**（`PRESSES`。時刻は実測の時刻＝最初のヒットからの秒）。各手は「目印」の時刻から、
**押す時点の速度での**計算の長さを引いた時刻に押す（320紫は秒を固定で引いていたが、この測定はイマジン・ギアで攻撃速度が大きく変わる）:
- `hit`（ブレイズアクス・バーニングクロス・バーニングラッシュ）: 最初のヒットの時刻 − 計算での使用→最初のヒット
  （ラッシュは0.45秒より空いたら新しい使用、クロスは2ヒットの1つめ）
- `end`（イグニッション・バーニングギア）: 業炎の極意（Infernal Combo (Ultimate Hellfire)）・ギアのバフ（Wasteland's End）の付いた時刻
  − 計算の発動時間（発動の終わりに付くとみた。320紫と同じ）
- `imagine`（イゴレウス・ヘヴンスカイ）: バフ（Arcane! Rift Recoil (Crit Boost)・Azure Gale）の付いた時刻 − 0.54秒
  （320紫のムークボスで、押してから会心アップのバフが付くまでが0.54秒だった。計算はバフを押した時点で付ける）。
  開幕は ヘヴンスカイ → イゴレウス → ギア → アクス がちょうど0.70秒（イマジンの発動時間）ずつでつながる
各手は、その時刻になり、ほかのスキルの発動が終わっていて、リキャストが明けて使える（最大3秒待つ）ときに押す。
ラッシュは次の手を押すまで続ける（払えなくなれば先に止まる）。

**バーニングチャージは実測と同じアクスで発動させる**（`BURNING_CHARGE_AXES`。何回目のアクスで何体ぶん付いたか）。霊火0のクロスのバフ
（Instant Flowing Splendor）15件は、ずれを直すとすべてアクスの命中と±0.05秒以内で重なる（3回目と17回目のアクスは2件ずつ）。

"""

from pathlib import Path

from engine.actions import SkillAction, WaitUntil
from engine.rotation.rotation import Rotation
from scenarios.rotation_script import usable
from scenarios.scenario import Scenario
from scenarios.targets import FIVE_DUMMIES

# 押した時刻の列で、スキルが使えるようになるまで待つ上限（秒）
PRESS_WAIT_LIMIT = 3.0

BUILD_JSON = (
    Path(__file__).resolve().parent / "measured_builds" / "s4_crimson_3min_5dummies.json"
)

# 押してからイマジンのバフが付くまで（320紫のムークボス）
IMAGINE_BUFF_LAG = 0.54

# バフの記録がダメージの記録より早い秒数
BUFF_LOG_OFFSET = 1.21

# バーニングチャージが発動したブレイズアクス（何回目のアクスか。1始まり）→ 付いた数（当たった敵ごとの抽選）
BURNING_CHARGE_AXES = {3: 2, 5: 1, 8: 1, 10: 1, 12: 1, 13: 1, 17: 2, 23: 1, 24: 1, 31: 1, 32: 1, 33: 1, 34: 1}

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine。省略は hit])。end/imagine の時刻は BUFF_LOG_OFFSET を足したもの
PRESSES = (
    (-0.849, "heaven_sky", "imagine"), (-0.159, "igoleus", "imagine"), (0.379, "burning_gear", "end"),
    (0.725, "blaze_axe"), (1.17, "ignition", "end"), (1.691, "burning_cross"), (1.772, "burning_rush"),
    (4.791, "blaze_axe"), (5.444, "burning_cross"), (5.524, "burning_rush"), (9.497, "blaze_axe"),
    (10.132, "burning_cross"), (10.223, "burning_rush"), (13.693, "blaze_axe"), (14.266, "burning_cross"),
    (14.446, "burning_rush"), (18.024, "blaze_axe"), (18.677, "burning_cross"), (18.859, "burning_rush"),
    (22.932, "blaze_axe"), (23.735, "burning_cross"), (23.897, "burning_rush"), (28.865, "blaze_axe"),
    (29.498, "burning_rush"), (33.559, "burning_gear", "end"), (34.021, "igoleus", "imagine"), (34.553, "blaze_axe"),
    (35.081, "ignition", "end"), (35.589, "burning_cross"), (35.77, "burning_rush"), (40.087, "blaze_axe"),
    (40.742, "burning_cross"), (40.831, "burning_rush"), (43.908, "blaze_axe"), (44.673, "burning_cross"),
    (44.764, "burning_rush"), (48.928, "blaze_axe"), (49.742, "burning_cross"), (49.832, "burning_rush"),
    (54.124, "blaze_axe"), (54.948, "burning_cross"), (55.108, "burning_rush"), (59.615, "blaze_axe"),
    (60.449, "burning_cross"), (60.549, "burning_rush"), (65.055, "blaze_axe"), (65.807, "burning_cross"),
    (65.978, "burning_rush"), (68.759, "burning_gear", "end"), (69.221, "igoleus", "imagine"),
    (69.7, "ignition", "end"), (70.082, "blaze_axe"), (70.836, "burning_cross"), (70.926, "burning_rush"),
    (78.618, "blaze_axe"), (79.422, "heaven_sky", "imagine"), (80.054, "burning_cross"), (80.234, "burning_rush"),
    (86.794, "blaze_axe"), (87.529, "burning_cross"), (87.61, "burning_rush"), (91.941, "blaze_axe"),
    (92.615, "burning_cross"), (92.696, "burning_rush"), (96.496, "blaze_axe"), (97.381, "burning_rush"),
    (100.427, "blaze_axe"), (101.321, "burning_cross"), (101.401, "burning_rush"), (102.21, "burning_gear", "end"),
    (102.616, "blaze_axe"), (103.081, "ignition", "end"), (103.2, "burning_rush"), (105.584, "blaze_axe"),
    (106.339, "burning_cross"), (106.445, "burning_rush"), (114.447, "blaze_axe"), (115.205, "burning_cross"),
    (115.281, "burning_rush"), (120.614, "blaze_axe"), (121.375, "burning_cross"), (121.459, "burning_rush"),
    (125.722, "blaze_axe"), (126.477, "burning_cross"), (126.665, "burning_rush"), (131.526, "blaze_axe"),
    (132.171, "burning_rush"), (134.414, "blaze_axe"), (135.168, "burning_cross"), (135.34, "burning_rush"),
    (137.06, "burning_gear", "end"), (137.682, "igoleus", "imagine"), (138.141, "ignition", "end"),
    (138.523, "blaze_axe"), (138.774, "burning_rush"), (140.574, "blaze_axe"), (141.307, "burning_cross"),
    (141.408, "burning_rush"), (148.831, "blaze_axe"), (149.594, "burning_cross"), (149.684, "burning_rush"),
    (158.225, "blaze_axe"), (158.959, "burning_cross"), (159.14, "burning_rush"), (160.648, "blaze_axe"),
    (161.412, "heaven_sky", "imagine"), (162.135, "burning_cross"), (162.216, "burning_rush"), (166.674, "blaze_axe"),
    (167.409, "burning_cross"), (167.51, "burning_rush"), (170.299, "ignition", "end"), (170.711, "blaze_axe"),
    (171.319, "burning_gear", "end"), (171.777, "burning_cross"), (171.948, "burning_rush"), (175.295, "blaze_axe"),
    (176.039, "burning_cross"), (176.129, "burning_rush"),
)


def _spec():
    import json
    from webapp.builds import spec_from_json
    with open(BUILD_JSON, encoding="utf-8") as handle:
        return spec_from_json(json.load(handle))


def _replay_burning_charge():
    from game_data.abilities.twin_striker_crimson import BurningCharge
    from game_data.skills.twin_striker_crimson import grant_free_burning_cross
    from game_data.battle_helpers import counter, equipped_skill

    class ReplayBurningCharge(BurningCharge):
        """バーニングチャージを実測と同じアクス（`BURNING_CHARGE_AXES`）で、同じ数だけ発動させる。"""

        def on_hit(self, context, result, simulator):
            if context.skill.name != self.SOURCE_SKILL:
                return
            axes = counter(context.battle_state, "_replay_blaze_axe_hits")
            axes.value += 1
            target = equipped_skill(simulator.character, "burning_cross")
            for _ in range(BURNING_CHARGE_AXES.get(round(axes.value), 0)):
                simulator.state.recasts.grant_charge(target, simulator.state.time)
                grant_free_burning_cross(simulator.state)

    return ReplayBurningCharge()


def build_character():
    from dataclasses import replace
    from game_data.abilities.twin_striker_crimson import BurningCharge
    from optimizer.spec import build_character as build

    character = build(_spec())
    abilities = tuple(
        _replay_burning_charge() if type(ability) is BurningCharge else ability for ability in character.abilities
    )
    assert abilities != character.abilities, "バーニングチャージを取っていない"
    return replace(character, abilities=abilities)


def setup(simulator):
    from optimizer.battle import setup as battle_setup
    from optimizer.spec import template
    spec = _spec()
    apply = battle_setup(spec, template(spec.template))
    if apply is not None:
        apply(simulator)


# 最初のヒット（ヘヴンスカイ）より前は、ヘヴンスカイを押した時刻（0）から最初のヒットまでの見込みで実測の時刻に直す
FIRST_HIT_GUESS = 0.849 + IMAGINE_BUFF_LAG


def _measured_now(simulator):
    """今の実測の時刻（最初のヒットからの秒）。"""
    first = simulator.result.first_hit_time
    return simulator.state.time - (first if first is not None else FIRST_HIT_GUESS)


def _idle(simulator):
    """ほかのスキルの発動（チャネル以外）が終わっている。"""
    from engine.battle.activity import ActivityKind
    activity = simulator.state.activity
    return activity is None or activity.kind is not ActivityKind.CAST


def lead_time(simulator, name, anchor):
    """押してから目印（`hit`＝最初のヒット・`end`＝発動の終わり・`imagine`＝イマジンのバフ）までの計算の秒（今の速度で）。"""
    if anchor == "imagine":
        return IMAGINE_BUFF_LAG
    skill = simulator.character.skill(name)
    timing = simulator.timing.for_skill(simulator, skill)
    if anchor == "end":
        return timing.use_delay + timing.activation_time
    attacks = skill.attacks
    if attacks and attacks[0].at is not None:
        return timing.use_delay + attacks[0].at * timing.activation_time
    first_delay = attacks[0].delay if attacks else 0.0
    return timing.use_delay + timing.activation_time + timing.hit_delay + first_delay


def rotation():
    actions = []
    for entry in PRESSES:
        when, skill = entry[0], entry[1]
        anchor = entry[2] if len(entry) > 2 else "hit"
        actions.append(WaitUntil(
            lambda sim, when=when, skill=skill, anchor=anchor:
                _measured_now(sim) >= when - lead_time(sim, skill, anchor) - 1e-9 and _idle(sim),
            poll=0.01,
        ))
        actions.append(WaitUntil(usable(skill), poll=0.01, timeout=PRESS_WAIT_LIMIT))
        actions.append(SkillAction(skill))
    return Rotation(actions)


SCENARIO = Scenario(
    id="s4_twin_striker_crimson_5dummies",
    display_name="Twin Striker (Crimson, S4・極320 金紫・かかし5体・3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=FIVE_DUMMIES,
)
