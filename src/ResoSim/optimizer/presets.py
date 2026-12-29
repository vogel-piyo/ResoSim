"""最適化の対象（テンプレート）と、出発点・条件の組（プリセット）。

テンプレートは「最適化で動かさないもの」——ジョブ・因子パターン・アビリティツリー・
素のステータス・モジュール（とローテーションの組み方・既定の手順）。プリセットはそこに出発点のビルドと
装備レベルの上限などを足したもので、`python optimize.py <プリセット名>` で選ぶ。

テンプレート・プリセットの名前（`s4_twin_striker_crimson` など）は、保存したビルド・ジョブ・ローテーションのプールが
名前で引くので、シーズンを畳み込んだ後も変えていない。
"""

from dataclasses import dataclass, field, replace

from game_data.imagines.registry import imagine_names
from optimizer.spec import (
    BuildSpec, PieceSpec, Template, factor_capacities, register_template, template,
)
from scenarios import twin_striker_crimson as crimson
from scenarios import twin_striker_formless as formless
from scenarios.formless_auto_assist import AUTO_SKILLS
from scenarios.rotation_script import RotationScript
from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE
from game_data.ability_patterns.twin_striker_formless import TWIN_STRIKER_FORMLESS_ABILITY_TREE
from game_data.factor_patterns.dream_arrow_rain import DREAM_ARROW_RAIN
from game_data.factor_patterns.element_symphony import ELEMENT_SYMPHONY
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_CRIMSON as CRIMSON_JOB
from game_data.jobs.twin_striker_formless import TWIN_STRIKER_FORMLESS as FORMLESS_JOB


# 開始状態はすべてのリソースが100%（`crimson.setup`）。戦闘の条件の start_<リソース> で変えられる。
# 恒常性・クラス防御の枠は心相儀のノードが与える
TWIN_STRIKER_CRIMSON = register_template(Template(
    name="s4_twin_striker_crimson",
    job=CRIMSON_JOB,
    factor_pattern=DREAM_ARROW_RAIN,
    ability_pattern=TWIN_STRIKER_CRIMSON_ABILITY_TREE,
    stat=crimson.STAT,
    refinement=crimson.REFINEMENT,
    modules=crimson.MODULES,
    module_items=crimson.MODULE_ITEMS,
    rotation=crimson.rotation,
    rotation_script=crimson.ROTATION,
    rotation_moves=crimson.ROTATION_MOVES,
    rotation_wait_targets=crimson.ROTATION_WAIT_TARGETS,
    rotation_conditions=crimson.ROTATION_CONDITIONS,
    rotation_starts=crimson.ROTATION_STARTS,
    mastery_skills=crimson.MASTERY_SKILLS,
    mastery_moves=crimson.MASTERY_MOVES,
    rotation_step_skills=crimson.ROTATION_STEP_SKILLS,
    setup=crimson.setup,
    start_label=crimson.SETUP_LABEL,
    duration=60,
    # イマジン枠の候補は全種（レア度・凸はプリセットの `imagine_rarities`/`imagine_refines`）
    imagines=imagine_names(),
))

# 同じビルドを3分間の戦闘で評価する（戦闘時間だけが違う。ローテーションのプールも別のファイルになる）
TWIN_STRIKER_CRIMSON_180 = register_template(replace(
    TWIN_STRIKER_CRIMSON, name="s4_twin_striker_crimson_180", duration=180,
))


# 双炎型（`scenarios/twin_striker_formless.py`）。素のステータス・精錬・モジュールは炎舞と同じ。
# 心相晶はステータスハーモニー（maxroll の S4 の推奨）
TWIN_STRIKER_FORMLESS = register_template(Template(
    name="s4_twin_striker_formless",
    job=FORMLESS_JOB,
    factor_pattern=ELEMENT_SYMPHONY,
    ability_pattern=TWIN_STRIKER_FORMLESS_ABILITY_TREE,
    stat=formless.STAT,
    refinement=formless.REFINEMENT,
    modules=formless.MODULES,
    module_items=formless.MODULE_ITEMS,
    rotation=formless.rotation,
    rotation_script=formless.ROTATION,
    rotation_moves=formless.ROTATION_MOVES,
    rotation_wait_targets=formless.ROTATION_WAIT_TARGETS,
    rotation_conditions=formless.ROTATION_CONDITIONS,
    mastery_skills=formless.MASTERY_SKILLS,
    mastery_moves=formless.MASTERY_MOVES,
    rotation_step_skills=formless.ROTATION_STEP_SKILLS,
    setup=formless.setup,
    start_label=formless.SETUP_LABEL,
    start_defaults=formless.START_DEFAULTS,
    duration=60,
    imagines=imagine_names(),
))

TWIN_STRIKER_FORMLESS_180 = register_template(replace(
    TWIN_STRIKER_FORMLESS, name="s4_twin_striker_formless_180", duration=180,
))


# ---- 因子パターン（祈願心相晶）の差し替え ---------------------------------
# テンプレートは因子パターンを1つ持つので、パターンごとのテンプレートを `<テンプレート>@<パターン>` の
# 名前で作っておく（ワーカープロセスは名前で引くので、import の時点で全部登録する）。

BASE_TEMPLATES = (
    TWIN_STRIKER_CRIMSON, TWIN_STRIKER_CRIMSON_180, TWIN_STRIKER_FORMLESS, TWIN_STRIKER_FORMLESS_180,
)


def pattern_template_name(base_name, pattern_id):
    return f"{base_name}@{pattern_id}"


def base_template_name(name):
    """`s4_twin_striker_crimson@battle_will` → `s4_twin_striker_crimson`（パターンを差し替えていなければそのまま）。"""
    return name.split("@", 1)[0]


for _base in BASE_TEMPLATES:
    for _pattern in _base.job.season.factor_patterns:
        if _pattern is _base.factor_pattern:
            continue
        register_template(replace(
            _base, name=pattern_template_name(_base.name, _pattern.id),
            factor_pattern=_pattern, extra_capacities=(),
        ))


def with_factor_pattern(spec, pattern_id):
    """出発点の `BuildSpec` を別の因子パターンへ移す。

    分岐は、いま装備している因子がいちばん多く収まり、空く枠がいちばん少ない組を選ぶ
    （最適化のイマジン・分岐のブロックが選び直す）。収まらない因子は種別ごとに後ろから外す。
    """
    season = template(spec.template).job.season
    pattern = season.factor_pattern(pattern_id)
    if pattern is template(spec.template).factor_pattern:
        return spec
    base = base_template_name(spec.template)
    if pattern is template(base).factor_pattern:
        name = base
    else:
        name = pattern_template_name(base, pattern.id)
    moved = spec.with_(template=name)
    best = min(
        pattern.selection_space(spec.oath_level, spec.removed_nodes),
        key=lambda selections: _fit_factors(moved, selections)[0],
    )
    return moved.with_(factor_selections=tuple(best), factors=_fit_factors(moved, best)[1])


def _fit_factors(spec, selections):
    """その分岐の選択で収まる因子（種別ごとに後ろから外す）と、(外した数, 空く枠の数)。"""
    season = template(spec.template).job.season
    types = {f.name: f.factor_type for f in season.factors}
    caps = factor_capacities(spec.with_(factor_selections=tuple(selections)))
    kept, used = [], {}
    for factor in spec.factors:
        factor_type = types[factor]
        if used.get(factor_type, 0) < caps.get(factor_type, 0):
            used[factor_type] = used.get(factor_type, 0) + 1
            kept.append(factor)
    empty = sum(caps.values()) - len(kept)
    return (len(spec.factors) - len(kept), empty), tuple(kept)


def with_oath_level(spec, level):
    """心相晶のレベルを変える（S4）。解放されていない分岐は選ばないにし、新しく解放された分岐は
    1つめを選び、収まらなくなった因子は外す。"""
    pattern = template(spec.template).factor_pattern
    spec = spec.with_(oath_level=None if level is None else int(level))
    selections = []
    for branch, choice in zip(pattern.branches, spec.factor_selections):
        if not pattern.unlocked(branch, spec.oath_level, spec.removed_nodes):
            selections.append(None)
        else:
            selections.append(0 if choice is None else int(choice))
    spec = spec.with_(
        factor_selections=tuple(selections), factors=_fit_factors(spec, selections)[1],
    )
    return spec.with_(imprints=_fit_imprints(spec))


def with_removed_nodes(spec, removed):
    """心相儀の外すノード（固有効果 "core"・精錬 "refinement"）を変える（S4）。

    外した親ノードより後の分岐は選ばないにし、外すのをやめて進めるようになった分岐は1つめを選び（`with_oath_level` と
    同じ）、収まらなくなった因子・映痕は外す。
    """
    pattern = template(spec.template).factor_pattern
    removed = tuple(key for key in pattern.removable if key in pattern.check_removed(removed))
    return with_oath_level(spec.with_(removed_nodes=removed), spec.oath_level)


def _fit_imprints(spec):
    """因子の回路に収まる映痕（前から順に。収まらないものは外す）。"""
    from game_data.imprints.imprint import ATTRIBUTE, parse_imprint

    season = template(spec.template).job.season
    attribute = klass = either = 0
    for name in spec.factors:
        a, c, e = getattr(season.factor(name), "CIRCUITS", (0, 0, 0))
        attribute, klass, either = attribute + a, klass + c, either + e
    either += spec.extra_imprint_circuits
    kept = []
    for imprint in spec.imprints:
        if parse_imprint(imprint).effect.category == ATTRIBUTE:
            if attribute:
                attribute -= 1
            elif either:
                either -= 1
            else:
                continue
        elif klass:
            klass -= 1
        elif either:
            either -= 1
        else:
            continue
        kept.append(imprint)
    return tuple(kept)


# ジェムの等級の並び（低い順）
GEM_GRADES = ("normal", "sei", "kiwami")


def cap_gem_grades(spec, gem_grade):
    """出発点のジェムの等級を `gem_grade` までに下げる（`optimize.py --gem-grade`。上げはしない）。"""
    from game_data.equipment.gem import gem as find_gem

    cap = GEM_GRADES.index(gem_grade)
    pieces = []
    for piece in spec.equipment:
        grade = piece.gem_grade or "normal"
        if piece.gem is not None and GEM_GRADES.index(grade) > cap:
            available = find_gem(piece.gem)[0].grade_names()
            grade = max((g for g in available if GEM_GRADES.index(g) <= cap), key=GEM_GRADES.index)
            piece = replace(piece, gem_grade=grade)
        pieces.append(piece)
    return spec.with_(equipment=tuple(pieces))

def _piece(equipment, levels, gem_grade=None):
    """シナリオの `Equipment` を、レベルだけ上限へ上げた `PieceSpec` にする。

    `gem_grade` を渡すとジェムの等級もその等級へ揃える（無い等級なら、それより下で一番上）。
    """
    level = max(lv for lv in equipment.kind.allowed_levels if lv <= levels[equipment.kind.name])
    grade = equipment.gem_grade
    if gem_grade is not None and equipment.gem is not None:
        available = equipment.gem.grade_names()
        grade = max(
            (g for g in available if GEM_GRADES.index(g) <= GEM_GRADES.index(gem_grade)),
            key=GEM_GRADES.index,
        )
    return PieceSpec(
        slot=equipment.slot.value,
        level=level,
        kind=equipment.kind.name,
        sub_stats=tuple(None if s is None else s.name.lower() for s in equipment.sub_stats),
        rare_stat=None if equipment.rare_stat is None else equipment.rare_stat.name,
        gem=None if equipment.gem is None else equipment.gem.name,
        gem_grade=grade,
        series=None if equipment.series is None else equipment.series.name,
        mods=tuple(None if m is None else m.name for m in equipment.mods),
    )


@dataclass(frozen=True)
class Preset:
    name: str
    description: str
    start: BuildSpec
    # 種別名 → 装備レベルの上限
    levels: dict = field(default_factory=dict)
    gem_grade: str = "kiwami"
    # 候補にするジェムのレア度（None なら全部。例 ("gold","purple","blue") は赤を除く）
    gem_rarities: tuple | None = None
    # 因子は各因子の一番上のグレードから選ぶ
    factor_grade: str = "best"
    # イマジンの候補を絞るレア度（`game_data/imagines/imagine.py` の RARITIES の並び。
    # None なら全部）。出発点のイマジンは条件に合わなくても候補に残る
    imagine_rarities: tuple | None = None
    # イマジンの凸（名前 → 0〜5）。書いていないものは5凸（`DEFAULT_REFINE`）
    imagine_refines: dict = field(default_factory=dict)
    # イマジン2枠のレア度の組（例 `("humanoid", "gold")`）。None なら組を問わない。
    # 指定すると最適化はこの組を満たす全組を試す（`Optimizer.imagine_pairs`）
    imagine_slots: tuple | None = None
    # 最適化の候補に含めないイマジンの名前（レア度の条件より優先。出発点で装備していても候補にしない。
    # 出発点の組は比べる基準として残るので、外した方が良ければ替わる）
    imagine_excluded: tuple = ()
    # 装備の種別・品質（金/紫）・完成度を出発点のまま変えない（ステータス・レアステータス・ジェム・シリーズだけを選ぶ）。
    # レベルは `levels` の上限まで上がる（その種別が `levels` に無ければ出発点のレベルが上限）
    keep_gear: bool = False
    no_auto_assist: bool = False  # ローテーションの最適化がオートアシストの手を新しく足さない（`--no-auto-assist`）


def parse_levels(text):
    """`kyoku=340,raid=370` → {種別: レベルの上限}（`optimize.py --levels`）。誤りは ValueError。"""
    from game_data.equipment.equipment_kind import EQUIPMENT_KINDS

    kinds = {kind.name: kind for kind in EQUIPMENT_KINDS}
    levels = {}
    for item in (x.strip() for x in text.split(",")):
        if not item:
            continue
        name, _, value = item.partition("=")
        if name not in kinds:
            raise ValueError(f"装備の種別が不明です: {name}（{', '.join(kinds)}）")
        try:
            level = int(value)
        except ValueError:
            raise ValueError(f"装備レベルの上限は整数で書いてください: {item}") from None
        if level < min(kinds[name].allowed_levels):
            raise ValueError(f"{name} のレベルは {min(kinds[name].allowed_levels)} 以上です: {level}")
        levels[name] = level
    if not levels:
        raise ValueError("装備レベルの上限を1つ以上書いてください（例 kyoku=340,raid=370）")
    return levels


# 出発点の極320の武器（金品質の極の武器のステータス1・2はクラスの推奨の組。炎舞は会心・ファスト）
WEAPON_320 = PieceSpec(
    slot="weapon", level=320, kind="kyoku", sub_stats=("crit", "fast", "crit"),
    rare_stat="weapon_atk_up", gem="predator", gem_grade="normal",
)


def piece_320(equipment, main_stat="strength"):
    """極の Lv320 にした `PieceSpec`（ステータスは今の選択が通ればそのまま、通らなければ最初に通るもの）。

    武器は `WEAPON_320`（レイド武器の改鋳ステータス・レアステータスは極の武器に無いので選び直す）。
    ジェムは今のものを残す。
    """
    from game_data.equipment.equipment_kind import KYOKU
    from optimizer.equipment_search import _sub_stat_choices

    if equipment.slot.value == "weapon":
        return WEAPON_320
    current = tuple(None if s is None else s.name.lower() for s in equipment.sub_stats)
    choices = list(_sub_stat_choices(KYOKU, equipment.slot, main_stat))
    subs = current if current in choices else choices[0]
    return PieceSpec(
        slot=equipment.slot.value, level=320, kind="kyoku", sub_stats=subs,
        rare_stat=None if equipment.rare_stat is None else equipment.rare_stat.name,
        gem=None if equipment.gem is None else equipment.gem.name,
        gem_grade=equipment.gem_grade,
    )


# 装備レベルの上限は極・匠320（レイド装備は S3 の270まで。S4 のレイド装備・暁光は候補にしない）
LEVELS_320 = {"kyomou": 270, "raid": 270, "kyoku": 320, "takumi": 320}
PRESET = "s4_twin_striker_crimson_320_3min"


# 出発点のアビリティと映痕: マスタリースキルのラーヴァをバーニングギアに替えた出発点から、映痕・アビリティ・ローテーションを
# 最適化した結果（ローテーションは `crimson.START_ROTATION`。映痕は値の品質を保ったまま効果だけ替えたもの）
START_ABILITIES = frozenset((
    'crimson_burn_attack',
    'crimson_burning_charge',
    'crimson_cross_rush',
    'crimson_endurance_1_1',
    'crimson_endurance_1_2',
    'crimson_endurance_1_3',
    'crimson_endurance_3_1',
    'crimson_endurance_4_1',
    'crimson_endurance_flame_acceleration',
    'crimson_endurance_flame_armor_break',
    'crimson_endurance_flame_focus',
    'crimson_endurance_soul_flame',
    'crimson_eruption',
    'crimson_falling_flame_dance_first',
    'crimson_falling_flame_dance_second',
    'crimson_fire_atk_4_1',
    'crimson_fire_atk_4_2',
    'crimson_fire_atk_burn_attack',
    'crimson_fire_atk_falling_flame_dance_first',
    'crimson_fire_atk_flame_focus',
    'crimson_fire_atk_raging_flame_edge_2',
    'crimson_flame_acceleration',
    'crimson_flame_armor_break',
    'crimson_flame_breaking_slash',
    'crimson_flame_chain',
    'crimson_flame_crit',
    'crimson_flame_dance_ultimate',
    'crimson_flame_focus',
    'crimson_flame_secret_art',
    'crimson_inferno_mastery',
    'crimson_raging_flame_edge_1',
    'crimson_raging_flame_edge_2',
    'crimson_soul_flame',
    'crimson_starfire',
    'crimson_strength_3_1',
    'crimson_strength_4_2',
    'crimson_strength_eruption',
    'crimson_strength_flame_armor_break',
    'crimson_strength_raging_flame_edge_2',
))
START_IMPRINTS = (
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'ts_flame_spin:0.07',
    'ts_flame_spin:0.07',
    'ts_flame_spin:0.07',
    'ts_flame_spin:0.07',
    'ts_flame_spin:0.07',
    'ts_flame_spin:0.07',
    'ts_flame_spin:0.07',
    'ts_flame_spin:0.071088',
    'ts_flame_spin:0.071088',
    'ts_flame_spin:0.071088',
)


def crimson_current(levels, imagines=crimson.IMAGINES, gem_grade=None):
    """炎舞のビルド（`scenarios/twin_striker_crimson.py`）を、装備レベルを上げた形で（`_piece`）。

    レベルを上げなければ（`levels` がそのビルドのレベル）、シナリオ `twin_striker_crimson` と同じビルド。
    """
    return BuildSpec(
        template=TWIN_STRIKER_CRIMSON.name,
        abilities=frozenset(crimson.FIRST_HALF_ABILITIES + crimson.SECOND_HALF_ABILITIES),
        skills=(*imagines, "burning_rush", "lava_impact", "burning_cross", "ignition"),
        factor_selections=crimson.SELECTIONS,
        factors=crimson.FACTORS,
        imprints=crimson.IMPRINTS,
        equipment=tuple(_piece(p, levels, gem_grade) for p in crimson.EQUIPMENT.pieces),
        rotation=crimson.ROTATION,
    )


def crimson_start(template_name=TWIN_STRIKER_CRIMSON_180.name):
    """プリセットの出発点: 炎舞のビルド（`scenarios/twin_striker_crimson.py`）の装備を極320にし、
    心相儀（夢幻アローレイン）・幻影因子を着け、マスタリースキルはラーヴァの代わりにバーニングギア、
    イマジンはムークボス＋ムークスカウト。"""
    return BuildSpec(
        template=template_name,
        abilities=START_ABILITIES,
        skills=("muku_boss", "muku_scout", "burning_rush", "burning_gear", "burning_cross", "ignition"),
        factor_selections=crimson.SELECTIONS,
        factors=crimson.FACTORS,
        equipment=tuple(piece_320(p) for p in crimson.EQUIPMENT.pieces),
        rotation=crimson.START_ROTATION,
        imprints=START_IMPRINTS,
    )


FORMLESS_PRESET = "s4_twin_striker_formless_320_3min"


# 双炎型のプリセットの出発点: `scenarios/twin_striker_formless.py` のビルドから `optimize.py` で最適化した結果。
# 2026-12-17 にオートアシストのローテーションから最適化し直した（256本の平均 471.7M。直前の出発点は 399.4M）。
# モジュール・精錬はシナリオのビルドのまま
FORMLESS_START_SKILLS = ('wandering_traveler', 'heaven_sky', 'twin_rush', 'wrath_axe', 'axe_spiral', 'burning_gear', 'energy_reflux')
FORMLESS_START_SELECTIONS = (1, 0, 0, 1, 0)
FORMLESS_START_FACTORS = (
    'twin_striker_s4_sixth_x1_g3',
    'twin_striker_s4_sixth_x4_g3',
    'twin_striker_s4_class_stasis_x2_g3',
    'twin_striker_s4_singularity_x2_g3',
    's4_stasis_x1_g3',
)
FORMLESS_START_CONSUMABLES = ('s4_food_atk_335', 's4_fire_strength_3200')
FORMLESS_START_IMPRINTS = (
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'element_atk_fire:132',
    'season_damage:0.022',
    'season_damage:0.022',
    'season_damage:0.022',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
    'ts_lucky_strike:0.0357292',
)
FORMLESS_START_ABILITIES = (
    'burn_acceleration',
    'burn_attack',
    'crimson_blow',
    'double_inferno',
    'ending_flame',
    'eruption_break',
    'eruption_break_luck',
    'eruption_combo',
    'eruption_luck',
    'eruption_lucky',
    'eruption_mastery',
    'flame_axe_pact',
    'flame_wheel_return',
    'flare_burst_inferno',
    'flare_burst_luck',
    'formless_combo',
    'formless_endurance_5',
    'formless_endurance_crimson_blow',
    'formless_endurance_crimson_blow_2',
    'formless_endurance_eruption_break',
    'formless_endurance_eruption_lucky',
    'formless_endurance_flame_axe_pact',
    'formless_endurance_lucky_soul',
    'formless_endurance_strength_soul',
    'formless_fire_atk_4',
    'formless_fire_atk_6',
    'formless_fire_atk_eruption_luck',
    'formless_lucky_soul',
    'formless_strength_11',
    'formless_strength_3',
    'formless_strength_ending_flame',
    'formless_strength_flame_wheel_return',
    'formless_strength_flare_burst',
    'formless_strength_formless_combo',
    'formless_strength_soul',
    'formless_strength_spirit_fire_harvest',
    'formless_strength_supreme',
    'inferno',
    'supreme_battlefield',
)
FORMLESS_START_EQUIPMENT = (
    PieceSpec(slot='weapon', level=270, kind='raid', sub_stats=(), rare_stat='raid_fire_bonus', gem='s4_hajime', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='head', level=270, kind='kyomou', sub_stats=('versatility',), rare_stat=None, gem='s4_clock_gazer', gem_grade='kiwami', series='kyoshoku', completeness=100, quality='gold', mods=()),
    PieceSpec(slot='body', level=270, kind='kyomou', sub_stats=('luck',), rare_stat=None, gem='s4_clock_gazer', gem_grade='kiwami', series='kyoshoku', completeness=100, quality='gold', mods=()),
    PieceSpec(slot='arms', level=320, kind='kyoku', sub_stats=('mastery', 'luck', 'luck'), rare_stat='armor_attack_speed_up', gem='s4_clock_gazer', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='legs', level=320, kind='kyoku', sub_stats=('luck', 'versatility', 'mastery'), rare_stat='max_hp_up', gem='s4_clock_gazer', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='earring', level=320, kind='kyoku', sub_stats=('luck', 'versatility', 'mastery'), rare_stat='boss_damage_up', gem='s4_hajime', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='necklace', level=320, kind='kyoku', sub_stats=('mastery', 'luck', 'mastery'), rare_stat='boss_damage_up', gem='s4_hajime', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='ring', level=320, kind='kyoku', sub_stats=('mastery', 'versatility', 'mastery'), rare_stat='boss_damage_up', gem='s4_hajime', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='bracelet_left', level=320, kind='kyoku', sub_stats=('mastery', 'luck', 'mastery'), rare_stat='max_hp_up', gem='s4_providence_eye', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='bracelet_right', level=320, kind='kyoku', sub_stats=('mastery', 'luck', 'mastery'), rare_stat='max_hp_up', gem='s4_providence_eye', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
    PieceSpec(slot='charm', level=320, kind='kyoku', sub_stats=('mastery', 'luck', 'mastery'), rare_stat='boss_damage_up', gem='s4_providence_eye', gem_grade='kiwami', series=None, completeness=100, quality='gold', mods=()),
)
# ローテーションはオートアシスト（すべてのスキル）をオンにして、周回でギア・ヴォルテクス・エネルギー回流・ツインラッシュを手で押す
FORMLESS_START_ROTATION = RotationScript(
    steps=(
        ('auto_assist', AUTO_SKILLS),
        ('use', 'burning_gear'),
        ('press', 'vortex_impact'),
        ('use', 'energy_reflux'),
        ('use', 'twin_rush'),
    ),
    loop_from=1,
)


def formless_start(template_name=TWIN_STRIKER_FORMLESS_180.name):
    """双炎型のプリセットの出発点: `scenarios/twin_striker_formless.py` のビルドを最適化した結果（`FORMLESS_START_*`）。

    精錬・モジュールはシナリオのビルドのまま。
    """
    return BuildSpec(
        template=template_name,
        abilities=frozenset(FORMLESS_START_ABILITIES),
        skills=FORMLESS_START_SKILLS,
        factor_selections=FORMLESS_START_SELECTIONS,
        factors=FORMLESS_START_FACTORS,
        imprints=FORMLESS_START_IMPRINTS,
        equipment=FORMLESS_START_EQUIPMENT,
        consumables=FORMLESS_START_CONSUMABLES,
        rotation=FORMLESS_START_ROTATION,
    )


PRESETS = {
    PRESET: Preset(
        name=PRESET,
        description=(
            "炎舞：武器・防具・アクセサリーは極320・3分間・ムークボス＋ムークスカウト・夢幻アローレイン・"
            "ラーヴァの代わりにバーニングギア"
        ),
        start=crimson_start(),
        levels=LEVELS_320,
    ),
    FORMLESS_PRESET: Preset(
        name=FORMLESS_PRESET,
        description=(
            "双炎型：極320（武器・頭部・胴部はレイド270）・3分間・流浪の旅人＋ヘヴンスカイ・ステータスハーモニー・"
            "マスタリースキルはバーニングギア（出発点は仮のビルドを最適化したもの）"
        ),
        start=formless_start(),
        levels=LEVELS_320,
    ),
}
