"""S4 の双炎型・極320（金）・3分間の実測（2026-12-14）を、実測で押した順と時刻のまま回すもの。

ビルドは測定時のビルド（`measured_builds/s4_formless_3min_320.json`）: 装備（武器は S2 の蒼海140・ほかは極320 の金・完成度100・ジェムは通常）・
精錬・モジュール・心相晶 累勢ブラスト Lv64・第六感X1/X2・特異点X2（どれも G2）・イマジンはムークスカウト＋ブラックランドフォックスは
測定時のもの。マスタリースキルはツインラッシュ G0・ラースアクス G0・アクススパイラル G3（264%）・バーニングギア G6（ゲーム内で確認）。
アビリティは霊火回帰・イラプション［破攻］・無上の戦域・焚攻・幸運の連刃・燃焼加速・流星火・烈焔・イラプション［極意］・双炎［連撃］・
イラプション［幸運］で、残りはそこへ行く通り道（ちょうど39ノードで、組み方は1通り）。映痕・料理・薬なし。

**対象は測定用のかかしと同じ最大HP・10%で無敵のライン**（攻撃してくるかかし Elite Guardian Dummy。満タンから始まり、
HP の減りの合計 1,597,531＝90%。自分は被弾していない）。

**この測定はバフの付いた時刻の記録がダメージより0.47秒早い**（`BUFF_LOG_OFFSET`。ムークスカウト・ブラックランドフォックス・
バーニングギア・累勢ブラストのバフは、付いた時刻に0.45〜0.50秒を足すと消えた時刻までちょうど効果時間）。

**ローテーションは実測で押した順と時刻**（`PRESSES`。時刻は実測の時刻＝最初のヒットからの秒。押す時刻の決め方は
`twin_striker_crimson_320_gold.py` と同じ）。目印は
- `hit`: その手の最初のヒット（ブレイズスイングはその段の最初のヒット、クリムゾンブロウは段ごと、ラースアクスの続きの段は段ごと）
- `end`: バーニングギアのバフ（Wasteland's End）が付いた時刻（発動の終わり）
- `imagine`: イマジンのバフ（ムークスカウト Power of Muku・ブラックランドフォックス Mastery Specialization）が付いた時刻
`wrath_axe+` はラースアクスの続きの段（`press_wrath_axe_follow_up`）、`crimson_blow` はクリムゾンブロウ（派生していれば1段目、
押せる間は2段目。`use_crimson_blow`）。各手は、その時刻になり、ほかのスキルの発動が終わっていて、使えるとき（最大3秒待つ）に押す。
アクススパイラルは次の手を押すまで続ける（スタミナが尽きれば先に止まる）。
**ブレイズスイングの次の手は、スイングの段のヒットが出ていれば段の途中で押す**（スイングを中止する。実測で、2段目のヒットが1つだけで
アクススパイラル、3段目のヒットが2つだけで4段目が出ている。`BlazingSwing.cancelable_by`）。

**ヒットの無いアクススパイラル**（スタミナ回復停止のバフ Axe Wind Block Stamina Regen が付いたのにヒットが出ていないもの。4回）も
押した手に入れてある（目印 `use`＝そのバフの付いた時刻＋`BUFF_LOG_OFFSET`）。次の手はその発動中（1ヒット目より前）に押して中止する
（`AxeSpiral.cancelable_by`）。51.554秒のものは次の手が1.7秒後で、ほかのスキルを押さずに止めているので、1ヒット目の直前で止める
（`cancel`。止めた時刻は分からない）。

**クリムゾンブロウへの派生は計算の規則のまま**（双炎ランクの獲得6回・バーニングギアの発動の終わり）。測定の前に獲得していた数だけ
開始時に数えておく（`RANK_GAINS_AT_START`）。以前はこの規則が実測と合わず、派生を実測の手で起こしていたが、クリムゾンブロウを
スパイラルブロウと同じスキルとして数え、ヒットの無いアクススパイラルも獲得に数えると、Soaring Flame の27回がすべて計算と
0.4秒以内で合う（`FormlessRank` の docstring）。
"""

from pathlib import Path

from engine.actions import Call, SkillAction, WaitUntil
from engine.rotation.rotation import Rotation
from scenarios import twin_striker_crimson_320_gold as gold
from scenarios.rotation_script import usable
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

BUILD_JSON = Path(__file__).resolve().parent / "measured_builds" / "s4_formless_3min_320.json"

# バフの記録がダメージの記録より早い秒数
BUFF_LOG_OFFSET = 0.47

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine。省略は hit])。end/imagine の時刻は BUFF_LOG_OFFSET を足したもの
PRESSES = (
    (0.0, "spiral_blow"), (0.574, "twin_rush"), (1.004, "axe_spiral", "use"), (1.459, "twin_rush"), (2.108, "crimson_blow"),
    (3.06, "crimson_blow"), (3.564, "axe_spiral", "use"), (4.107, "spiral_blow"), (4.884, "burning_gear", "end"), (5.425, "muku_scout", "imagine"),
    (6.117, "blackland_fox", "imagine"), (6.439, "wrath_axe"), (7.022, "axe_spiral"), (9.347, "crimson_blow"),
    (9.938, "twin_rush"), (10.568, "crimson_blow"), (11.189, "spiral_blow"), (11.753, "blazing_swing"),
    (11.914, "blazing_swing"), (12.487, "twin_rush"), (12.97, "blazing_swing"), (13.131, "blazing_swing"),
    (13.948, "wrath_axe"), (14.368, "wrath_axe+"), (15.091, "wrath_axe+"), (15.608, "wrath_axe+"),
    (16.418, "axe_spiral"), (18.568, "crimson_blow"), (19.335, "crimson_blow"), (19.888, "twin_rush"),
    (20.48, "spiral_blow"), (20.973, "blazing_swing"), (21.385, "axe_spiral"), (21.568, "wrath_axe"),
    (21.969, "wrath_axe+"), (22.702, "wrath_axe+"), (23.356, "wrath_axe+"), (23.91, "twin_rush"),
    (24.765, "axe_spiral"), (26.706, "crimson_blow"), (27.592, "crimson_blow"), (28.415, "spiral_blow"),
    (29.297, "twin_rush"), (29.712, "wrath_axe"), (30.033, "wrath_axe+"), (30.908, "wrath_axe+"),
    (31.472, "wrath_axe+"), (32.125, "spiral_blow"), (32.769, "crimson_blow"), (33.652, "axe_spiral"),
    (36.094, "burning_gear", "end"), (36.496, "crimson_blow"), (37.22, "twin_rush"), (37.737, "wrath_axe"),
    (38.143, "wrath_axe+"), (38.958, "wrath_axe+"), (39.37, "wrath_axe+"), (40.024, "spiral_blow"),
    (40.597, "crimson_blow"), (41.311, "crimson_blow"), (42.033, "twin_rush"), (43.08, "axe_spiral"),
    (45.141, "spiral_blow"), (45.794, "blazing_swing"), (45.954, "blazing_swing"), (46.508, "blazing_swing"),
    (47.081, "wrath_axe"), (47.417, "wrath_axe+"), (48.227, "wrath_axe+"), (48.699, "wrath_axe+"),
    (49.272, "twin_rush"), (49.775, "spiral_blow"), (50.328, "crimson_blow"), (51.132, "crimson_blow"),
    (51.554, "axe_spiral", "use"), (51.554, "cancel"), (53.254, "spiral_blow"), (53.808, "blazing_swing"), (53.969, "blazing_swing"), (54.793, "axe_spiral"),
    (56.853, "wrath_axe"), (57.175, "wrath_axe+"), (58.06, "wrath_axe+"), (58.633, "wrath_axe+"),
    (59.286, "spiral_blow"), (59.839, "twin_rush"), (60.441, "crimson_blow"), (61.398, "crimson_blow"),
    (61.961, "twin_rush"), (62.634, "spiral_blow"), (63.681, "axe_spiral"), (66.036, "wrath_axe"),
    (66.439, "wrath_axe+"), (67.325, "wrath_axe+"), (67.807, "wrath_axe+"), (68.624, "burning_gear", "end"),
    (68.852, "crimson_blow"), (69.515, "twin_rush"), (70.157, "crimson_blow"), (70.827, "spiral_blow"),
    (71.806, "axe_spiral"), (73.787, "blazing_swing"), (74.029, "blazing_swing"), (74.452, "spiral_blow"),
    (75.116, "twin_rush"), (75.62, "wrath_axe"), (75.987, "wrath_axe+"), (76.695, "wrath_axe+"),
    (77.167, "wrath_axe+"), (77.811, "crimson_blow"), (78.533, "crimson_blow"), (79.178, "spiral_blow"),
    (79.819, "blazing_swing"), (80.301, "axe_spiral"), (82.291, "twin_rush"), (83.104, "spiral_blow"),
    (83.908, "blazing_swing"), (84.158, "wrath_axe"), (84.501, "wrath_axe+"), (85.233, "wrath_axe+"),
    (85.714, "wrath_axe+"), (86.605, "muku_scout", "imagine"), (87.317, "blackland_fox", "imagine"),
    (87.876, "axe_spiral"), (89.896, "crimson_blow"), (90.471, "twin_rush"), (91.166, "crimson_blow"),
    (91.857, "spiral_blow"), (92.421, "twin_rush"), (92.913, "wrath_axe"), (93.246, "wrath_axe+"),
    (94.12, "wrath_axe+"), (94.683, "wrath_axe+"), (95.488, "axe_spiral"), (97.776, "crimson_blow"),
    (98.584, "crimson_blow"), (99.227, "twin_rush"), (99.79, "spiral_blow"), (100.584, "burning_gear", "end"),
    (100.857, "crimson_blow"), (101.671, "crimson_blow"), (102.255, "wrath_axe"), (102.567, "wrath_axe+"),
    (103.386, "wrath_axe+"), (103.854, "wrath_axe+"), (104.568, "axe_spiral"), (106.74, "spiral_blow"),
    (107.234, "twin_rush"), (108.2, "twin_rush"), (108.853, "blazing_swing"), (109.014, "blazing_swing"),
    (109.666, "spiral_blow"), (110.14, "wrath_axe"), (110.496, "wrath_axe+"), (111.185, "wrath_axe+"),
    (111.668, "wrath_axe+"), (112.552, "axe_spiral"), (114.352, "crimson_blow"), (115.157, "crimson_blow"),
    (115.962, "spiral_blow"), (116.446, "twin_rush"), (116.999, "blazing_swing"), (117.251, "blazing_swing"),
    (117.664, "blazing_swing"), (118.639, "blazing_swing"), (119.284, "axe_spiral"), (121.096, "spiral_blow"),
    (121.665, "twin_rush"), (122.058, "wrath_axe"), (122.621, "wrath_axe+"), (123.425, "wrath_axe+"),
    (123.979, "wrath_axe+"), (124.626, "crimson_blow"), (125.537, "crimson_blow"), (126.18, "spiral_blow"),
    (127.065, "axe_spiral"), (129.219, "twin_rush"), (129.942, "spiral_blow"), (130.584, "blazing_swing"),
    (130.745, "blazing_swing"), (131.298, "blazing_swing"), (131.549, "wrath_axe"), (131.872, "wrath_axe+"),
    (132.837, "wrath_axe+"), (133.34, "wrath_axe+"), (134.014, "blazing_swing"), (134.864, "burning_gear", "end"),
    (135.292, "axe_spiral"), (137.493, "crimson_blow"), (138.289, "crimson_blow"), (138.942, "spiral_blow"),
    (139.505, "twin_rush"), (140.23, "twin_rush"), (140.643, "wrath_axe"), (141.045, "wrath_axe+"),
    (141.84, "wrath_axe+"), (142.322, "wrath_axe+"), (143.046, "axe_spiral"), (144.867, "crimson_blow"),
    (145.67, "crimson_blow"), (146.312, "spiral_blow"), (146.805, "twin_rush"), (147.447, "blazing_swing"),
    (147.608, "blazing_swing"), (148.091, "blazing_swing"), (149.057, "blazing_swing"), (149.299, "wrath_axe"),
    (149.7, "wrath_axe+"), (150.515, "wrath_axe+"), (150.987, "wrath_axe+"), (151.71, "axe_spiral"),
    (153.893, "spiral_blow"), (154.635, "twin_rush"), (155.19, "crimson_blow"), (156.014, "crimson_blow"),
    (156.649, "blazing_swing"), (156.9, "blazing_swing"), (157.152, "spiral_blow"), (157.796, "blazing_swing"),
    (157.957, "blazing_swing"), (158.53, "blazing_swing"), (158.852, "wrath_axe"), (159.254, "wrath_axe+"),
    (160.058, "wrath_axe+"), (160.63, "wrath_axe+"), (161.104, "axe_spiral", "use"), (161.596, "twin_rush"), (162.4, "spiral_blow"),
    (163.073, "blazing_swing"), (163.234, "blazing_swing"), (163.798, "axe_spiral"),
    (166.776, "muku_scout", "imagine"), (167.546, "blackland_fox", "imagine"), (168.114, "burning_gear", "end"),
    (168.386, "crimson_blow"), (169.271, "twin_rush"), (170.035, "crimson_blow"), (170.478, "wrath_axe"),
    (170.8, "wrath_axe+"), (171.675, "wrath_axe+"), (172.107, "spiral_blow"), (172.679, "wrath_axe+"),
    (173.424, "axe_spiral"), (175.486, "twin_rush"), (176.059, "crimson_blow"), (176.862, "crimson_blow"),
    (177.505, "spiral_blow"), (177.918, "wrath_axe"), (178.251, "wrath_axe+"), (179.055, "wrath_axe+"),
    (179.478, "wrath_axe+"), (180.071, "twin_rush"),
)


def _spec(build_json=None):
    import json
    from webapp.builds import spec_from_json
    with open(build_json or BUILD_JSON, encoding="utf-8") as handle:
        return spec_from_json(json.load(handle))


def build_character(build_json=None):
    from optimizer.spec import build_character as build
    return build(_spec(build_json))


# 最初のヒットの前に獲得していた双炎ランクの数（クリムゾンブロウへの派生の数え）。最初の派生（1.004秒のヒットの無いアクススパイラル）が
# 6回目になる数。測定の前の操作は記録に無い
RANK_GAINS_AT_START = 4


def setup(simulator, build_json=None, rank_gains=RANK_GAINS_AT_START):
    from game_data.abilities.twin_striker_formless import RANK_GAINS_KEY
    from game_data.battle_helpers import counter
    from optimizer.battle import setup as battle_setup
    from optimizer.spec import template
    spec = _spec(build_json)
    apply = battle_setup(spec, template(spec.template))
    if apply is not None:
        apply(simulator)
    counter(simulator.state, RANK_GAINS_KEY).value = rank_gains


def _skill(simulator, name):
    """押したときに出るスキル（続きの段・派生は今の状態で決まる）。"""
    from game_data.skills.twin_striker_common import WRATH_AXE_FOLLOW_UPS, wrath_axe_follow_up
    from game_data.skills.twin_striker_formless import (
        CrimsonBlow, CrimsonBlowStage2, crimson_blow_follow_up_ready,
    )
    state = simulator.state
    if name == "wrath_axe+":
        return wrath_axe_follow_up(state) or WRATH_AXE_FOLLOW_UPS[0]()
    if name == "crimson_blow":
        if crimson_blow_follow_up_ready(state):
            return CrimsonBlowStage2()
        return CrimsonBlow()
    return simulator.character.skill(name)


def _first_hit_at(simulator, skill):
    """押してから最初のヒットまでの発動時間に対する割合・遅れ（ブレイズスイングは次に出る段）。"""
    attacks = skill.attacks
    if skill.name == "blazing_swing":
        from game_data.skills.twin_striker_common import _combo_state
        combo = _combo_state(simulator.state, len(skill.STAGES))
        previous = simulator.state.last_pressed
        index = (combo.index + 1) % len(skill.STAGES) if getattr(previous, "name", None) == skill.name else 0
        attacks = skill.STAGES[index]
    return attacks


def lead_time(simulator, name, anchor):
    """押してから目印までの計算の秒（今の速度で）。"""
    if anchor == "imagine":
        return gold.IMAGINE_BUFF_LAG
    if anchor == "use":
        return 0.0
    skill = _skill(simulator, name)
    timing = simulator.timing.for_skill(simulator, skill)
    if anchor == "end":
        return timing.use_delay + timing.activation_time
    attacks = _first_hit_at(simulator, skill)
    if attacks and attacks[0].at is not None:
        return timing.use_delay + min(a.at for a in attacks) * timing.activation_time
    first_delay = attacks[0].delay if attacks else 0.0
    return timing.use_delay + timing.activation_time + timing.hit_delay + first_delay


def _measured_now(simulator, presses=None):
    """今の実測の時刻（最初のヒットからの秒）。最初のヒットより前は、最初の手を押した時刻から数えた見込み。"""
    first = simulator.result.first_hit_time
    if first is None:
        when, name, *anchor = (presses or PRESSES)[0]
        first = lead_time(simulator, name, *(anchor or ["hit"])) - when
    return simulator.state.time - first


def _swing_hit_landed(simulator):
    """発動中のブレイズスイングの段のヒットが出た後（次の手でスイングを中止して押せる）。"""
    from engine.battle.activity import ActivityKind
    from game_data.skills.twin_striker_common import BlazingSwing, _combo_state
    activity = simulator.state.activity
    if activity is None or activity.kind is not ActivityKind.CAST or not isinstance(activity.skill, BlazingSwing):
        return False
    combo = _combo_state(simulator.state, len(BlazingSwing.STAGES))
    return simulator.state.time >= combo.first_hit_time - 1e-9


def _axe_spiral_casting(simulator):
    """アクススパイラルの1ヒット目より前（発動中）。ほかのスキルで中止できる（`AxeSpiral.cancelable_by`）。"""
    from engine.battle.activity import ActivityKind
    from game_data.skills.twin_striker_common import AxeSpiral
    activity = simulator.state.activity
    return activity is not None and activity.kind is ActivityKind.CAST and isinstance(activity.skill, AxeSpiral)


def _ready(simulator, after_swing, after_hitless_axe=False):
    """ほかのスキルの発動が終わっている。スイングの後なら、スイングの段のヒットが出ていればよい（中止して押す）。
    ヒットの無いアクススパイラルの後なら、その発動中（1ヒット目より前）に押して中止する。"""
    return (gold.idle(simulator) or (after_swing and _swing_hit_landed(simulator))
            or (after_hitless_axe and _axe_spiral_casting(simulator)))


def _cancel_before_first_hit(simulator):
    """アクススパイラルの1ヒット目の直前に中止する（ほかのスキルを押さずに止めた。`PRESSES` の "cancel"）。"""
    if _axe_spiral_casting(simulator):
        simulator.activity_manager.cancel(simulator, "other_skill")


def _axe_first_hit_near(simulator):
    activity = simulator.state.activity
    if not _axe_spiral_casting(simulator):
        return True
    timing = simulator.timing.for_skill(simulator, activity.skill)
    return simulator.state.time >= activity.start_time + timing.activation_time - 0.02


def _crimson_blow_pressable(simulator):
    from game_data.skills.twin_striker_formless import crimson_blow_follow_up_ready, crimson_blow_ready
    return crimson_blow_ready(simulator.state) or crimson_blow_follow_up_ready(simulator.state)


def rotation(presses=None):
    """押した時刻の列（既定はこの測定の `PRESSES`）を押すローテーション。"""
    presses = presses or PRESSES
    from game_data.skills.twin_striker_formless import use_crimson_blow
    from scenarios.twin_striker_formless import press_wrath_axe_follow_up

    actions = []
    after_swing = False
    after_hitless_axe = False
    for when, name, *anchor in presses:
        anchor = anchor[0] if anchor else "hit"
        if name == "cancel":
            actions.append(WaitUntil(_axe_first_hit_near, poll=0.01))
            actions.append(Call(_cancel_before_first_hit))
            after_swing = after_hitless_axe = False
            continue
        actions.append(WaitUntil(
            lambda sim, when=when, name=name, anchor=anchor, after_swing=after_swing, after_axe=after_hitless_axe:
                _measured_now(sim, presses) >= when - lead_time(sim, name, anchor) - 1e-9
                and _ready(sim, after_swing, after_axe),
            poll=0.01,
        ))
        if name == "wrath_axe+":
            actions.append(Call(press_wrath_axe_follow_up))
        elif name == "crimson_blow":
            actions.append(WaitUntil(_crimson_blow_pressable, poll=0.01, timeout=gold.PRESS_WAIT_LIMIT))
            actions.append(Call(use_crimson_blow))
        else:
            actions.append(WaitUntil(usable(name), poll=0.01, timeout=gold.PRESS_WAIT_LIMIT))
            # スイング・ヒットの無いアクススパイラルの後は、その発動を中止して押す（interrupt。発動の終わりまで待たない）
            actions.append(SkillAction(name, interrupt=after_swing or after_hitless_axe))
        after_swing = name == "blazing_swing"
        after_hitless_axe = name == "axe_spiral" and anchor == "use"
    return Rotation(actions)


SCENARIO = Scenario(
    id="s4_twin_striker_formless_320",
    display_name="Twin Striker (Formless, S4・極320 金・3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=MEASURED_TARGET,
)
