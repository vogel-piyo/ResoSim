"""ビルド編集画面の処理（HTTP に依存しない）。

- `spec_to_json` / `spec_from_json` … `BuildSpec` と画面の JSON の行き来（`BuildSpec` は文字列とタプルだけなので
  そのまま写せる。ローテーションは `RotationScript` の手順の列）
- `catalog(template)` … 画面の選択肢（装備の部位ごとの種別・レベル・ステータス・レアステータス・ジェム・シリーズ、
  スキル・イマジン、料理・薬、味方のバフ、アビリティツリー（配置つき）、心相儀（配置つき）、因子、映痕）
- `evaluate(data)` … 組めるか（`build_character`。組めなければ `CharacterBuilder` のエラーの文言）と、
  戦闘開始時のステータス・アビリティの点数・因子の枠・映痕の回路
- `simulate(data, runs, pool)` … `Scenario.mean()` と同じ定義の平均（seed を分けて並列）とスキル別の内訳
- `BuildStore` … 名前を付けて保存したビルド（`results/gui_builds/*.json`）

組めるかどうかの規則は持たない（`CharacterBuilder` に任せる）。画面は選択肢を絞るだけで、最後の判定は
`evaluate` が返すエラーで見る。
"""

import json
import math
import os
import re
import sys
import time
from pathlib import Path

from webapp.paths import read_text_retrying, write_text_atomic

from webapp.layouts import (
    OATH_BRANCH_ANCHORS, OATH_LINKS, OATH_OPTION_OVERRIDES,
    OATH_STEPS, ability_layout,
)
from game_data.factor_patterns.oath import OATH_LEVEL_MAX, UNLOCK_LEVELS as OATH_UNLOCK_LEVELS
from optimizer.battle import template_target_label
from scenarios.rotation_effects import EFFECTS
from scenarios.twin_striker_crimson import CONDITION_NAMES as CRIMSON_CONDITION_NAMES
from scenarios.formless_auto_assist import AUTO_SKILL_NAMES
from scenarios.twin_striker_formless import CONDITION_NAMES as FORMLESS_CONDITION_NAMES


SEASON_LABELS = {"s3": "S3", "s4": "S4"}
# 内訳に出る追加発動などの表示名（`optimizer.report.SKILL_DISPLAY_NAMES` に無いもの）
EXTRA_SKILL_NAMES = {
    "lucky_strike": "幸運の一撃",
    "flame_spin": "フレイムスピン", "flame_area": "炎舞エリア", "eruption": "イラプション",
    "crimson_impact": "クリムゾンインパクト", "final_strike": "最後の一撃",
    "phantom_judgment": "幻夢の断罪", "phantom_judgment_echo": "幻夢の断罪（追加発動）",
    "dream_arrow_rain": "夢幻の矢", "dream_arrow": "夢幻の矢",
    "oni_bi": "鬼火", "flare_burst": "フレアバースト", "hellfire_meteor": "流星火",
}
CONDITION_NAMES = {**CRIMSON_CONDITION_NAMES, **FORMLESS_CONDITION_NAMES}
FACTOR_TYPE_LABELS = {
    "POLARITY": "極性", "STASIS": "恒常性", "JOB": "第六感", "REALITY": "実像",
    "JOB_STASIS": "クラス防御", "SINGULARITY": "特異点",
}


# 効果の行き先（`WorkingStat` のフィールド名）の表示名。料理・薬・ジェムの効果の説明に使う
FIELD_LABELS = {
    "crit_raw": "会心", "fast_raw": "ファスト", "luck_raw": "幸運", "mastery_raw": "器用さ",
    "versatility_raw": "万能", "strength": "筋力", "intellect": "知力", "agility": "敏捷",
    "main_stat": "メインステータス", "atk": "物理攻撃力", "atk_magic": "魔法攻撃力",
    "atk_all_element": "全属性攻撃力", "all_element_strength": "全属性強度",
    "endurance_gear": "耐久力", "atk_flat": "物理攻撃力（料理）", "matk_flat": "魔法攻撃力（料理）",
    "dmg_bonus": "ダメージ", "dmg_bonus@elite": "精鋭以上へのダメージ", "boss_dmg_bonus": "対ボスダメージ", "fire_element_strength": "火属性強度",
    "physical_amp_strength": "物理増強強度", "magic_amp_strength": "魔法増強強度",
    "hp_bonus": "最大HP", "dmg_crit": "会心ダメージ", "dmg_luck": "幸運の一撃倍率",
    "@adaptive_atk": "攻撃力", "@adaptive_atk_up": "攻撃力", "@adaptive_main_stat": "メインステータス",
    "atk_refinement": "精錬物理攻撃力", "matk_refinement": "精錬魔法攻撃力", "refinement_defense": "精錬防御力",
    "endurance": "耐久力", "hp_up": "最大HP", "defense_ignore": "防御力無視", "attack_speed_bonus": "攻撃速度", "chant_speed_bonus": "詠唱速度",
}


def describe_effects(effects):
    """`((フィールド名, 値), ...)` を「会心+4040・万能+3520」の形にする（1未満の値は%）。"""
    parts = []
    for field, value in effects:
        label = FIELD_LABELS.get(field, field)
        amount = f"{value * 100:g}%" if abs(value) < 1 else f"{value:g}"
        parts.append(f"{label}+{amount}")
    return "・".join(parts)


def _summary(obj):
    """クラスの docstring の最初の段落（効果の説明として出す）。"""
    for cls in type(obj).__mro__ if not isinstance(obj, type) else obj.__mro__:
        doc = (cls.__doc__ or "").strip()
        if doc and cls.__module__ != "builtins" and not cls.__module__.startswith("model."):
            return doc.split("\n\n")[0].replace("\n", "")
    return ""


# ---------------------------------------------------------------------------
# BuildSpec ⇔ JSON
# ---------------------------------------------------------------------------

def _lists(value):
    if isinstance(value, (tuple, list)):
        return [_lists(v) for v in value]
    return value


def _tuples(value):
    if isinstance(value, list):
        return tuple(_tuples(v) for v in value)
    return value


def spec_to_json(spec):
    from optimizer.spec import OATH_ENDURANCE_KEY, refinement_of

    return {
        "template": spec.template,
        "abilities": sorted(spec.abilities),
        "skills": list(spec.skills),
        "factor_selections": [None if c is None else int(c) for c in spec.factor_selections],
        "oath_level": spec.oath_level,
        OATH_ENDURANCE_KEY: True,
        "removed_nodes": list(spec.removed_nodes),
        "factors": list(spec.factors),
        "equipment": [
            {
                "slot": p.slot, "level": p.level, "kind": p.kind, "sub_stats": list(p.sub_stats),
                "rare_stat": p.rare_stat, "gem": p.gem, "gem_grade": p.gem_grade, "series": p.series,
                "completeness": p.completeness, "quality": p.quality, "mods": list(p.mods),
            }
            for p in spec.equipment
        ],
        "consumables": list(spec.consumables),
        "allies": list(spec.allies),
        "imprints": list(spec.imprints),
        "rotation": None if spec.rotation is None else {
            "steps": _lists(spec.rotation.steps), "loop_from": spec.rotation.loop_from,
        },
        "modules": None if spec.modules is None else [list(m) for m in spec.modules],
        "module_links": spec.module_links,
        "extra_imprint_circuits": spec.extra_imprint_circuits,
        "stat_overrides": [[name, value] for name, value in spec.stat_overrides],
        "battle": dict(spec.battle),
        "refinement": dict(refinement_of(spec)),
        "skill_ranks": {name: [grade, level] for name, grade, level in spec.skill_ranks},
    }


def _refinement_from_json(data):
    """画面の JSON の精錬。テンプレートの既定と同じなら None（プリセットとビット単位で同じビルドにする）。

    精錬を持つ前の形（キーが無い）は、精錬攻撃力の基礎値を上書きしていれば精錬なし（上書きの値が精錬込みのため）、
    していなければテンプレートの既定（以前は基礎値に精錬の分が入っていた）。
    """
    from game_data.equipment.refinement import normalize_refinement
    from optimizer.spec import _overrides_refinement, template

    if "refinement" not in data:
        overrides = {name for name, _ in data.get("stat_overrides") or ()}
        return () if _overrides_refinement(overrides) else None
    refinement = normalize_refinement(data.get("refinement") or {})
    return None if refinement == template(data["template"]).refinement else refinement


def _stat_overrides_from_json(data):
    from optimizer.spec import OATH_ENDURANCE_KEY, without_late_oath_endurance

    overrides = tuple((str(name), float(value)) for name, value in data.get("stat_overrides") or ())
    if data.get(OATH_ENDURANCE_KEY):
        return overrides
    return without_late_oath_endurance(overrides, data.get("oath_level") or None)


def spec_from_json(data):
    """画面の JSON を `BuildSpec` にする。形の誤りは ValueError（中身の誤りは `evaluate` が見る）。"""
    from optimizer.battle import move_conditions, normalize as normalize_battle
    from optimizer.spec import BuildSpec, PieceSpec, template
    from scenarios.rotation_script import RotationScript

    if not isinstance(data, dict):
        raise ValueError("ビルドの形が正しくありません")
    try:
        template(data["template"])
        rotation = data.get("rotation")
        allies, battle = move_conditions(
            [str(a) for a in data.get("allies", ())], normalize_battle(data.get("battle") or {}),
        )
        return BuildSpec(
            template=data["template"],
            abilities=frozenset(str(a) for a in data.get("abilities", ())),
            skills=tuple(str(s) for s in data.get("skills", ())),
            factor_selections=tuple(
                None if c is None else int(c) for c in data.get("factor_selections", ())
            ),
            oath_level=None if data.get("oath_level") in (None, "") else int(data["oath_level"]),
            removed_nodes=tuple(str(k) for k in data.get("removed_nodes") or ()),
            factors=tuple(str(f) for f in data.get("factors", ())),
            equipment=tuple(
                PieceSpec(
                    slot=str(p["slot"]), level=int(p["level"]), kind=str(p["kind"]),
                    sub_stats=tuple(None if s is None else str(s) for s in p.get("sub_stats") or ()),
                    rare_stat=_rare_stat_from_json(p.get("rare_stat")), gem=p.get("gem") or None,
                    gem_grade=p.get("gem_grade") or None, series=p.get("series") or None,
                    completeness=int(p.get("completeness") or 100), quality=str(p.get("quality") or "gold"),
                    mods=_mods_from_json(p.get("mods")),
                )
                for p in data.get("equipment", ())
            ),
            consumables=tuple(str(c) for c in data.get("consumables", ())),
            allies=allies,
            imprints=tuple(str(i) for i in data.get("imprints", ())),
            rotation=None if rotation is None else RotationScript(
                _tuples(rotation["steps"]), int(rotation["loop_from"]),
            ),
            modules=_modules_from_json(data),
            module_links=data.get("module_links"),
            extra_imprint_circuits=int(data.get("extra_imprint_circuits") or 0),
            stat_overrides=_stat_overrides_from_json(data),
            battle=battle,
            refinement=_refinement_from_json(data),
            skill_ranks=tuple(
                (str(name), int(rank[0]), int(rank[1])) for name, rank in (data.get("skill_ranks") or {}).items()
            ),
        )
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError(f"ビルドの形が正しくありません（{error}）") from None


def module_items_from_json(items):
    """画面のモジュール個体 `[[[効果, リンク], ...], ...]` → `ModuleItem` のタプル（規則の誤りは ValueError）。"""
    from game_data.modules.module_item import MAX_EQUIPPED, ModuleItem

    if not isinstance(items, (list, tuple)):
        raise ValueError("モジュールの形が正しくありません")
    if len(items) > MAX_EQUIPPED:
        raise ValueError(f"モジュールは{MAX_EQUIPPED}個まで（{len(items)}個）")
    result = []
    for index, cores in enumerate(items):
        try:
            result.append(ModuleItem(tuple((str(name), int(level)) for name, level in cores)))
        except ValueError as error:
            raise ValueError(f"モジュール{index + 1}: {error}") from None
    return tuple(result)


def module_items_to_json(items):
    return [[[name, level] for name, level in item.cores] for item in items]


def _modules_from_json(data):
    """`module_items`（個体）があればその合計、無ければ `modules`（合計）をそのまま。"""
    from game_data.modules.module_item import module_totals

    if data.get("module_items") is not None:
        from optimizer.spec import template

        totals = module_totals(module_items_from_json(data["module_items"]))
        # テンプレートと同じ一式なら None のまま（プリセットの出発点とビット単位で同じビルドにする）
        same = dict(totals) == dict(template(data["template"]).modules)
        return None if same and data.get("modules") is None else totals
    if data.get("modules") is None:
        return None
    return tuple((str(name), int(level)) for name, level in data["modules"])


def with_module_items(data):
    """モジュールの合計がテンプレートの個体（`Template.module_items`）と同じなら、その個体を付ける。"""
    from game_data.modules.module_item import module_totals
    from optimizer.spec import template

    if data.get("module_items") is not None:
        return data
    tpl = template(data["template"])
    if not tpl.module_items:
        return data
    totals = tpl.modules if data.get("modules") is None else tuple(tuple(m) for m in data["modules"])
    if dict(totals) == dict(module_totals(tpl.module_items)):
        data = {**data, "module_items": module_items_to_json(tpl.module_items)}
    return data


def preset_build(name):
    from optimizer.presets import PRESETS
    from optimizer.optimizer import start_spec

    if name not in PRESETS:
        raise ValueError(f"プリセットが不明です: {name}")
    preset = PRESETS[name]
    return {
        "preset": name, "description": preset.description,
        "spec": with_module_items(spec_to_json(start_spec(preset))),
    }


def _keep_screen_items(data, result):
    """`spec_to_json` に無い画面の情報を引き継ぐ: モジュールの個体（無いと画面で装備しているモジュールが消える）と、
    映痕をどの因子の回路に着けたか（`imprint_slots`。計算には使わない）。"""
    if isinstance(data, dict):
        for key in ("module_items", "imprint_slots"):
            if data.get(key) is not None:
                result = {**result, key: data[key]}
    return with_module_items(result)


def change_pattern(data, pattern_id):
    """心相投影を替える（分岐は今の因子がいちばん多く収まる組。`optimize.py --pattern` と同じ）。"""
    from optimizer.presets import with_factor_pattern

    return _keep_screen_items(data, spec_to_json(with_factor_pattern(spec_from_json(data), pattern_id)))


def change_oath_level(data, level):
    """心相晶のレベルを替える（解放されていない分岐は選ばないに、新しく解放された分岐は1つめに、
    収まらなくなった因子は外す。`optimize.py --oath-level` と同じ）。"""
    from optimizer.presets import with_oath_level

    spec = with_oath_level(spec_from_json(data), None if level in (None, "") else level)
    return _keep_screen_items(data, spec_to_json(spec))


def change_removed_nodes(data, removed):
    """心相儀の外すノード（固有効果 "core"・精錬 "refinement"）を替える（精錬を外すとそれより後の分岐は
    選ばないに、外すのをやめると1つめに、収まらなくなった因子・映痕は外す。`presets.with_removed_nodes`）。"""
    from optimizer.presets import with_removed_nodes

    spec = with_removed_nodes(spec_from_json(data), tuple(str(k) for k in removed or ()))
    return _keep_screen_items(data, spec_to_json(spec))


# ---------------------------------------------------------------------------
# 選択肢
# ---------------------------------------------------------------------------

def _named(items):
    return [{"name": item.name, "display_name": item.display_name} for item in items]


def _rare_value_text(value):
    """レアステータスの値の表示（1未満は率で「+3.5%」、それ以外は実数で「+4000」）。"""
    if abs(value) < 1:
        return f"+{round(value * 100, 4):g}%"
    return f"+{value:g}"


def _rare_stats(items, level):
    """レアステータスの選択肢。値（`value_text`。そのレベルの値）を付ける。"""
    from game_data.equipment.tables import rare_stat_value

    result = []
    for r in items:
        row = {"name": r.name, "display_name": r.display_name}
        if r.field and r.modifier is None:
            text = _rare_value_text(rare_stat_value(r, level))
            if text not in r.display_name:   # レイド武器の候補は名前に値が入っている（「筋力+6%」）
                row["value_text"] = text
        result.append(row)
    return result


# 以前あったレアステータス（防具の物理防御力。ゲームで付かないので外した）は読むときに外す
_REMOVED_RARE_STATS = ("armor_defense_up",)


def _rare_stat_from_json(name):
    return None if not name or name in _REMOVED_RARE_STATS else str(name)


def _mods_from_json(mods):
    """武器改造の効果（①〜④）。全部空なら () にする（蒼海・暁光以外の装備と同じ形）。"""
    mods = tuple(None if m in (None, "") else str(m) for m in (mods or ()))
    return () if all(m is None for m in mods) else mods


def _sub_stat_pairs(kind, slot, level, job):
    from game_data.equipment.tables import weapon_sub_stat_pairs

    pairs = weapon_sub_stat_pairs(kind, slot, level, "gold", job.id)
    if pairs is None:
        return None
    return [[s.value.removesuffix("_raw") for s in pair] for pair in pairs]


def _weapon_mod_catalog(kind, level, job):
    """武器改造の枠ごとの候補（蒼海・暁光の武器だけ。それ以外は空）。

    効果が型で決まっている装備（S2 の蒼海）は枠ごとに1つだけで、`fixed` を立てる（画面はその効果を入れる）。
    """
    from game_data.equipment.equipment_kind import RARE_WEAPON_MODS
    from game_data.equipment.tables import WEAPON_MOD_SLOTS, fixed_weapon_mods, weapon_mod_choices

    if kind.rare_stat_source != RARE_WEAPON_MODS:
        return []
    try:
        fixed = bool(fixed_weapon_mods(kind, level, job.id))
    except ValueError:
        return []
    return [
        {"label": "武器改造" + "①②③④"[position], "fixed": fixed,
         "choices": _named(weapon_mod_choices(position, job.id, kind, level))}
        for position in range(WEAPON_MOD_SLOTS)
    ]


def _equipment_catalog(job):
    from game_data.equipment.equipment import RECAST_STAGE
    from game_data.equipment.equipment_kind import EQUIPMENT_KINDS, stage_name
    from game_data.equipment.equipment_series import allowed_series
    from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS, EquipmentSlot
    from game_data.equipment.refinement import MAX_REFINEMENT_LEVEL, refinement_contributions
    from game_data.equipment.tables import (
        allowed_gems, allowed_rare_stats, allowed_sub_stats, fixed_sub_stats, has_completeness, has_values,
        level_values,
    )

    slots = []
    for slot_name in EQUIPMENT_SLOTS:
        slot = EquipmentSlot(slot_name)
        kinds = []
        for kind in EQUIPMENT_KINDS:
            if not kind.allows_slot(slot):
                continue
            levels = []
            for level in kind.allowed_levels:
                if not has_values(kind, slot, level):
                    continue
                stages = [
                    {
                        "stage": stage,
                        "label": stage_name(stage),
                        # ステータス3（改鋳）は改鋳していなければ付かないので未選択にできる
                        "optional": stage == RECAST_STAGE,
                        "choices": [
                            {"name": s.value.removesuffix("_raw"), "display_name": s.display_name}
                            for s in allowed_sub_stats(kind, stage, slot, job.main_stat)
                        ],
                    }
                    for stage in kind.chosen_stages
                ]
                levels.append({
                    "level": level,
                    # 選ばない段（レイド装備・レイド武器・蒼海・暁光のステータス1・2。型で決まる）
                    "fixed_stages": [
                        {"stage": stage, "label": stage_name(stage),
                         "display_name": fixed_sub_stats(job.id)[stage].display_name}
                        for stage in kind.fixed_stages
                    ],
                    "season": level_values(kind, level).season,
                    "stages": stages,
                    "rare_stats": _rare_stats(allowed_rare_stats(slot, job.main_stat, level, kind, job.id), level),
                    # S4 の金品質の極の武器はステータス1・2が組で決まる（クラスの2つの型の推奨ステータス）。紫は自由
                    "sub_stat_pairs": _sub_stat_pairs(kind, slot, level, job),
                    "series": _named(allowed_series(kind, level)),
                    # 武器改造の4枠（蒼海・暁光の武器）
                    "mods": _weapon_mod_catalog(kind, level, job),
                    # 完成度（S4 の極・匠）。紫品質は極だけで、完成度80まで・レアステータス無し
                    "completeness": has_completeness(kind, level),
                    "purple": has_completeness(kind, level) and kind.name == "kyoku",
                })
            if levels:
                kinds.append({"name": kind.name, "display_name": kind.display_name, "levels": levels})
        gems = [
            {
                "name": g.name, "display_name": g.display_name, "rarity": g.rarity,
                "season": g.season, "grades": list(g.grade_names()),
                "effects": {grade: describe_effects(g.effects(grade)) for grade in g.grade_names()},
            }
            for g in allowed_gems(slot, season=job.season.id)
        ]
        slots.append({
            "slot": slot.value, "display_name": slot.display_name, "kinds": kinds, "gems": gems,
            # 精錬（部位のレベル 0〜30）ごとの効果の説明（`equipment/refinement.py`）
            "refinement": [
                describe_effects(refinement_contributions({slot: level}, job).items())
                for level in range(MAX_REFINEMENT_LEVEL + 1)
            ],
        })
    return slots


def _ability_catalog(pattern):
    from game_data.abilities.stat_node import StatNodeAbility

    layout, columns, emblem, half_markers, from_game = ability_layout(pattern)
    nodes = []
    for node in pattern.nodes():
        ability = node.ability
        stat = isinstance(ability, StatNodeAbility)
        col, y = layout[node.id]
        nodes.append({
            "id": node.id,
            "display_name": node.display_name,
            "section": node.section,
            "stat": ability.field if stat else None,
            "children": [child.id for child in node.children],
            "x": col, "y": y,
            "description": (
                f"{node.display_name}+{ability.amount:g}" if stat
                else getattr(ability, "EFFECT", "") or _summary(ability)
            ),
        })
    return {
        "nodes": nodes,
        "roots": [root.id for root in pattern.roots],
        "columns": columns,
        "from_game": from_game,
        "emblem": emblem,
        "half_markers": half_markers,
        "point_limit": pattern.point_limit,
        "fixed_points": pattern.fixed_first_half_points or 0,
        "second_half_unlock": pattern.second_half_unlock_points,
    }


def _node_info(node):
    descriptions = [_summary(m) for m in node.modifiers]
    capacity = ", ".join(
        f"{FACTOR_TYPE_LABELS.get(c.factor_type.name, c.factor_type.name)}の枠+{c.amount}"
        for c in node.capacities
    )
    text = " ".join(d for d in descriptions if d) or capacity
    return {"id": node.id, "display_name": node.display_name, "description": text,
            "unlock_level": node.unlock_level, "requires": node.requires}


def _pattern_catalog(tpl):
    """シーズンの心相投影。骨格どおり（S4 の祈願心相晶）なら配置の段に割り当てる。"""
    from optimizer.presets import base_template_name, pattern_template_name
    from optimizer.spec import template

    base = base_template_name(tpl.name)
    patterns = []
    for pattern in tpl.job.season.factor_patterns:
        name = base if pattern is template(base).factor_pattern else pattern_template_name(base, pattern.id)
        try:
            template(name)
        except ValueError:
            continue
        branches = []
        for index, branch in enumerate(pattern.branches):
            match = re.search(r"_branch_([a-e])$", branch.id)
            branches.append({
                "index": index, "id": branch.id, "step": match.group(1) if match else None,
                "display_name": branch.display_name, "unlock_level": branch.unlock_level,
                "options": [_node_info(option) for option in branch.options],
            })
        steps = {}
        oath = all(b["step"] for b in branches) and len(pattern.nodes) == 7
        if oath:
            fixed = ("core", "sixth_sense_1", "stasis", "refinement", "job_stasis", "sixth_sense_2",
                     "capstone")
            steps = {step: _node_info(node) for step, node in zip(fixed, pattern.nodes)}
            core = pattern.nodes[0]
            module = sys.modules.get(type(core.modifiers[0]).__module__) if core.modifiers else None
            for paragraph in ((module.__doc__ or "") if module else "").split("\n\n"):
                if paragraph.strip().startswith("固有効果"):
                    steps["core"]["description"] = paragraph.strip().replace("\n", "")
        patterns.append({
            "id": pattern.id, "display_name": pattern.display_name, "template": name,
            "oath": oath, "branches": branches, "steps": steps, "leveled": pattern.leveled,
            "removable": list(pattern.removable),
            "option_positions": {
                step: [list(p) for p in positions]
                for step, positions in OATH_OPTION_OVERRIDES.get(pattern.id, {}).items()
            },
            "nodes": [_node_info(node) for node in pattern.nodes],
        })
    return patterns


def _factors(tpl):
    season = tpl.job.season
    excluded = set(tpl.excluded_factors)
    labels = FACTOR_TYPE_LABELS
    result = []
    for factor in season.factors:
        if factor.name.rsplit("_", 1)[0] in excluded:
            continue
        result.append({
            "name": factor.name,
            "type": factor.factor_type.name,
            "type_label": labels.get(factor.factor_type.name, factor.factor_type.name),
            "description": _summary(factor),
            "circuits": list(getattr(factor, "CIRCUITS", (0, 0, 0))),
        })
    return result


def _module_catalog(job):
    """パワーコア（効果）の一覧と、品質ごとの枠の上限・段の閾値。"""
    from game_data.modules.module import LINK_THRESHOLDS
    from game_data.modules.module_item import QUALITY_NAMES, SLOT_CAPS, is_kiwami

    cores = []
    for core in job.available_modules:
        doc = (core.__doc__ or "").strip().split("\n\n")
        levels = []
        for index in range(len(LINK_THRESHOLDS)):
            effects = [
                (key, values[index]) for key, values in core.VALUES.items()
                if not key.startswith("_") and values[index]
            ]
            levels.append(describe_effects(effects))
        cores.append({
            "name": core.name, "display_name": core.display_name, "kiwami": is_kiwami(core.name),
            "levels": levels,
            "description": re.sub(r"[`*]", "", doc[1].replace("\n", "")) if len(doc) > 1 else "",
        })
    return {
        "cores": cores,
        "qualities": [
            {"name": q, "label": QUALITY_NAMES[q], "caps": list(caps)} for q, caps in SLOT_CAPS.items()
        ],
        "thresholds": list(LINK_THRESHOLDS),
    }


def saved_build(store, build_id):
    """保存したビルドを画面に渡す形にする（個体の無いビルドにテンプレートの個体を付ける。`with_module_items`）。"""
    record = store.load(build_id)
    if isinstance(record.get("spec"), dict):
        record = {**record, "spec": with_module_items(record["spec"])}
    return record


def open_record(record):
    """ファイル・共有の URL のビルド（保存したビルドのファイルと同じ形）を確かめて、画面に渡す形にする。

    読むのは名前・ビルド・プリセットだけ（保存した条件の id はそのパソコンだけのもの）。今の版に無いものを含めば ValueError。
    """
    from optimizer.presets import PRESETS

    spec = record.get("spec")
    if not isinstance(spec, dict):
        raise ValueError("ResoSim のビルドのファイルではありません")
    try:
        spec_from_json(spec)
        spec = with_module_items(spec)
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError(f"ビルドの形が正しくありません（{type(error).__name__}: {error}）") from None
    name, preset = record.get("name"), record.get("preset")
    return {
        "name": name[:200] if isinstance(name, str) else "", "spec": spec,
        "preset": preset if isinstance(preset, str) and preset in PRESETS else None,
        "measured": _valid_measurement(record.get("measured")),
    }


def _module_conditions():
    from webapp.service import module_conditions

    return module_conditions()


def _module_summary(spec):
    """効果ごとの合計リンクレベルと効果レベル（多い順）・リンク効果の数。"""
    from game_data.modules.module import effect_level
    from game_data.modules.module_item import display_name
    from optimizer.spec import template

    totals = template(spec.template).modules if spec.modules is None else spec.modules
    rows = sorted(
        ({"name": name, "display_name": display_name(name), "total": total, "level": effect_level(total)}
         for name, total in totals),
        key=lambda row: -row["total"],
    )
    links = sum(total for _, total in totals) if spec.module_links is None else spec.module_links
    return {"totals": rows, "links": links}


def _imprints(job):
    from game_data.imprints.imprint import IMPRINT_EFFECTS

    return [
        {
            "name": e.name, "display_name": e.display_name, "category": e.category,
            "group": e.group, "max_value": e.max_value,
            "effective": e.kind != "none" and not (e.kind == "element_atk" and e.target != job.element),
        }
        for e in IMPRINT_EFFECTS
    ]


# ---- 基礎値（キャラクターのレベルなどで決まるが、まだモデルに無いもの。GUI で入力する）----
def _base_stat_catalog(tpl):
    job = tpl.job
    physical = job.damage_type == "physical"
    rows = [
        {"key": "endurance", "label": "耐久力（基礎）", "display": "最大HP",
         "note": "最大HP は 耐久力×8.5 などから計算。ステータス画面の最大HP から逆算できます"},
    ]
    if job.season.uses_season_strength:
        rows.append({"key": "season_strength", "label": "祈り強度（基礎）", "display": "祈り強度",
                     "note": "装備の分はこの上に足されます"})
    key = "atk_refinement" if physical else "matk_refinement"
    rows.append({"key": key, "label": f"精錬{'物' if physical else '魔'}攻（基礎）",
                 "display": f"精錬{'物' if physical else '魔'}攻", "note": "装備の精錬の分はこの上に足され、精錬ノードなどの+%はその上に掛かります"})
    if any(r.name == "stamina" for r in job.resources):
        rows.append({"key": "stamina_max", "label": "スタミナ上限", "display": "スタミナ上限",
                     "note": "戦闘開始時は満タン"})
    for row in rows:
        row["default"] = _default_base(tpl, row["key"])
    return rows


def _default_base(tpl, key):
    if key == "stamina_max":
        return next((r.maximum for r in tpl.job.resources if r.name == "stamina"), None)
    return getattr(tpl.stat, key)


def _base_displays(character):
    """基礎値の入力に対応する、戦闘開始時（バフ無し）の表示値。"""
    from optimizer.stat_weights import status_screen_final

    final = status_screen_final(character)
    stamina = next((r.maximum for r in character.job.resources if r.name == "stamina"), None)
    return {
        "endurance": final.hp,
        "season_strength": getattr(final, "season_strength", 0.0),
        "atk_refinement": final.atk_refinement,
        "matk_refinement": final.matk_refinement,
        "stamina_max": stamina,
    }


def fit_base_stat(data, key, target):
    """表示値（最大HP・祈り強度・精錬攻撃力）が `target` になる基礎値を求めたビルドを返す。

    表示値は基礎値に対して1次式なので、2点で傾きを取って解く（最大HP は耐久力から）。精錬攻撃力には下限があるので、
    2点は下限に掛からない所（今の値より上）で取る。
    """
    from optimizer.spec import STAT_OVERRIDES, build_character, template

    if key not in STAT_OVERRIDES:
        raise ValueError(f"上書きできない基礎値: {key}")
    target = float(target)
    if key == "stamina_max":
        data = dict(data, stat_overrides=_set_override(data, key, target))
        return {"spec": data, "value": target, "display": target}
    spec = spec_from_json(data)
    overrides = dict(spec.stat_overrides)
    base = overrides.get(key, _default_base(template(spec.template), key))

    def display(value):
        trial = spec.with_(stat_overrides=tuple({**overrides, key: value}.items()))
        return _base_displays(build_character(trial))[key]

    step = 1000.0
    low, high = display(base + step), display(base + 2 * step)
    if high == low:
        raise ValueError("この値は基礎値を変えても変わりません")
    value = base + step + (target - low) * step / (high - low)
    value = max(0.0, round(value))
    data = dict(data, stat_overrides=_set_override(data, key, value))
    return {"spec": data, "value": value, "display": display(value)}


def _set_override(data, key, value):
    overrides = [list(o) for o in data.get("stat_overrides") or () if o[0] != key]
    if value is not None:
        overrides.append([key, value])
    return overrides


# ---- ローテーション -----------------------------------------------------------
STANDARD_STEPS = ("press", "use", "wait", "wait_seconds", "basic_cancel", "imagines", "imagine", "if", "if_steps", "wait_until")
STEP_LABELS = {
    "press": "押す", "use": "即押し", "wait": "待つ", "wait_seconds": "秒数待つ", "basic_cancel": "通常攻撃キャンセル", "imagines": "イマジン入れ直し",
    "imagine": "イマジン1体入れ直し", "if": "もし〜なら", "if_steps": "もし〜なら（複数の手順）", "wait_until": "条件まで待つ",
    "crimson": "クリムゾンインパクト", "wrath_axe": "ラースアクスの続きの段", "final_strike": "最後の一撃", "crimson_blow": "クリムゾンブロウ",
    "axe_tap": "アクススパイラルを1ヒット前に中止", "auto_assist": "オートアシスト",
}
STANDARD_CONDITIONS = {
    "resource": ("resource", "op", "number"),
    "resource_pct": ("resource", "op", "ratio"),
    "remaining": ("skill", "op", "seconds"),
    "charges": ("skill", "op", "count"),
    "charge_remaining": ("skill", "op", "seconds"),
    "buff": ("skill", "op", "seconds"),
    "active": ("skill",),
    "ready": ("skill",),
    "channeling": ("skill",),
    "imagine_expired": ("skill",),
    "target_pct": ("op", "ratio"),
    "psychoscope": ("op", "seconds"),
    "effect": ("effect",),
    "effect_remaining": ("effect", "op", "seconds"),
    "effect_stacks": ("effect", "op", "count"),
    "uses": ("skill", "op", "count"),
    "not": ("condition",),
    "and": ("conditions",),
    "or": ("conditions",),
}
CONDITION_LABELS = {
    "resource": "リソースの量", "resource_pct": "リソースの割合", "remaining": "残りリキャスト（表示）",
    "charges": "チャージ数", "charge_remaining": "次のチャージまで（表示）", "buff": "スキルのバフの残り秒",
    "active": "スキルのバフが付いている", "ready": "使える（コストは見ない）", "channeling": "実行中",
    "imagine_expired": "イマジンが切れていて使える", "target_pct": "対象のHPの割合",
    "psychoscope": "心相晶の固有効果のリキャストの残り",
    "effect": "効果が付いている（アビリティなど）", "effect_remaining": "効果の残り秒（アビリティなど）",
    "effect_stacks": "効果のスタック数（アビリティなど）",
    "uses": "押して出た回数", "not": "〜でない", "and": "すべて満たす", "or": "どれかを満たす",
}
RESOURCE_LABELS = {
    "hp": "HP", "frame_energy": "霊火", "frame_soul": "炎魂", "crimson_gauge": "炎舞ゲージ",
    "stamina": "スタミナ",
}


def _step_kinds(steps, found):
    for step in steps:
        if step[0] == "if":
            _step_kinds((step[2],), found)
        elif step[0] == "if_steps":
            _step_kinds(step[2], found)
        elif step[0] not in STANDARD_STEPS:
            found.setdefault(step[0], len(step) - 1)


def _rotation_catalog(tpl):
    from optimizer.report import SKILL_DISPLAY_NAMES
    from scenarios.rotation_script import format_step

    job = tpl.job
    extra = {}
    script = tpl.rotation_script
    _step_kinds(script.steps if script else (), extra)
    for move in tpl.rotation_moves:
        _step_kinds(move, extra)
    for _, groups in tpl.mastery_moves:
        for move in groups:
            _step_kinds(move, extra)
    names = {**SKILL_DISPLAY_NAMES, **EXTRA_SKILL_NAMES, **RESOURCE_LABELS, **CONDITION_NAMES}
    fixed = [c.name for slot in job.skill_slots if slot.auto_equip for c in slot.candidates]
    step_skills = dict(tpl.rotation_step_skills)
    return {
        "default": None if script is None else {"steps": _lists(script.steps), "loop_from": script.loop_from},
        # `skill` / `skills` は、その手順が頼るスキル（装備していなければ画面の選択肢に出さない）
        "step_kinds": [
            {"kind": k, "label": STEP_LABELS.get(k, k), "extra": k not in STANDARD_STEPS,
             "skill": step_skills.get(k)}
            for k in (*STANDARD_STEPS, *extra)
        ],
        "conditions": [
            *({"kind": k, "label": CONDITION_LABELS[k], "args": list(a)} for k, a in STANDARD_CONDITIONS.items()),
            # ジョブ固有の条件（S4 の炎舞の熱き戦意中など）。そのテンプレートの候補に出てくるもの＝組めるもの
            *({"kind": k, "label": CONDITION_NAMES.get(k, k), "args": [], "extra": True}
              for k in _job_conditions(tpl.rotation_conditions)),
        ],
        "resources": [{"name": r.name, "label": RESOURCE_LABELS.get(r.name, r.name)} for r in job.resources],
        # 「スキルのバフ」の条件で選べるスキル（自分のバフ `スキルの型.Buff` を持つもの）
        "buff_skills": sorted({s.name for s in job.available_skills if _has_own_buff(s)}),
        # 「効果」の条件で選べるもの（アビリティ・心相晶などが付けるバフ。`scenarios/rotation_effects.py`）
        "effects": [
            {"name": name, "label": e.label, "stacks": e.stacks}
            for name, e in EFFECTS.items() if e.available_for(job.id)
        ],
        "fixed_skills": fixed,
        "skill_names": names,
        "moves": [
            {"steps": _lists(move), "text": " → ".join(format_step(step, names) for step in move),
             "skills": sorted({n for step in move for n in _skills_in(step, step_skills)})}
            for move in tpl.rotation_moves
        ],
        "condition_examples": [
            {"condition": _lists(c), "text": _format_condition(c, names)} for c in tpl.rotation_conditions
        ],
        # オートアシスト（双炎型の手順 `auto_assist`）で有効にできるスキル（`scenarios/formless_auto_assist.py`）
        "auto_assist_skills": [{"value": k, "label": v} for k, v in AUTO_SKILL_NAMES.items()],
    }


def _has_own_buff(skill):
    """「スキルのバフ」の条件が読めるスキルか（自分のバフを持つ。イマジンは効果時間のあるものだけ）。"""
    if not skill.name or getattr(skill, "Buff", None) is None:
        return False
    return skill.skill_type != "imagine" or bool(getattr(skill, "duration", 0))


def _job_conditions(conditions):
    """条件の候補に出てくるジョブ固有の条件の種類（引数の無いもの。not/and/or の中も）。"""
    found = []

    def walk(condition):
        kind = condition[0]
        if kind == "not":
            walk(condition[1])
        elif kind in ("and", "or"):
            for inner in condition[1:]:
                walk(inner)
        elif kind not in STANDARD_CONDITIONS and len(condition) == 1 and kind not in found:
            found.append(kind)

    for condition in conditions:
        walk(condition)
    return found


def _format_condition(condition, names):
    from scenarios.rotation_conditions import format_condition

    try:
        return format_condition(condition, names)
    except Exception:   # 表示だけなので、ジョブ固有の条件などは形のまま出す
        return str(condition)


def _skills_in(step, step_skills=None):
    """手順が触れるスキルの名前（条件の中も。`step_skills` は名前を書かずにスキルに頼る手順 → スキル名）。"""
    from scenarios.rotation_conditions import _SKILL_ARG

    def in_condition(condition):
        kind = condition[0]
        if kind == "not":
            yield from in_condition(condition[1])
        elif kind in ("and", "or"):
            for inner in condition[1:]:
                yield from in_condition(inner)
        elif kind in _SKILL_ARG and len(condition) > _SKILL_ARG[kind]:
            yield condition[_SKILL_ARG[kind]]

    kind = step[0]
    if step_skills and kind in step_skills:
        yield step_skills[kind]
    if kind in ("press", "use", "wait", "imagine", "basic_cancel") and len(step) > 1:
        yield step[1]
    elif kind == "if":
        yield from in_condition(step[1])
        yield from _skills_in(step[2], step_skills)
    elif kind == "if_steps":
        yield from in_condition(step[1])
        for inner in step[2]:
            yield from _skills_in(inner, step_skills)
    elif kind == "wait_until":
        yield from in_condition(step[1])


def _rotation_report(spec, character):
    """ローテーションの各手順の表示と、装備していないスキルに触れる手順。"""
    from optimizer.report import SKILL_DISPLAY_NAMES
    from optimizer.spec import build_rotation, template
    from scenarios.rotation_script import format_step

    names = {
        **SKILL_DISPLAY_NAMES, **EXTRA_SKILL_NAMES, **RESOURCE_LABELS, **CONDITION_NAMES,
        **{k: v for k, v in STEP_LABELS.items() if k not in STANDARD_STEPS},
    }
    script = spec.rotation_script
    step_skills = dict(template(spec.template).rotation_step_skills)
    equipped = {s.name for s in character.skills} | {"@imagine1", "@imagine2"}
    steps = []
    for step in script.steps:
        try:
            text = format_step(step, names)
        except Exception:
            text = str(step)
        missing = sorted({n for n in _skills_in(step, step_skills) if n not in equipped})
        steps.append({"text": text, "missing": missing})
    error = None
    try:
        build_rotation(spec)
    except Exception as exc:   # 組めない手順（形の誤り）はそのまま見せる
        error = f"{type(exc).__name__}: {exc}"
    return {"steps": steps, "loop_from": script.loop_from, "error": error}


def _skill_rank_catalog(job):
    """ランク（G）・レベル（Lv）を選べるスキルと、その値（`skills/skill_rank_tables.py`）。"""
    from game_data.skills.skill_grades import GradedSkill
    from game_data.skills.skill_rank_tables import DISPLAY, GEAR_RECAST_SPEED, MAX_GRADE, MAX_LEVEL, VALUES
    from optimizer.report import SKILL_DISPLAY_NAMES

    auto = {c.name for slot in job.skill_slots if slot.auto_equip for c in slot.candidates}

    def rates(values):
        return [f"{value * 100:.6g}%" for value in values]

    skills = []
    for cls in job.available_skills:
        if not issubclass(cls, GradedSkill):
            continue
        values = [
            {"label": label, "rates": rates(VALUES[key][0]), "fixed": list(VALUES[key][1])}
            for label, key in DISPLAY[cls.name]
        ]
        if cls.name == "burning_gear":
            values.insert(0, {"label": "リキャスト加速", "rates": rates(GEAR_RECAST_SPEED), "fixed": None})
        skills.append({"name": cls.name, "display_name": SKILL_DISPLAY_NAMES.get(cls.name, cls.name),
                       "auto": cls.name in auto, "values": values})
    return {"max_grade": MAX_GRADE, "max_level": MAX_LEVEL, "skills": skills}


def catalog(template_name):
    from webapp.service import battle_options as service_battle_options
    from game_data.allies import PARTY_ALLIES
    from game_data.consumables import CATEGORY_DISPLAY_NAMES, CONSUMABLE_REGISTRY
    from game_data.imagines.registry import imagine_name
    from optimizer.report import SKILL_DISPLAY_NAMES
    from optimizer.spec import template

    tpl = template(template_name)
    job = tpl.job
    slots = {slot.id: slot for slot in job.skill_slots}
    from webapp.imagine_order import in_kana_order
    imagine_lookup = {cls.name: cls for cls in job.season.imagines} if job.season.imagines else {}

    def skill(name):
        return {"name": name, "display_name": SKILL_DISPLAY_NAMES.get(name, name)}

    mastery = slots.get("mastery")
    imagines = in_kana_order(
        {**skill(imagine_name(n)), "rarity": getattr(imagine_lookup.get(imagine_name(n)), "rarity", None)}
        for n in dict.fromkeys(imagine_name(n) for n in tpl.imagines)
    )
    return {
        "template": tpl.name,
        "job": job.name,
        "season": job.season.id,
        "season_label": SEASON_LABELS.get(job.season.id, job.season.id),
        "duration": tpl.duration,
        "battle": {
            **service_battle_options(job),
            "template_target": tpl.target is not None,
            "template_target_label": template_target_label(tpl),
            "start_label": tpl.start_label,
            "uses_season_strength": bool(job.season.uses_season_strength),
        },
        "element": job.element,
        "equipment": _equipment_catalog(job),
        "mastery": {
            "capacity": mastery.capacity if mastery else 0,
            "choices": [skill(n) for n in (tpl.mastery_skills or [c.name for c in mastery.candidates])],
        },
        "skill_ranks": _skill_rank_catalog(job),
        "imagines": {"capacity": slots["imagine"].capacity if "imagine" in slots else 0, "choices": imagines},
        "consumables": [
            {"name": c.name, "display_name": c.display_name, "category": c.category,
             "category_label": CATEGORY_DISPLAY_NAMES.get(c.category, c.category),
             "description": describe_effects(
                 tuple(getattr(c, "EFFECTS", ())) + ((("dmg_bonus@elite", c.ELITE_DMG),) if getattr(c, "ELITE_DMG", 0) else ()))}
            for c in CONSUMABLE_REGISTRY if c.usable_in(job.season.id)
        ],
        "base_stats": _base_stat_catalog(tpl),
        "rotation": _rotation_catalog(tpl),
        "allies": [
            {"name": cls.name, "display_name": cls.display_name,
             "params": {k: d for k, (d, _) in cls.PARAMS.items()}}
            for cls in PARTY_ALLIES
        ],
        "abilities": _ability_catalog(tpl.ability_pattern),
        "patterns": _pattern_catalog(tpl),
        "oath_layout": {
            "steps": [dict(s) for s in OATH_STEPS], "links": OATH_LINKS, "anchors": OATH_BRANCH_ANCHORS,
            "unlock_levels": OATH_UNLOCK_LEVELS, "max_level": OATH_LEVEL_MAX,
        },
        "factors": _factors(tpl),
        "imprints": _imprints(job),
        "modules": {
            **_module_catalog(job),
            # テンプレートの一式（個体の無いビルドを開いたとき、合計が同じならこの個体を付ける）
            "template_items": module_items_to_json(tpl.module_items) if tpl.module_items else None,
            "template_totals": [list(m) for m in tpl.modules],
        },
        "module_conditions": _module_conditions(),
    }


# ---------------------------------------------------------------------------
# 評価
# ---------------------------------------------------------------------------

_MAIN_STAT_LABELS = {"strength": "筋力", "intellect": "知力", "agility": "敏捷"}


def _stats(character, job):
    """ステータス画面の値。ゲームの表示と同じ順・同じ区切りの組の並び（`[[{"label", "value", "unit"}, ...], ...]`）。

    メインステータスは1つめの組に、ほかの2つは3つめの組に出す。
    """
    from optimizer.stat_weights import status_screen_context

    context = status_screen_context(character)
    final, working = context.final_stat, context.working_stat
    physical = job.damage_type == "physical"
    kind = "物" if physical else "魔"
    element = {"fire": "火", "ice": "氷"}.get(job.element, job.element)

    def main_stat(name):
        up = getattr(working, f"{name}_up") + (working.main_stat_up if name == job.main_stat else 0)
        return number(_MAIN_STAT_LABELS[name], getattr(working, name) * (1 + up))

    def number(label, value):
        return {"label": label, "value": round(value), "unit": ""}

    def percent(label, value):
        return {"label": label, "value": value * 100, "unit": "%"}

    return [
        [
            number("最大HP", final.hp), number(f"{kind}攻", final.atk if physical else final.atk_magic),
            main_stat(job.main_stat), number("耐久力", working.endurance * (1 + working.endurance_up)),
        ],
        [
            *([number("祈り強度", final.season_strength)] if job.season.uses_season_strength else []),
            percent("会心", final.crit), percent("ファスト", final.fast), percent("幸運", final.luck),
            percent("器用さ", final.mastery), percent("万能", final.versatility),
        ],
        [
            *(main_stat(name) for name in ("strength", "intellect", "agility") if name != job.main_stat),
            number(f"精錬{kind}攻", final.atk_refinement if physical else final.matk_refinement),
            percent("物理増強" if physical else "魔法増強", final.physical_amp if physical else final.magic_amp),
            percent("攻撃速度", final.general_attack_speed), percent("詠唱速度", final.chant_speed),
            percent("会心ダメージ", final.dmg_crit), percent("幸運の一撃のダメージ倍率", final.dmg_luck),
        ],
        [
            number("全属性攻撃力", final.atk_all_element),
            number(f"{element}属性攻撃力", getattr(final, f"atk_{job.element}_element", 0.0)),
            number("全属性強度", working.all_element_strength), percent("全属性ボーナス", final.all_element_bonus),
            number(f"{element}属性強度", getattr(working, f"{job.element}_element_strength", 0.0)),
            percent(f"{element}属性ボーナス", getattr(final, f"{job.element}_element_bonus", 0.0)),
        ],
    ]


def _sub_stat_values(spec):
    """装備のステータス1〜3の値（完成度込み）。`{部位: [{"stage", "value"}, ...]}`（改鋳していないステータス3は無い）。"""
    from game_data.equipment.tables import sub_stat_value

    result = {}
    for piece in spec.equipment:
        try:
            equipment = piece.to_equipment()
            chosen = dict(zip(equipment.kind.chosen_stages, equipment.sub_stats))
            result[piece.slot] = [
                {"stage": stage, "value": sub_stat_value(
                    equipment.kind, equipment.slot, equipment.level, stage, equipment.completeness)}
                for stage in equipment.kind.stages if stage not in chosen or chosen[stage] is not None
            ]
        except ValueError:
            continue        # 組めない装備（誤りは `evaluate` が出す）
    return result


def evaluate(data):
    """組めるかとステータス。組めなければ `{"ok": False, "error": 文言}`。"""
    from optimizer.battle import describe as describe_battle
    from optimizer.spec import build_character, factor_capacities, template

    try:
        spec = spec_from_json(data)
        character = build_character(spec)
    except (ValueError, KeyError, TypeError) as error:
        return {"ok": False, "error": str(error)}
    tpl = template(spec.template)
    pattern = tpl.ability_pattern
    capacities = factor_capacities(spec)
    season = tpl.job.season
    used = {}
    circuits = [0, 0, 0]
    for name in spec.factors:
        factor = season.factor(name)
        used[factor.factor_type.name] = used.get(factor.factor_type.name, 0) + 1
        for i, n in enumerate(getattr(factor, "CIRCUITS", (0, 0, 0))):
            circuits[i] += n
    rotation = _rotation_report(spec, character)
    missing = sorted({n for step in rotation["steps"] for n in step["missing"]})
    return {
        "ok": not missing and rotation["error"] is None,
        "error": rotation["error"] or (
            f"ローテーションが装備していないスキルに触れています: {', '.join(missing)}" if missing else None
        ),
        "rotation": rotation,
        "base_stats": _base_displays(character),
        "stats": _stats(character, tpl.job),
        "sub_stat_values": _sub_stat_values(spec),
        "ability_points": {
            "used": len(spec.abilities) + (pattern.fixed_first_half_points or 0),
            "limit": pattern.point_limit,
        },
        "factor_slots": {
            t.name: {"capacity": n, "used": used.get(t.name, 0)} for t, n in capacities.items()
        },
        "circuits": circuits,
        "modules": _module_summary(spec),
        "battle": describe_battle(spec, tpl),
    }


def _simulate_chunk(data, seeds):
    from optimizer.evaluator import mean_result

    seeds = tuple(seeds)
    result = mean_result(spec_from_json(data), seeds)
    return {
        "runs": result.runs, "mean": result.total_damage, "stdev": result.stdev,
        "skill_damage": result.skill_damage, "skill_count": result.skill_count,
        "skill_lucky": result.skill_lucky, "skill_luck_damage": result.skill_luck_damage,
        "totals": dict(zip(seeds, result.totals)),
    }


PROBE_RUNS = 8


def dead_steps(spec, runs):
    """seed 0..runs-1 のどれでも一度も出なかった押す/即押しの手の番号（最適化の `_dead_steps` と同じ）。"""
    from optimizer.evaluator import fired_steps
    from scenarios.rotation_script import is_probed

    fired = fired_steps(spec, range(runs))
    return [
        index for index, step in enumerate(spec.rotation_script.steps)
        if is_probed(step) and index not in fired
    ]


def _check_runnable(spec):
    from optimizer.spec import build_character

    report = _rotation_report(spec, build_character(spec))   # 組めないビルドはここで弾く（ValueError）
    missing = sorted({n for step in report["steps"] for n in step["missing"]})
    if report["error"] or missing:
        raise ValueError(report["error"] or f"ローテーションが装備していないスキルに触れています: {', '.join(missing)}")


def _measure(datas, runs, pool):
    """ビルドごとに seed 0..runs-1 を測った `_simulate_chunk` の結果の並び（`pool` があれば並列）。"""
    if pool is None:
        return [[_simulate_chunk(data, range(runs))] for data in datas]
    workers = max(1, min(runs, os.cpu_count() or 1))
    parts = [list(range(i, runs, workers)) for i in range(workers)]
    jobs = [(data, part) for data in datas for part in parts]
    results = list(pool.map(_simulate_chunk, [d for d, _ in jobs], [p for _, p in jobs]))
    return [results[i * len(parts):(i + 1) * len(parts)] for i in range(len(datas))]


def _combine(chunks):
    total = sum(c["runs"] for c in chunks)
    mean = sum(c["mean"] * c["runs"] for c in chunks) / total
    # 分けて測った平均と標準偏差から全体の標準偏差を戻す
    squares = sum((c["runs"] - 1) * c["stdev"] ** 2 + c["runs"] * (c["mean"] - mean) ** 2 for c in chunks)
    stdev = (squares / (total - 1)) ** 0.5 if total > 1 else 0.0
    totals = {}
    for c in chunks:
        totals.update(c["totals"])
    return total, mean, stdev, [totals[seed] for seed in sorted(totals)]


LUCKY_STRIKE = "lucky_strike"   # スキル別の内訳の「幸運の一撃」の行（スキルではない）


def simulate(data, runs=32, pool=None, baseline=None):
    """`Scenario.mean(runs)` と同じ（seed 0..runs-1 の平均）。`pool` があれば seed を分けて並列に測る。

    `baseline`（別のビルド）を渡すと、同じ seed で測って差（seed ごとの差から求めた標準誤差つき）も返す。
    """
    from optimizer.report import skill_display_name
    from optimizer.spec import battle_duration, template

    spec = spec_from_json(data)
    _check_runnable(spec)
    if baseline is not None:
        _check_runnable(spec_from_json(baseline))
    runs = max(1, min(int(runs), 1024))
    started = time.time()
    measured = _measure([data] if baseline is None else [data, baseline], runs, pool)
    chunks = measured[0]
    total, mean, stdev, totals = _combine(chunks)
    skills = {}
    # ゲームのログと同じく、幸運の一撃は元のスキルから分けて、全部のスキルの分を1行にまとめる
    strike = {"damage": 0.0, "count": 0.0}
    for c in chunks:
        for name, value in c["skill_damage"].items():
            entry = skills.setdefault(name, {"damage": 0.0, "count": 0.0})
            luck = c["skill_luck_damage"].get(name, 0.0)
            entry["damage"] += (value - luck) * c["runs"] / total
            strike["damage"] += luck * c["runs"] / total
            entry["count"] += c["skill_count"].get(name, 0.0) * c["runs"] / total
            strike["count"] += c["skill_lucky"].get(name, 0.0) * c["runs"] / total
    if strike["damage"] > 0:
        skills[LUCKY_STRIKE] = strike
    duration = battle_duration(spec, template(spec.template))
    rows = sorted(
        ({"name": name, "display_name": EXTRA_SKILL_NAMES.get(name) or skill_display_name(name), **entry}
         for name, entry in skills.items()),
        key=lambda row: -row["damage"],
    )
    result = {
        "dead_steps": dead_steps(spec, min(total, PROBE_RUNS)),
        "runs": total, "mean": mean, "standard_error": stdev / total ** 0.5 if total > 1 else 0.0,
        "dps": mean / duration if duration else None, "duration": duration,
        "skills": rows,
    }
    if baseline is not None:
        base_total, base_mean, base_stdev, base_totals = _combine(measured[1])
        diffs = [(a - b) / base_mean for a, b in zip(totals, base_totals)]
        gain = sum(diffs) / len(diffs)
        spread = (sum((d - gain) ** 2 for d in diffs) / (len(diffs) - 1)) ** 0.5 if len(diffs) > 1 else 0.0
        result["baseline"] = {
            "mean": base_mean, "standard_error": base_stdev / base_total ** 0.5 if base_total > 1 else 0.0,
            "gain": gain, "gain_se": spread / len(diffs) ** 0.5 if len(diffs) > 1 else 0.0,
        }
    result["seconds"] = time.time() - started
    return result


# ---------------------------------------------------------------------------
# 保存したときの計算の記録（版が変わって計算の結果が変わったことに気づけるように）
# ---------------------------------------------------------------------------
# 同じ seed なら同じ値になる（DLL・WASM・Python でも同じ）ので、測り直した値が違えば計算が変わっている。

MEASURE_RUNS = 64          # 画面の「平均ダメージを測る」の既定と同じ本数（同じ数字が出る）
SLOW_MEASURE_RUNS = 8      # Rust の戦闘で回せないビルド
SAME_VALUE = 1e-9          # これより小さい差（足す順番による最後の桁のずれ）は同じとみなす


def _measurement(data, runs):
    from version import VERSION

    _check_runnable(spec_from_json(data))
    result = _simulate_chunk(data, range(runs))
    return {"version": VERSION, "runs": runs, "mean": result["mean"], "skills": dict(result["skill_damage"])}


def measure_build(data):
    """今の版で測った記録（版・本数・平均・スキル別のダメージ）。測れないビルドなら None。"""
    from native_sim.runner import run_detail_native

    try:
        fast = run_detail_native(spec_from_json(data), (0,)) is not None
        return _measurement(data, MEASURE_RUNS if fast else SLOW_MEASURE_RUNS)
    except Exception:   # 組みかけのビルドも保存・書き出しはできる
        return None


def _valid_measurement(measured):
    """ファイル・URL から読んだ記録を確かめる（形が違えば None＝記録なし）。"""
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0

    if not isinstance(measured, dict):
        return None
    version, runs, mean, skills = (measured.get(key) for key in ("version", "runs", "mean", "skills"))
    if not (isinstance(version, str) and re.fullmatch(r"[0-9A-Za-z.+-]{1,20}", version)
            and type(runs) is int and 1 <= runs <= MEASURE_RUNS and number(mean) and mean > 0
            and isinstance(skills, dict) and len(skills) <= 200 and all(number(v) for v in skills.values())):
        return None
    return {"version": version, "runs": runs, "mean": mean, "skills": skills}


def check_measurement(data, measured):
    """保存したときの記録 `measured` と、同じ seed で今測った値を比べる。

    `status` は same（同じ）・changed（変わった）・failed（今の版では計算できない）・unrecorded（記録が無い）。
    """
    from optimizer.report import skill_display_name
    from version import VERSION

    before = _valid_measurement(measured)
    if before is None:
        return {"status": "unrecorded", "version": VERSION}
    result = {"before": {k: before[k] for k in ("version", "runs", "mean")}, "version": VERSION}
    try:
        after = _measurement(data, before["runs"])
    except Exception as error:   # 規則が変わって組めなくなった・無くなったものを使っている
        return {**result, "status": "failed", "error": str(error) or type(error).__name__}

    def differs(a, b):
        return abs(a - b) > SAME_VALUE * before["mean"]

    skills = [
        {"name": EXTRA_SKILL_NAMES.get(name) or skill_display_name(name), "before": a, "after": b}
        for name in ({**before["skills"], **after["skills"]} if before["skills"] else ())   # 共有の URL は合計だけ
        for a, b in [(before["skills"].get(name, 0.0), after["skills"].get(name, 0.0))] if differs(a, b)
    ]
    changed = bool(skills) or differs(before["mean"], after["mean"])
    return {
        **result, "status": "changed" if changed else "same", "mean": after["mean"],
        "gain": after["mean"] / before["mean"] - 1,
        "skills": sorted(skills, key=lambda row: -abs(row["after"] - row["before"])),
    }


# ---------------------------------------------------------------------------
# 2つのビルドの違い（最適化の出発点と結果など）
# ---------------------------------------------------------------------------

def _multiset_diff(before, after):
    """(外したもの, 足したもの)。同じものが複数あってもよい（映痕・因子）。"""
    rest = list(after)
    removed = []
    for item in before:
        if item in rest:
            rest.remove(item)
        else:
            removed.append(item)
    return removed, rest


def _rotation_diff(before, after, names):
    """手順の文の並びの差（`difflib`）。各行は {"op": same/added/removed, "text", "loop"}。

    `loop` はその行が周回の先頭か（比べるのは文だけなので、周回の先頭がずれただけなら差にならない）。
    """
    import difflib
    from scenarios.rotation_script import format_step

    def lines(script):
        result = []
        for step in script.steps:
            try:
                result.append(format_step(step, names))
            except Exception:
                result.append(str(step))
        return result

    a, b = lines(before), lines(after)
    rows = []

    def add(op, texts, start, loop_from):
        rows.extend(
            {"op": op, "text": text, "loop": start + i == loop_from} for i, text in enumerate(texts)
        )

    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            add("same", b[j1:j2], j1, after.loop_from)
            continue
        add("removed", a[i1:i2], i1, before.loop_from)
        add("added", b[j1:j2], j1, after.loop_from)
    return rows


def _imprint_label(spec):
    from game_data.imprints.imprint import IMPRINT_EFFECTS

    effects = {e.name: e for e in IMPRINT_EFFECTS}
    name, _, value = spec.partition(":")
    effect = effects.get(name)
    if effect is None:
        return spec
    try:
        amount = float(value)
    except ValueError:
        return effect.display_name
    return f"{effect.display_name} {amount * 100:g}%" if abs(amount) < 1 else f"{effect.display_name} {amount:g}"


def spec_diff(before_json, after_json):
    """2つのビルドの違いを画面の節ごとに並べる。

    返すのは `[{"title", "items": [{"op": added/removed/changed, "text", "before"?, "after"?, "note"?}]}]`
    （違いの無い節は含めない）と、ローテーションが違えば手順の並びの差 `rotation`。
    """
    from game_data.consumables import CONSUMABLE_REGISTRY
    from game_data.equipment.equipment_slot import EquipmentSlot
    from game_data.skills.skill_rank_tables import MAX_GRADE, MAX_LEVEL
    from optimizer.ability_tree import AbilityTree
    from optimizer.report import (
        SKILL_DISPLAY_NAMES, _piece_line, _piece_mark, skill_display_name,
    )
    from optimizer.spec import refinement_of
    from optimizer.battle import describe as describe_battle
    from optimizer.spec import template

    before, after = spec_from_json(before_json), spec_from_json(after_json)
    tpl_before, tpl_after = template(before.template), template(after.template)
    sections = []

    def section(title, items):
        if items:
            sections.append({"title": title, "items": items})

    def set_items(old, new, label):
        removed, added = _multiset_diff(old, new)
        return (
            [{"op": "removed", "text": label(n)} for n in removed]
            + [{"op": "added", "text": label(n)} for n in added]
        )

    # 装備（部位ごと）
    old_pieces = {p.slot: p for p in before.equipment}
    items = []
    for piece in after.equipment:
        old = old_pieces.pop(piece.slot, None)
        if old == piece:
            continue
        slot = EquipmentSlot(piece.slot).display_name
        if old is None:
            items.append({"op": "added", "text": _piece_line(piece).strip()})
        else:
            items.append({
                "op": "changed", "text": slot,
                "before": _piece_line(old).strip(), "after": _piece_line(piece).strip(),
                "note": _piece_mark(piece, old).strip(" ★"),
            })
    items += [{"op": "removed", "text": _piece_line(p).strip()} for p in old_pieces.values()]
    section("装備", items)

    old_refine, new_refine = dict(refinement_of(before)), dict(refinement_of(after))
    section("精錬", [
        {
            "op": "changed", "text": EquipmentSlot(slot).display_name,
            "before": f"Lv{old_refine.get(slot, 0)}", "after": f"Lv{new_refine.get(slot, 0)}",
        }
        for slot in (s.value for s in EquipmentSlot)
        if old_refine.get(slot, 0) != new_refine.get(slot, 0)
    ])

    section("スキル・イマジン", set_items(before.skills, after.skills, skill_display_name))

    old_ranks, new_ranks = ({name: (grade, level) for name, grade, level in s.skill_ranks} for s in (before, after))

    def rank_text(rank):
        grade, level = rank or (MAX_GRADE, MAX_LEVEL)
        return f"G{grade}・Lv{level}"

    section("スキルのランク・レベル", [
        {"op": "changed", "text": SKILL_DISPLAY_NAMES.get(name, name),
         "before": rank_text(old_ranks.get(name)), "after": rank_text(new_ranks.get(name))}
        for name in sorted(old_ranks.keys() | new_ranks.keys()) if old_ranks.get(name) != new_ranks.get(name)
    ])

    consumables = {c.name: c.display_name for c in CONSUMABLE_REGISTRY}
    section("料理・薬", set_items(before.consumables, after.consumables, lambda n: consumables.get(n, n)))
    section("味方のバフ", set_items(before.allies, after.allies, str))
    battle_before = describe_battle(before, tpl_before)
    battle_after = describe_battle(after, tpl_after)
    section("戦闘の条件", [] if battle_before == battle_after else [
        {"op": "changed", "text": "戦闘の条件", "before": battle_before, "after": battle_after},
    ])

    items = []
    pattern_before, pattern_after = tpl_before.factor_pattern, tpl_after.factor_pattern
    if pattern_before is not pattern_after:
        items.append({
            "op": "changed", "text": "心相投影",
            "before": pattern_before.display_name, "after": pattern_after.display_name,
        })
    else:
        def option_name(branch, choice):
            return "選ばない" if choice is None else branch.option(choice).display_name

        for branch, old, new in zip(pattern_after.branches, before.factor_selections, after.factor_selections):
            if old != new:
                items.append({
                    "op": "changed", "text": branch.display_name,
                    "before": option_name(branch, old), "after": option_name(branch, new),
                })
    if before.oath_level != after.oath_level:
        def level_text(level):
            return "指定なし" if level is None else f"Lv{level}"
        items.append({
            "op": "changed", "text": "心相晶のレベル",
            "before": level_text(before.oath_level), "after": level_text(after.oath_level),
        })
    if before.removed_nodes != after.removed_nodes:
        def removed_text(removed):
            names = {"core": "固有効果", "refinement": "精錬"}
            return "・".join(names.get(key, key) for key in removed) or "なし"
        items.append({
            "op": "changed", "text": "外したノード",
            "before": removed_text(before.removed_nodes), "after": removed_text(after.removed_nodes),
        })
    items += set_items(before.factors, after.factors, str)
    section("心相儀・因子", items)
    section("映痕", set_items(before.imprints, after.imprints, _imprint_label))

    # アビリティ（名前付きのノードだけ。数値ノードは数だけ）
    tree = AbilityTree(tpl_after.ability_pattern)
    nodes = tree.nodes
    if tpl_before.ability_pattern is tpl_after.ability_pattern:
        old_named, new_named = tree.named(before.abilities), tree.named(after.abilities)
        items = set_items(sorted(old_named), sorted(new_named), lambda n: nodes[n].display_name)

        def stat_counts(abilities):
            counts = {}
            for node_id in abilities:
                if not tree.is_named(node_id):
                    name = nodes[node_id].display_name
                    counts[name] = counts.get(name, 0) + 1
            return counts

        old_counts, new_counts = stat_counts(before.abilities), stat_counts(after.abilities)
        for name in sorted(set(old_counts) | set(new_counts)):
            if old_counts.get(name, 0) != new_counts.get(name, 0):
                items.append({
                    "op": "changed", "text": f"数値ノード {name}",
                    "before": f"×{old_counts.get(name, 0)}", "after": f"×{new_counts.get(name, 0)}",
                })
        section("アビリティ", items)

    old_modules = {r["name"]: r for r in _module_summary(before)["totals"]}
    new_modules = {r["name"]: r for r in _module_summary(after)["totals"]}
    items = []
    for name in dict.fromkeys([*new_modules, *old_modules]):
        old, new = old_modules.get(name), new_modules.get(name)
        if old and new and old["total"] == new["total"]:
            continue
        label = (new or old)["display_name"]
        items.append({
            "op": "changed" if old and new else ("added" if new else "removed"), "text": label,
            "before": f"{old['total']}（Lv{old['level']}）" if old else "なし",
            "after": f"{new['total']}（Lv{new['level']}）" if new else "なし",
        })
    section("モジュール（効果ごとの合計）", items)

    overrides_before, overrides_after = dict(before.stat_overrides), dict(after.stat_overrides)
    section("基礎値", [
        {"op": "changed", "text": key,
         "before": f"{overrides_before[key]:g}" if key in overrides_before else "既定",
         "after": f"{overrides_after[key]:g}" if key in overrides_after else "既定"}
        for key in sorted(set(overrides_before) | set(overrides_after))
        if overrides_before.get(key) != overrides_after.get(key)
    ])

    names = {
        **SKILL_DISPLAY_NAMES, **EXTRA_SKILL_NAMES, **RESOURCE_LABELS, **CONDITION_NAMES,
        **{k: v for k, v in STEP_LABELS.items() if k not in STANDARD_STEPS},
    }
    rotation = None
    if before.rotation_script != after.rotation_script:
        rotation = _rotation_diff(before.rotation_script, after.rotation_script, names)
        changed = sum(row["op"] != "same" for row in rotation)
        if before.rotation_script.loop_from != after.rotation_script.loop_from and not changed:
            text = "周回の先頭が違います（下の手順の差）"
        else:
            text = f"{changed} 行が違います（下の手順の差）"
        section("ローテーション", [{"op": "changed", "text": text}])
    return {"sections": sections, "rotation": rotation}


def job_build(best_path, start_path=None):
    """最適化のジョブの結果（と出発点）を画面のビルドにする。"""
    from optimizer.spec import load_spec

    best = with_module_items(spec_to_json(load_spec(best_path)))
    if start_path is None:
        return {"spec": best, "start": None, "diff": None}
    start = with_module_items(spec_to_json(load_spec(start_path)))
    return {"spec": best, "start": start, "diff": spec_diff(start, best)}


# ---------------------------------------------------------------------------
# 保存
# ---------------------------------------------------------------------------

class BuildStore:
    """名前を付けて保存したビルド（1つ1ファイルの JSON）。"""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, build_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", build_id or ""):
            raise ValueError("ビルドの id が正しくありません")
        return self.root / f"{build_id}.json"

    def list(self):
        items = []
        for path in self.root.glob("*.json"):
            try:
                data = json.loads(read_text_retrying(path))
            except (OSError, ValueError):
                continue
            items.append({
                "id": path.stem, "name": data.get("name", path.stem), "saved": data.get("saved"),
                "template": data.get("spec", {}).get("template"), "preset": data.get("preset"),
                "condition": data.get("condition"),
            })
        return sorted(items, key=lambda item: item["saved"] or 0, reverse=True)

    def load(self, build_id):
        path = self._path(build_id)
        if not path.is_file():
            raise ValueError(f"ビルドが見つかりません: {build_id}")
        return json.loads(read_text_retrying(path))

    def save(self, name, spec, preset=None, build_id=None, condition=None, measured=None):
        """`measured` は保存したときの計算の記録（`measure_build`）。`preset` はビルドの最適化の条件の元のプリセット、`condition` は保存した条件を選んだときそのキー（"cond:<id>"）。"""
        spec_from_json(spec)   # 形を確かめる
        if condition is not None and not re.fullmatch(r"cond:[A-Za-z0-9_-]{1,64}", str(condition)):
            raise ValueError("最適化の条件のキーが正しくありません")
        if build_id is None:
            build_id = time.strftime("%Y%m%d-%H%M%S-") + os.urandom(3).hex()
        record = {"name": name or build_id, "saved": time.time(), "preset": preset, "spec": spec}
        if condition is not None:
            record["condition"] = condition
        if measured is not None:
            record["measured"] = measured
        self._write(build_id, record)
        return {"id": build_id, **record}

    def _write(self, build_id, record):
        write_text_atomic(self._path(build_id), json.dumps(record, ensure_ascii=False, indent=2))

    def update_measured(self, build_id):
        """保存したビルドの計算の記録を、今の版で測ったものにする（ビルドはそのまま）。"""
        record = self.load(build_id)
        measured = measure_build(record["spec"])
        if measured is None:
            raise ValueError("今の版では計算できないビルドです")
        self._write(build_id, {**record, "measured": measured})
        return measured

    def delete(self, build_id):
        path = self._path(build_id)
        if path.is_file():
            path.unlink()

    def write_pickle(self, spec, path):
        """最適化の出発点（`optimize.py --start` が読む pickle）に書く。"""
        from optimizer.spec import save_spec

        save_spec(path, spec_from_json(spec))
