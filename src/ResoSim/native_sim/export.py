"""候補ビルド（`BuildSpec`）を Rust の戦闘（`native/`）が読む JSON に書き出す。

書き出すのは**ビルドの時点で Python が決めた値**だけ: 素のステータスに定数の効果を足した `WorkingStat` のひな形、
ジョブとシーズンの数、キャラクターの Modifier の並び（クラス名・上書きしているフック・属性）、スキルの属性、
開始状態のリソース、対象、ローテーションの手順。振る舞い（フック）は Rust 側に書いてある。

Modifier・スキルはクラス名と**属性の値**（クラスの定数とインスタンスの値。`props`）で書く。グレード・凸・ランクの違いは
数値だけのサブクラスなので、Rust は振る舞いのクラス（`behaviour`。MRO で最初に関数を定義しているクラス）で処理を選び、
数は `props` から読む。属性に出てくるクラス（スキルの `Buff` など）と、コードの中で作るクラス（`EXTRA_CLASSES`）は
`classes` にクラスの属性を書く（Rust が戦闘中にバフ・追加発動を作るときに使う）。

浮動小数は JSON の数（Python の repr＝最短で元に戻る表記）で書く。無限大は文字列 "inf"/"-inf"。
"""

import dataclasses
import enum
import json
import types
from functools import lru_cache

from engine.battle.battle_state import BattleState
from engine.modifier_sources import character_modifiers, is_constant_raw, overrides
from engine.simulator import Simulator
from engine.stat_calculator import StatCalculator
from game_data.skills.skill_grades import derived_class
from model.damage_context import NO_SKILL, DamageContext
from model.modifier import Modifier
from model.working_stat import WorkingStat

FORMAT_VERSION = 1

HOOKS = (
    "modify_raw", "modify_final", "modify_settled", "modify_active_raw", "modify_active_final", "on_hit", "on_cast",
    "on_resource_gain", "on_resource_spend", "on_battle_start", "on_kill",
)
SKILL_HOOKS = (
    "attacks_for", "hit_is_live", "cancelable_by", "activation_length", "costs_for", "can_use", "on_use", "on_activate",
    "on_finish", "on_channel_tick", "on_cancel", "on_channel_end",
)
OTHER_HOOKS = ("adjust_target_bonuses", "on_crimson_boiling", "on_crimson_boiling_end",
               "on_ignition_use", "on_ignition_buff", "eruption_stage_bonus", "axe_spiral_stamina_rate",
               "psychoscope_ready_time", "on_formless_rank_gain", "on_burning_gear_finish", "on_oni_bi_applied",
               "eruption_luck_bonus")

SKIP = object()


def qualname(cls):
    return f"{cls.__module__}.{cls.__qualname__}"


def behaviour_class(cls):
    """振る舞いを決めるクラス: MRO で最初に関数を自分で定義しているクラス（数値だけのサブクラスは親へ）。

    Python 3.14 は注釈を持つクラスに関数 `__annotate_func__` を付けるので、それは数えない。
    """
    for klass in cls.__mro__:
        if klass in (object, Modifier):
            break
        if any(isinstance(v, (types.FunctionType, classmethod, staticmethod, property))
               for k, v in klass.__dict__.items() if not k.startswith("__annotate")):
            return klass
    return cls


class _Encoder:
    def __init__(self):
        self.classes = {}       # qualname -> class（属性に出てきたもの）

    def value(self, v, depth=0):
        if depth > 8:
            return SKIP
        if isinstance(v, bool) or v is None or isinstance(v, str):
            return v
        if isinstance(v, int):
            return v
        if isinstance(v, float):
            if v != v:
                return "nan"
            if v in (float("inf"), float("-inf")):
                return "inf" if v > 0 else "-inf"
            return v
        if isinstance(v, enum.Enum):
            return self.value(v.value, depth + 1)
        if isinstance(v, type):
            if issubclass(v, Modifier):
                self.classes[qualname(v)] = v
            return {"$class": qualname(v)}
        if isinstance(v, (tuple, list, frozenset, set)):
            items = [self.value(x, depth + 1) for x in v]
            return [None if x is SKIP else x for x in items]
        if isinstance(v, dict):
            out = {}
            for k, x in v.items():
                ek = self.value(k, depth + 1)
                if ek is SKIP:
                    continue
                key = ek if isinstance(ek, str) else json.dumps(ek)
                ex = self.value(x, depth + 1)
                out[key] = None if ex is SKIP else ex
            return out
        if isinstance(v, Modifier):
            self.classes[qualname(type(v))] = type(v)
            return {"$instance": qualname(type(v)), "props": self.instance_props(v, depth + 1)}
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            out = {"$data": type(v).__name__}
            for f in dataclasses.fields(v):
                ex = self.value(getattr(v, f.name), depth + 1)
                out[f.name] = None if ex is SKIP else ex
            return out
        return SKIP

    def class_props(self, cls, depth=0):
        props, classes = _class_props(cls, depth)
        self.classes.update(classes)
        return dict(props)

    def _read_class_props(self, cls, depth):
        out = {}
        for klass in reversed(cls.__mro__):
            if klass in (object,):
                continue
            for k, v in klass.__dict__.items():
                if k.startswith("__") or isinstance(v, (types.FunctionType, classmethod, staticmethod, property)):
                    continue
                ev = self.value(v, depth)
                if ev is not SKIP:
                    out[k] = ev
        return out

    def instance_props(self, obj, depth=0):
        out = self.class_props(type(obj), depth)
        for k, v in getattr(obj, "__dict__", {}).items():
            if k.startswith("_character_modifiers"):
                continue
            ev = self.value(v, depth)
            if ev is not SKIP:
                out[k] = ev
        return out

    def describe_class(self, cls):
        return dict(_describe_class(cls))

    @staticmethod
    def _read_class(cls):
        return {
            "cls": qualname(cls),
            "behaviour": qualname(behaviour_class(cls)),
            "mro": [qualname(k) for k in cls.__mro__ if k not in (object,)],
            "hooks": [h for h in HOOKS + SKILL_HOOKS + OTHER_HOOKS if _overrides_hook(cls, h)],
            "constant_raw": bool(is_constant_raw_class(cls)),
            "affects_recast_speed": bool(getattr(cls, "affects_recast_speed", True)),
        }

    def describe(self, obj):
        out = self.describe_class(type(obj))
        out["props"] = self.instance_props(obj)
        return out


# クラスの属性は戦闘でも最適化でも変わらないので、クラスごとに1度だけ読む（書き出しの時間の大半がここだった）
@lru_cache(maxsize=None)
def _class_props(cls, depth):
    enc = _Encoder()
    return enc._read_class_props(cls, depth), enc.classes


@lru_cache(maxsize=None)
def _describe_class(cls):
    return _Encoder._read_class(cls)


def _overrides_hook(cls, hook):
    mine = getattr(cls, hook, None)
    if mine is None:
        return False
    base = getattr(Modifier, hook, None)
    if base is None:
        from game_data.skills.skill import Skill
        base = getattr(Skill, hook, None)
    return mine is not base


def is_constant_raw_class(cls):
    for klass in cls.__mro__:
        if "modify_raw" in klass.__dict__:
            return bool(klass.__dict__.get("constant_raw", False))
    return False


def _extra_classes():
    """コードの中で作る（属性に出てこない）クラス。Rust が戦闘中に作るときの数をここから読む。"""
    from game_data import allies
    from game_data.abilities import twin_striker_crimson as abilities
    from game_data.factor_patterns import battle_will, illusion_collapse, imagine_manifest
    from game_data.imagines import gold, imagine, new_s4, purple
    from game_data.factor_patterns import dream_arrow_rain as rain
    from game_data.job_passives import twin_striker_common as passives
    from game_data.modules import power_cores
    from game_data.skills import twin_striker_common as common
    from game_data.skills import twin_striker_crimson as crimson
    from game_data.abilities import twin_striker_formless as formless_abilities
    from game_data.equipment import equipment_series as series
    from game_data.job_passives import twin_striker_formless as formless_passives
    from game_data.skills import twin_striker_formless as formless
    from game_data.skills import twin_striker_formless_effects as formless_effects
    return [
        crimson.FlameSpin, crimson.FlameArea, crimson.CrimsonImpact, crimson.FinalStrike, crimson.Eruption,
        crimson.FlameAreaZone, crimson.LifestealBuff, crimson.Ignition, crimson.VortexImpact, crimson.Ignition.Buff, crimson.Ignition.FrameEnergyLead,
        crimson.VortexImpact.Buff, common.BurningGear.Buff, *common.WRATH_AXE_FOLLOW_UPS,
        abilities.CrossRushBuff, abilities.StarfireStack, abilities.RagingFlameEdge1Stack, abilities.EndingFlameBuff,
        passives.SpecialHitStack, power_cores.DamageAmpStack, power_cores.HpWaveStack,
        rain.DreamArrowS4, rain.LingeringBuff, rain.GaleBuff, rain.SpecialistBuff,
        rain.Lingering, rain.Gale, rain.Specialist, rain.Volley, rain.Raid, rain.ChasingArrows,
        battle_will.WillShock, battle_will.TenfoldRoar, battle_will.SixfoldQuake, illusion_collapse.IllusionImpact,
        illusion_collapse.ErosionBuff, imagine_manifest.BurstBuff,
        imagine.ImagineProc, new_s4.MoonCurse, new_s4.TonatiuhEcho, new_s4.StreamShadowBurst, gold.StormGoblinKing, purple.GoblinGuard,
        allies.InfiniteThoughtLateChant.LateChantDouble, allies.BeatPerformerResonance.ResonanceDouble,
        allies.BeatPerformerResonance.ResonanceOverload, allies.BeatPerformerFinale.FinaleBuff,
        # 双炎型
        formless_passives.FormlessRankBuff, formless.CrimsonBlow, formless.CrimsonBlowStage2,
        formless_effects.OniBi, formless_effects.FlareBurst, formless_effects.HellfireMeteorStrike,
        formless_abilities.CrimsonBlowDerive.Blaze, formless_abilities.EndingFlame.Buff, formless_abilities.Starfire.Stack,
        formless_abilities.FormlessCombo.Stack, series.FormlessGenmuTwoPiece.Stack, series.FormlessGenmuFourPiece.Buff,
        series.S4FormlessTwoPiece.Buff,
    ]


def _derived_skills():
    from game_data.skills import twin_striker_crimson as crimson, twin_striker_formless as formless
    return (crimson.CrimsonImpact, crimson.FlameArea, formless.CrimsonBlow, formless.CrimsonBlowStage2)


def _template(character):
    index = character_modifiers(character)
    context = DamageContext(battle_state=BattleState(), character=character, skill=NO_SKILL)
    return index, index.working_template or StatCalculator()._working_template(context, index)


def export_character(character, *, resources, target, duration, clock_from_first_hit, rotation, imagines, shadows=()):
    """キャラクターと戦闘の条件を辞書にする（`json.dumps` できる形）。

    `shadows` は影の評価（`optimizer/stat_weights.py`）の影のキャラクターの並び。ひな形と Modifier の並びを書き、
    影にだけある Modifier（武器改造の効果を足した影）は `modifiers` の後ろに足して `base_modifier_count` で分ける。
    """
    enc = _Encoder()
    index, template = _template(character)

    job = character.job
    season = job.season
    conv = character.stat_conversion
    modifiers = [enc.describe(m) for m in index.modifiers]
    position = {id(m): i for i, m in enumerate(index.modifiers)}
    base_count = len(modifiers)
    shadow_list = []
    for shadow in shadows:
        shadow_index, shadow_template = _template(shadow)
        for m in shadow_index.modifiers:
            if id(m) not in position:
                position[id(m)] = len(modifiers)
                modifiers.append(enc.describe(m))
        shadow_list.append({
            "template": {f.name: enc.value(getattr(shadow_template, f.name)) for f in dataclasses.fields(WorkingStat)},
            "modifiers": [position[id(m)] for m in shadow_index.modifiers],
        })
    skills = [position[id(s)] for s in character.skills or ()]
    # 味方が使うイマジン（味方の凸のイマジン。装備していないスキルとして渡す）
    from game_data.allies import AllyImagine
    ally_imagines = []
    for ally in character.allies or ():
        if isinstance(ally, AllyImagine):
            imagine = ally.IMAGINE(int(ally.refine))
            interval = ally.interval or (imagine.charge_time if imagine.max_charges > 1 else imagine.recast)
            ally_imagines.append({"ally": position[id(ally)], "imagine": enc.describe(imagine),
                                  "interval": interval, "start": ally.start, "strength": ally.STRENGTH})

    classes = {}
    pending = dict(enc.classes)
    for cls in _extra_classes():
        pending.setdefault(qualname(cls), cls)
    while pending:
        name, cls = pending.popitem()
        if name in classes:
            continue
        before = set(enc.classes)
        described = enc.describe_class(cls)
        described["props"] = enc.class_props(cls)
        classes[name] = described
        for new in set(enc.classes) - before:
            if new not in classes:
                pending[new] = enc.classes[new]

    # 派生スキル（ラーヴァ・スパイラルブロウのランクに従うもの）は、そのランクの値を元のクラスの名前で渡す
    for cls in _derived_skills():
        ranked = derived_class(character, cls)
        if ranked is not cls:
            classes[qualname(cls)]["props"] = enc.class_props(ranked)

    out = {
        "format": FORMAT_VERSION,
        "job": {
            "id": job.id,
            "damage_type": job.damage_type,
            "element": job.element,
            "main_stat": job.main_stat,
            "main_stat_rate": job.main_stat_rate,
            "fast_to_attack_speed": job.fast_to_attack_speed,
            "fast_to_chant_speed": job.fast_to_chant_speed,
            "mastery_element_bonus_rate": job.mastery_element_bonus_rate,
            "endurance_to_hp_rate": job.endurance_to_hp_rate,
        },
        "conversion": enc.value(dataclasses.asdict(conv)),
        "season": {
            "id": season.id,
            "defense_physical": season.defense_physical,
            "defense_magic": season.defense_magic,
            "season_defense": season.season_defense,
            "season_defense_denominator": season.season_defense_denominator,
            "uses_season_strength": season.uses_season_strength,
            "target_tags": [list(t) for t in season.target_tags],
            "flame_spin_overlap_drops": season.flame_spin_overlap_drops,
            "flame_spin_max_active": season.flame_spin_max_active,
            "flame_spin_lifetime": season.flame_spin_lifetime,
            "imagine_buff_delay": season.imagine_buff_delay,
        },
        "working_template": {f.name: enc.value(getattr(template, f.name)) for f in dataclasses.fields(WorkingStat)},
        "modifiers": modifiers,
        "base_modifier_count": base_count,
        "shadows": shadow_list,
        "skills": skills,
        "factor_modifiers": [position[id(m)] for m in character.factor_modifiers or ()],
        "factors": [position[id(m)] for m in character.factors or ()],
        "abilities": [position[id(m)] for m in character.abilities or ()],
        "equipment_modifiers": [position[id(m)] for m in character.equipment_modifiers or ()],
        "allies": [position[id(m)] for m in character.allies or ()],
        "ally_imagines": ally_imagines,
        "classes": classes,
        "resources": resources,
        "target": target,
        "duration": duration,
        "clock_from_first_hit": clock_from_first_hit,
        "rotation": rotation,
        "imagines": list(imagines),
        "consumables_present": bool(character.consumables),
    }
    return out


def _target_dict(target):
    if target is None:
        return None
    return {f.name: getattr(target, f.name) for f in dataclasses.fields(target)}


def export_spec(spec, shadow_deltas=(), character=None):
    """`BuildSpec` を JSON の文字列にする（`run_seeds` と同じ戦闘）。

    `shadow_deltas`（`((フィールド, 摂動量), ...)`）を渡すと、その影のキャラクター（`stat_weights.perturbed`）も書く。
    `character` を渡すと `spec` から組む代わりにそれを書く（一部の効果を抜いたキャラクター。`optimizer/dead_weight.py`）。
    """
    from optimizer.battle import START_COUNTS, effective_start_ratios
    from optimizer.spec import (
        battle_duration, battle_setup, battle_target, build_character, imagine_name, template,
    )

    tpl = template(spec.template)
    if character is None:
        character = build_character(spec)
    target = battle_target(spec, tpl)
    simulator = Simulator(character, seed=0, expected_damage=True, sample_events=True, target=target)
    setup = battle_setup(spec, tpl)
    if setup is not None:
        setup(simulator)
    resources = [
        {"name": d.name, "current": simulator.state.resources.get(d.name).current,
         "maximum": simulator.state.resources.get(d.name).maximum}
        for d in character.job.resources
    ]
    script = spec.rotation_script
    data = export_character(
        character,
        resources=resources,
        target=_target_dict(target),
        duration=battle_duration(spec, tpl),
        clock_from_first_hit=tpl.clock_from_first_hit,
        rotation={"steps": [list_of(s) for s in script.steps], "loop_from": script.loop_from},
        imagines=tuple(imagine_name(name) for name in spec.imagines),
        shadows=_shadows(character, shadow_deltas),
    )
    # 開始状態の双炎ランク（リソースではなくバフなので、Rust が戦闘の開始で付ける。`set_start_rank`）
    rank = effective_start_ratios(spec, tpl).get("formless_rank")
    if rank is not None:
        data["start_formless_rank"] = round(rank * START_COUNTS["formless_rank"])
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


def _shadows(character, deltas):
    if not deltas:
        return ()
    from optimizer.stat_weights import perturbed
    return [perturbed(character, name, amount) for name, amount in deltas]


def list_of(value):
    if isinstance(value, tuple):
        return [list_of(v) for v in value]
    return value
