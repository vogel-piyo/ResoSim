"""S4 の炎舞・極320（金）・3分間の実測（2026-12-04）を、実測で押した順と時刻のまま回すもの。

ビルドは測定時のビルド（`measured_builds/s4_crimson_3min_320_gold.json`。GUI のビルドの `spec` の形）をそのまま読む:
極320 の金の装備（完成度100・ジェムは通常）・精錬 Lv25〜30・心相晶ステータスハーモニー Lv50・第六感X7/X4・クラス防御X2・特異点X4・
恒常性X1（どれも G2）・映痕はフレイムスピン10個・火属性攻撃力4個・祈願ダメージ・祈願防御無視・マスタリースキルはバーニングギア・
イマジンはイゴレウス＋ヘヴンスカイ・料理と薬なし・開始状態はすべてのリソースが100%（S4 のテンプレートのまま。実測も最初のヒットで熱き戦意に入っている）。
S4炎舞3分5体（`twin_striker_crimson_5dummies.py`）とのおもな違いは、装備（すべて金・完成度100）・心相晶のレベル・因子・映痕・対象。

**対象は測定用のかかしと同じ最大HP・無敵のラインで、削れた状態から始まる**（`GUARDIAN_DUMMY`）。この測定のかかしは攻撃してくる
かかし（Elite Guardian Dummy。攻撃は味方のシールドファイターが受けていて、自分は被弾していない）で、最初の4ヒットで HP が
444,268 → 177,503（＝1,775,030 の10%）まで減り、以後は減っていない。祈り強度（記録は SeasonLv 100・Strength 4675）の補正・
祈願防御力は掛けない（1ヒットの値は掛けない計算と±2%で合う）。イゴレウスの範囲攻撃は近くにいたもう1体のかかし
（Elite Enemy Training Dummy）にも4回当たっている（1.75M。計算は1体だけ）。

**この測定はバフの付いた時刻の記録がダメージの記録より0.59秒早い**（`BUFF_LOG_OFFSET`。アクスのHP吸収のバフ（Frenzied Slash Life Steal）は
29回とも命中の0.55〜0.64秒前、クロスラッシュのバフ（Flowing Splendor Rotation）は26回とも1ヒット目の0.54〜0.64秒前。消えた時刻はずれていない——
イグニッション・ギア・イゴレウスのバフは、付いた時刻に0.59秒を足すと消えた時刻までちょうど効果時間）。バフから読む時刻にはこの分を足してある。

**ローテーションは実測で押した順と時刻**（`PRESSES`。時刻は実測の時刻＝最初のヒットからの秒）。各手は目印の時刻から、
**押す時点の速度での**計算の長さを引いた時刻に押す（5体の測定と同じ）:
- `hit`（ブレイズアクス・バーニングクロス・バーニングラッシュ・ヴォルテクスインパクト・ブレイズスイング・最初のヘヴンスカイ）: 最初のヒットの時刻
  − 計算での使用→最初のヒット（ラッシュは0.45秒より空いたら新しい使用、クロスは2ヒットの1つめ）
- `end`（イグニッション・バーニングギア）: 業炎の極意（Infernal Combo (Ultimate Hellfire)）・ギアのバフ（Wasteland's End）の付いた時刻 − 計算の発動時間
- `imagine`（イゴレウス・2回目からのヘヴンスカイ）: バフ（Arcane! Rift Recoil (Crit Boost)・Azure Gale）の付いた時刻 − 0.54秒
- `cancel`（通常攻撃キャンセルのブレイズスイング）: 通常攻撃のスタック（Basic Attack (Stat Symphony)）の付いた時刻 − 0.04秒に押し、
  次の手はスイングを中止して押す（320紫 と同じ）。スタックはおよそ5秒ごとに付き直す（前のスタックの5.0秒後に付いたものは押していない）。
  95.14秒の1回だけはクロスの後・ラッシュの前に押している
開幕は ヘヴンスカイ → ヴォルテクスインパクト → アクス → イグニッション → イゴレウス → クロス → ギア → ラッシュ で、ビルドのローテーション
（「切れたイマジンを入れ直す」の前にアクス・イグニッション）と同じ順。
各手は、その時刻になり、ほかのスキルの発動が終わっていて、リキャストが明けて使える（最大3秒待つ）ときに押す。
ラッシュは次の手を押すまで続ける（払えなくなれば先に止まる）。

**バーニングチャージは実測と同じアクスで発動させる**（`BURNING_CHARGE_AXES`。霊火0のクロスのバフ Instant Flowing Splendor の5件は、
ずれを直すとどれもアクスの命中と±0.04秒以内で重なる）。
"""

from pathlib import Path

from engine.actions import SkillAction, WaitUntil
from engine.battle.target import Target
from engine.rotation.rotation import Rotation
from scenarios.rotation_script import usable
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

# 押した時刻の列で、スキルが使えるようになるまで待つ上限（秒）
PRESS_WAIT_LIMIT = 3.0

BUILD_JSON = (
    Path(__file__).resolve().parent / "measured_builds" / "s4_crimson_3min_320_gold.json"
)

# 押してからイマジンのバフが付くまで（320紫のムークボス）
IMAGINE_BUFF_LAG = 0.54

# スイングを押してから通常攻撃のスタックが付くまで（320紫）
SWING_STACK_LAG = 0.04

# バフの記録がダメージの記録より早い秒数
BUFF_LOG_OFFSET = 0.59

# 攻撃してくるかかし（測定用のかかしと同じ最大HP・10%で無敵）。最初のヒットの前は 444,268（25%）まで削れていた
GUARDIAN_DUMMY = Target(
    max_hp=MEASURED_TARGET.max_hp,
    invulnerable_ratio=MEASURED_TARGET.invulnerable_ratio,
    initial_ratio=444_268 / MEASURED_TARGET.max_hp,
    season_defense=MEASURED_TARGET.season_defense,
    rank=MEASURED_TARGET.rank,
)

# バーニングチャージが発動したブレイズアクス（何回目のアクスか。1始まり）→ 付いた数
BURNING_CHARGE_AXES = {4: 1, 15: 1, 19: 1, 23: 1, 25: 1}

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine/cancel。省略は hit])。end/imagine/cancel の時刻は BUFF_LOG_OFFSET を足したもの
PRESSES = (
    (0.0, "heaven_sky"), (0.402, "vortex_impact"), (2.583, "blaze_axe"), (3.052, "ignition", "end"),
    (3.553, "igoleus", "imagine"), (4.213, "burning_cross"), (4.542, "burning_gear", "end"), (4.624, "burning_rush"),
    (6.585, "blaze_axe"), (7.148, "burning_cross"), (7.318, "burning_rush"),
    (11.579, "blaze_axe"), (11.812, "blazing_swing", "cancel"), (12.232, "burning_cross"), (12.412, "burning_rush"),
    (19.281, "blaze_axe"), (19.924, "burning_cross"), (20.086, "burning_rush"),
    (21.614, "blaze_axe"), (21.882, "blazing_swing", "cancel"), (22.338, "burning_cross"), (22.509, "burning_rush"),
    (29.146, "blaze_axe"), (29.708, "blazing_swing"), (29.789, "blazing_swing"), (30.361, "burning_cross"),
    (30.863, "burning_rush"),
    (39.111, "blaze_axe"), (39.563, "ignition", "end"), (40.153, "igoleus", "imagine"), (40.662, "burning_gear", "end"),
    (40.722, "burning_rush"),
    (41.386, "blaze_axe"), (41.622, "blazing_swing", "cancel"), (42.181, "burning_cross"), (42.342, "burning_rush"),
    (47.754, "blaze_axe"), (47.962, "blazing_swing", "cancel"), (48.549, "burning_cross"), (48.629, "burning_rush"),
    (56.021, "blaze_axe"), (56.312, "blazing_swing", "cancel"), (56.865, "burning_cross"), (57.026, "burning_rush"),
    (66.017, "blaze_axe"), (66.292, "blazing_swing", "cancel"), (66.751, "burning_cross"), (66.933, "burning_rush"),
    (75.631, "blaze_axe"), (76.343, "igoleus", "imagine"), (76.842, "ignition", "end"), (77.152, "burning_gear", "end"),
    (77.31, "burning_rush"),
    (78.034, "blaze_axe"), (78.342, "blazing_swing", "cancel"), (78.838, "burning_cross"), (79.02, "burning_rush"),
    (84.46, "blaze_axe"), (85.163, "heaven_sky", "imagine"), (85.837, "burning_cross"), (85.918, "burning_rush"),
    (92.174, "blaze_axe"), (92.837, "burning_cross"), (93.008, "burning_rush"),
    (94.385, "blaze_axe"), (95.028, "burning_cross"), (95.143, "blazing_swing", "cancel"), (95.209, "burning_rush"),
    (101.538, "blaze_axe"), (101.802, "blazing_swing", "cancel"), (102.262, "burning_cross"), (102.433, "burning_rush"),
    (110.938, "blaze_axe"), (111.423, "ignition", "end"), (111.872, "burning_gear", "end"), (111.984, "burning_rush"),
    (112.959, "blaze_axe"), (113.773, "burning_cross"), (113.854, "burning_rush"),
    (114.89, "blaze_axe"), (115.112, "blazing_swing", "cancel"), (115.693, "burning_cross"), (115.774, "burning_rush"),
    (121.672, "blaze_axe"), (121.992, "blazing_swing", "cancel"), (122.487, "burning_cross"), (122.577, "burning_rush"),
    (130.38, "blaze_axe"), (130.682, "blazing_swing", "cancel"), (131.185, "burning_cross"), (131.286, "burning_rush"),
    (140.122, "blaze_axe"), (140.855, "burning_cross"), (141.026, "burning_rush"),
    (142.203, "blaze_axe"), (142.697, "blazing_swing"), (143.259, "burning_cross"), (143.34, "burning_rush"),
    (150.117, "blaze_axe"), (150.642, "ignition", "end"), (151.147, "igoleus", "imagine"), (151.907, "burning_cross"),
    (152.242, "burning_gear", "end"), (152.319, "burning_rush"),
    (152.973, "blaze_axe"), (153.606, "burning_cross"), (153.777, "burning_rush"),
    (159.65, "blaze_axe"), (159.992, "blazing_swing", "cancel"), (160.476, "burning_cross"), (160.556, "burning_rush"),
    (167.797, "blaze_axe"), (168.484, "heaven_sky", "imagine"), (168.742, "blazing_swing", "cancel"),
    (169.245, "burning_cross"), (169.335, "burning_rush"),
    (177.289, "blaze_axe"), (177.611, "blazing_swing"), (178.103, "burning_cross"), (178.184, "burning_rush"),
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


def _measured_now(simulator):
    """今の実測の時刻（最初のヒットからの秒）。最初のヒット（ヘヴンスカイ）より前は、ヘヴンスカイを押した時刻（0）から数えた見込み。"""
    first = simulator.result.first_hit_time
    if first is None:
        first = lead_time(simulator, "heaven_sky", "hit")
    return simulator.state.time - first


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


def lead_time(simulator, name, anchor):
    """押してから目印（`hit`＝最初のヒット・`end`＝発動の終わり・`imagine`＝イマジンのバフ・`cancel`＝通常攻撃のスタック）までの
    計算の秒（今の速度で）。"""
    if anchor == "imagine":
        return IMAGINE_BUFF_LAG
    if anchor == "cancel":
        return SWING_STACK_LAG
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
    cancels_swing = False
    for entry in PRESSES:
        when, skill = entry[0], entry[1]
        anchor = entry[2] if len(entry) > 2 else "hit"
        ready = _idle_or_cancelable(skill) if cancels_swing else _idle
        actions.append(WaitUntil(
            lambda sim, when=when, skill=skill, anchor=anchor, ready=ready:
                _measured_now(sim) >= when - lead_time(sim, skill, anchor) - 1e-9 and ready(sim),
            poll=0.01,
        ))
        actions.append(WaitUntil(usable(skill), poll=0.01, timeout=PRESS_WAIT_LIMIT))
        actions.append(SkillAction(skill, interrupt=cancels_swing))
        cancels_swing = anchor == "cancel"
    return Rotation(actions)


SCENARIO = Scenario(
    id="s4_twin_striker_crimson_320_gold",
    display_name="Twin Striker (Crimson, S4・極320 金・3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=GUARDIAN_DUMMY,
)
