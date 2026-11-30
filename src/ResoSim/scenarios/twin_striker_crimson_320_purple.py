"""S4 の炎舞・極320（金と紫）・3分間の実測（2026-11-20）を、実測で押した順と時刻のまま回すもの。

ビルドは測定時のビルド（`measured_builds/s4_crimson_3min_320_purple.json`。GUI のビルドの `spec` の形）をそのまま読む:
極320 の金と紫の装備（完成度はばらばら・ジェムなし）・心相晶ステータスハーモニー Lv13（分岐Aの力奏の章）・第六感X7 G2・
映痕 フレイムスピン4.48%・マスタリースキルはバーニングギア・イマジンはロローラ＋ムークボス・料理と薬なし・
対象は測定用のかかし（精鋭）・開始状態は炎舞ゲージ0（ほかは100%）。

**ローテーションは規則ではなく、実測で押した時刻の列**（`PRESSES`。時刻は実測の時刻＝最初のヒットからの秒）。
実測のヒット・バフの時刻から、押した時刻を次のように逆算した:
- ロローラ・ムークボス: 1ヒット目 − 0.87秒・1.67秒（発動からヒットまで）
- ブレイズアクス・バーニングクロス・ブレイズスイング・バーニングラッシュ: そのヒット（ラッシュは0.45秒より空いたら新しい使用、
  クロスは2ヒットの1つめ）− 計算での使用からヒットまで（0.433・0.626・0.278・0.055秒）
- イグニッション: 業炎の極意（Infernal Combo (Ultimate Hellfire)）の付いた時刻 − 0.42秒（発動の終わりに付くとみた。
  発動の始まりとすると、直後に押したブレイズアクスのヒットが実測より0.4秒ほど遅れる）
- バーニングギア: バフ（Wasteland's End）の付いた時刻 − 0.48秒（発動の終わりに付くとみた）
- 逆算した時刻の順が実測のヒットの順と食い違うところは、ヒットの順に並べた: 156.96秒のギアとラッシュは、ラッシュが157.020秒に1ヒット出てから
  ギアで止めている（ギアのバフの時刻から逆算した 156.961秒ではラッシュより先になる）ので、ラッシュを先に押す
各手は、その時刻になり、ほかのスキルの発動が終わっていて、リキャストが明けて使える（最大3秒待つ）ときに押す。
ラッシュは次の手を押すまで続ける（払えなくなれば先に止まる）。

**通常攻撃キャンセル**（`SWING_CANCELS`）: アクスとクロスの間でブレイズスイングを押してすぐクロスを押し、スイングのモーションを
出さずにステータスハーモニーの通常攻撃のスタックだけを得ている所が5回ある（48.8・92.1・114.9・170.0・179.0秒。
スイングのヒットが無いのに通常攻撃のスタック `Basic Attack (Stat Symphony)` が付いている）。スイングはスタックの付いた時刻 −0.04秒
（キャンセルしないスイングでは押してから0.03〜0.05秒後に付く）に押し、続くクロスは `PRESSES` の時刻か、スイングを
中止できるようになった時点（`BlazingSwing.CANCEL_MIN_GAP`）の遅い方に押す。

**バーニングチャージ（ブレイズアクスの命中時15%で、次のクロスが霊火0）は実測と同じアクスで発動させる**（`BURNING_CHARGE_AXES`。
実測は 56.91・126.55秒＝9回目・21回目のアクス。`Instant Flowing Splendor` のバフ）。乱数のままだと別の場面で発動し、
霊火の足りないクロスが出ずに HP 吸収が切れ、ラッシュを HP で払い続けて HP50% を切って止まる区間ができた。
"""

from pathlib import Path

from engine.actions import SkillAction, WaitUntil
from engine.rotation.rotation import Rotation
from scenarios.rotation_script import usable
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

# 押した時刻の列で、スキルが使えるようになるまで待つ上限（秒）
PRESS_WAIT_LIMIT = 3.0

BUILD_JSON = (
    Path(__file__).resolve().parent / "measured_builds" / "s4_crimson_3min_320_purple.json"
)

# 実測の時刻0（最初のヒット＝ロローラの1ヒット目）。シミュレーションはロローラを押した時刻が0
FIRST_HIT = 0.87

# バーニングチャージが発動したブレイズアクス（何回目のアクスか。1始まり）
BURNING_CHARGE_AXES = (9, 21)

# 通常攻撃キャンセルの通常攻撃のスタックが付いた時刻（実測の時刻）。どれも直後の手はクロス
SWING_CANCELS = (48.818, 92.128, 114.891, 170.023, 179.038)
# スイングを押してから通常攻撃のスタックが付くまで（キャンセルしないスイングの実測 0.03〜0.05秒）
SWING_STACK_LAG = 0.04

# (実測の時刻で押した時刻, スキル)
PRESSES = (
    (-0.87, "lolora"), (-0.222, "muku_boss"), (0.556, "burning_gear"), (1.028, "ignition"), (1.497, "blaze_axe"),
    (2.179, "burning_cross"), (2.911, "burning_rush"), (8.113, "blaze_axe"), (8.825, "burning_cross"),
    (9.566, "burning_rush"), (16.884, "blaze_axe"), (17.767, "burning_cross"), (18.65, "burning_rush"),
    (25.09, "blaze_axe"), (25.873, "burning_cross"), (26.616, "burning_rush"), (32.902, "blaze_axe"),
    (33.635, "blazing_swing"), (33.933, "burning_rush"), (38.28, "blaze_axe"), (39.05, "lolora"),
    (39.696, "muku_boss"), (40.325, "burning_gear"), (40.786, "ignition"), (41.175, "blaze_axe"),
    (41.867, "burning_cross"), (42.619, "burning_rush"), (48.054, "blaze_axe"), (48.765, "burning_cross"),
    (49.497, "burning_rush"), (56.48, "blaze_axe"), (57.243, "burning_cross"), (57.976, "burning_rush"),
    (63.691, "blaze_axe"), (64.485, "burning_cross"), (65.216, "burning_rush"), (68.408, "blaze_axe"),
    (69.206, "blazing_swing"), (69.509, "burning_rush"), (75.41, "blaze_axe"), (76.217, "burning_cross"),
    (76.918, "burning_rush"), (78.211, "ignition"), (78.74, "muku_boss"), (79.358, "burning_gear"),
    (79.897, "blaze_axe"), (80.587, "lolora"), (81.474, "burning_cross"), (82.159, "blaze_axe"),
    (82.85, "burning_rush"), (91.373, "blaze_axe"), (92.156, "burning_cross"), (92.898, "burning_rush"),
    (99.219, "blaze_axe"), (99.926, "burning_cross"), (100.671, "burning_rush"), (109.109, "blaze_axe"),
    (110.06, "blazing_swing"), (110.525, "burning_rush"), (114.138, "blaze_axe"), (115.096, "burning_cross"),
    (115.791, "burning_rush"), (115.998, "ignition"), (116.467, "blaze_axe"), (117.248, "burning_rush"),
    (118.04, "burning_gear"), (118.65, "blaze_axe"), (119.43, "burning_rush"), (126.112, "blaze_axe"),
    (126.804, "burning_cross"), (127.547, "burning_rush"), (134.409, "blaze_axe"), (135.206, "burning_cross"),
    (135.944, "burning_rush"), (140.64, "blaze_axe"), (141.368, "blazing_swing"), (141.619, "blazing_swing"),
    (142.014, "burning_rush"), (146.434, "blaze_axe"), (147.296, "burning_cross"), (148.037, "burning_rush"),
    (154.708, "ignition"), (155.35, "blaze_axe"), (156.224, "burning_cross"), (156.965, "burning_rush"),
    (156.965, "burning_gear"), (157.561, "blaze_axe"), (158.362, "burning_rush"), (159.704, "blaze_axe"),
    (160.344, "lolora"), (161.03, "muku_boss"), (161.833, "burning_cross"), (162.566, "burning_rush"),
    (169.267, "blaze_axe"), (169.981, "burning_cross"), (170.723, "burning_rush"), (178.203, "blaze_axe"),
    (179.156, "burning_cross"), (179.898, "burning_rush"),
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
        """バーニングチャージを実測と同じアクス（`BURNING_CHARGE_AXES`）でだけ発動させる。"""

        def on_hit(self, context, result, simulator):
            if context.skill.name != self.SOURCE_SKILL:
                return
            axes = counter(context.battle_state, "_replay_blaze_axe_hits")
            axes.value += 1
            if round(axes.value) not in BURNING_CHARGE_AXES:
                return
            target = equipped_skill(simulator.character, "burning_cross")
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


def _idle(simulator):
    """ほかのスキルの発動（チャネル以外）が終わっている。"""
    from engine.battle.activity import ActivityKind
    activity = simulator.state.activity
    return activity is None or activity.kind is not ActivityKind.CAST


def _idle_or_cancelable(skill):
    """ほかのスキルの発動が終わっているか、発動中のスイングを `skill` で中止できる（通常攻撃キャンセル）。"""
    def check(simulator):
        activity = simulator.state.activity
        if _idle(simulator):
            return True
        return activity.skill.cancelable_by(simulator, activity, simulator.character.skill(skill))
    return check


def _presses():
    """`PRESSES` に通常攻撃キャンセルのスイングを足した (押す時刻, スキル, 直前のスイングを中止して押すか) の列。

    スイングは、スタックの時刻の0.3秒前より後に押した最初のクロスの直前に入れる（クロスの逆算した時刻が
    スイングより少し早いことがある）。"""
    cancels = [when - SWING_STACK_LAG for when in SWING_CANCELS]
    presses = []
    for when, skill in PRESSES:
        if cancels and skill == "burning_cross" and when > cancels[0] - 0.3:
            presses.append((cancels.pop(0), "blazing_swing", False))
            presses.append((when, skill, True))
        else:
            presses.append((when, skill, False))
    assert not cancels, "通常攻撃キャンセルの後にクロスが無い"
    return presses


def rotation():
    actions = []
    for when, skill, cancels_swing in _presses():
        at = when + FIRST_HIT
        ready = _idle_or_cancelable(skill) if cancels_swing else _idle
        actions.append(WaitUntil(
            lambda simulator, at=at, ready=ready: simulator.state.time >= at - 1e-9 and ready(simulator), poll=0.01,
        ))
        actions.append(WaitUntil(usable(skill), poll=0.01, timeout=PRESS_WAIT_LIMIT))
        actions.append(SkillAction(skill, interrupt=cancels_swing))
    return Rotation(actions)


SCENARIO = Scenario(
    id="s4_twin_striker_crimson_320_purple",
    display_name="Twin Striker (Crimson, S4・極320 金紫・3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=MEASURED_TARGET,
)
