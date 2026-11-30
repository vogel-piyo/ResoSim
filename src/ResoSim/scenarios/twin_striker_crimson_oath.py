"""炎舞に祈願心相晶・幻影因子・映痕を着けた例（**構成も数値も仮**。`s4_twin_striker_crimson_oath`）。

装備は以前ゲームで使っていた炎舞のビルド（装備を更新した後。以前の `twin_striker_crimson_geared_v2`）、
アビリティ・モジュールは `scenarios/twin_striker_crimson.py` と同じ。それにグローバル版の S4 ガイド（maxroll）の構成を
参考にして、心相儀・因子・映痕（`twin_striker_crimson.SELECTIONS`/`FACTORS`/`IMPRINTS`）を足したもの。

ローテーションは以前の1分間の実測で使っていたもの（エメラルドホーンが明けたらラッシュを止めてイマジン2つ・
ムークボスの単独使用は2回まで・イグニッションの残り2秒でバフが残っていればクリムゾンを先に押す）。
開始状態と対象もその実測に合わせてある: 炎魂0・炎舞ゲージ0・霊火0・HP100%で、新品の測定用ダミー
（`targets.MEASURED_TARGET`）を攻撃する。
"""

from dataclasses import replace

from engine.actions import Call, SkillAction, WaitUntil, When
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.battle_helpers import counter
from game_data.character_builder import CharacterBuilder
from game_data.equipment.equipment import make_equipment
from game_data.equipment.equipment_set import equipment_set
from game_data.factor_patterns.dream_arrow_rain import DREAM_ARROW_RAIN
from game_data.factors.factor_build import FactorBuild
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON
from scenarios import twin_striker_crimson as base
from scenarios.base_stat import BARE_STAT
from scenarios.rotation_script import (
    RotationScript,
    compile_script,
    imagine_expired,
    remaining,
    usable,
)
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET


STAT = replace(BARE_STAT, endurance=37_337)

EQUIPMENT = equipment_set(
    make_equipment("weapon", 270, kind="raid",
                   rare_stat="raid_crit_damage_up", gem="predator:sei"),
    make_equipment("head", 250, ("mastery",), kind="kyomou", series="genmu",
                   gem="clock_gazer"),
    make_equipment("body", 270, ("mastery",), kind="kyomou", series="genmu",
                   gem="clock_gazer"),
    make_equipment("arms", 250, ("mastery",), kind="kyomou", series="kyoshoku",
                   gem="clock_gazer"),
    make_equipment("legs", 250, ("mastery",), kind="kyomou", series="kyoshoku",
                   gem="clock_gazer"),
    make_equipment("earring", 260, ("fast", "crit", "mastery"),
                   gem="fire_kanikumo"),
    make_equipment("necklace", 260, ("versatility", "crit", "luck"),
                   rare_stat="atk_up", gem="fire_kanikumo"),
    make_equipment("ring", 260, ("crit", "fast", "versatility"),
                   rare_stat="attack_speed_up", gem="predator"),
    make_equipment("bracelet_left", 250, ("mastery",), kind="kyomou", series="kyoshoku",
                   gem="providence_eye:sei"),
    make_equipment("bracelet_right", 250, ("mastery",), kind="kyomou", series="kyoshoku",
                   gem="providence_eye"),
    make_equipment("charm", 240, ("crit", "fast", "mastery"),
                   rare_stat="atk_up", gem="providence_eye"),
)


def build_character(modules=True):
    builder = CharacterBuilder(
        job=TWIN_STRIKER_CRIMSON,
        pattern=DREAM_ARROW_RAIN,
        ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    )
    (
        builder
        .stat(STAT)
        .equipment(EQUIPMENT)
        .skill("muku_boss")
        .skill("emerald_horn")
        .skill("burning_rush")
        .skill("lava_impact")
        .skill("burning_cross")
        .skill("ignition")
        .ability(*base.FIRST_HALF_ABILITIES)
        .ability(*base.SECOND_HALF_ABILITIES)
    )
    for slot, level in base.REFINEMENT:
        builder.refinement(slot, level)
    if modules:
        for name, link_level in base.MODULES:
            builder.module(name, link_level)
    builder.apply_factor_build(FactorBuild(pattern=DREAM_ARROW_RAIN, selections=base.SELECTIONS))
    for name in base.FACTORS:
        builder.equip_factor(name)
    for spec in base.IMPRINTS:
        builder.imprint(spec)
    return builder.build()


HORN = "emerald_horn"
MUKU = "muku_boss"
_HORN_NOW = "_v2_horn_now"          # BattleState の動的属性: 今回エメラルドホーンを使うか
_MUKU_USES = "_v2_muku_uses"
MUKU_SOLO_USES = 2                  # ムークボスを単独で入れ直すのはこの回数まで


def _horn_now(simulator):
    return getattr(simulator.state, _HORN_NOW, False)


def _decide_horn(simulator):
    setattr(simulator.state, _HORN_NOW, imagine_expired(HORN)(simulator))


def _use_muku(simulator):
    SkillAction(MUKU).schedule(simulator, simulator.state.time)
    counter(simulator.state, _MUKU_USES).value += 1


def _muku_allowed(simulator):
    if not imagine_expired(MUKU)(simulator):
        return False
    return _horn_now(simulator) or counter(simulator.state, _MUKU_USES).value < MUKU_SOLO_USES


def refresh_imagines(*_):
    """切れたイマジンを入れ直す。ムークボスの単独使用は MUKU_SOLO_USES 回まで。"""
    return [
        Call(_decide_horn),
        When(_horn_now, SkillAction(HORN)),
        When(_muku_allowed, Call(_use_muku)),
    ]


def wait_for(target, seconds):
    """「待つ」。待っている間にエメラルドホーンが明けたら、ラッシュを止めてイマジンを2つ
    使い、ラッシュに戻ってから待ち直す（エメラルドホーンは80秒に1回なので1回ぶんで足りる）。"""
    left = remaining(target)

    def done(simulator):
        return left(simulator) <= seconds

    def interrupted(simulator):
        return _horn_now(simulator) and not done(simulator)

    return [
        WaitUntil(lambda s: done(s) or imagine_expired(HORN)(s)),
        Call(_decide_horn),
        When(_horn_now, SkillAction(HORN)),
        When(lambda s: _horn_now(s) and imagine_expired(MUKU)(s), Call(_use_muku)),
        WaitUntil(lambda s: not interrupted(s) or usable("burning_rush")(s)),
        When(interrupted, SkillAction("burning_rush")),
        WaitUntil(done),
    ]


EXTRA_STEPS = {
    **base.EXTRA_STEPS,
    "wait": wait_for,
    "imagines": refresh_imagines,
}

ROTATION = RotationScript(
    steps=(
        ("imagines",),
        ("use", "ignition"),
        ("press", "blaze_axe"),
        ("press", "burning_cross"),
        ("press", "lava_impact"),
        ("press", "burning_rush"),
        ("wait", "lava_impact", base.RUSH_UNTIL_LAVA_REMAINING),
        ("press", "blaze_axe"),
        ("press", "burning_cross"),
        ("press", "lava_impact"),
        ("press", "burning_rush"),
        ("wait", "ignition", base.IMAGINE_AT_IGNITION_REMAINING),
        ("imagines",),
        ("if", ("active", "ignition"), ("crimson",)),
        ("wait", "ignition", 0.0),
        ("use", "ignition"),
        ("press", "blaze_axe"),
        ("crimson",),
    ),
    loop_from=3,
)


def rotation(imagines=base.IMAGINES, script=ROTATION):
    return compile_script(script, imagines, EXTRA_STEPS)


def setup(simulator):
    """実測の開始状態: 炎魂0・炎舞ゲージ0・霊火0・HP100%（霊火だけ既定が満タンなので空にする）。"""
    simulator.state.resources.get("frame_energy").current = 0


SCENARIO = Scenario(
    id="s4_twin_striker_crimson_oath",
    display_name="Twin Striker (Crimson・夢幻アローレイン＋幻影因子＋映痕の例)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=60,
    target=MEASURED_TARGET,
)
