"""最適化の結果を人が読める形にする。"""

from game_data.allies import make_ally
from game_data.consumables import CATEGORY_DISPLAY_NAMES, CONSUMABLE_REGISTRY
from game_data.equipment.equipment_kind import EQUIPMENT_KINDS
from game_data.equipment.equipment_series import EQUIPMENT_SERIES
from game_data.equipment.equipment_slot import EquipmentSlot
from game_data.equipment.gem import GEMS
from game_data.equipment.gem_attach import needs_reattach
from game_data.equipment.rare_stat import RAID_RARE_STATS, RARE_STATS, WEAPON_MODS
from game_data.equipment.sub_stat import SubStat
from game_data.imagines.registry import IMAGINE_REGISTRY, split_refine
from optimizer.ability_tree import AbilityTree
from optimizer.rotation_search import complexity
from optimizer.spec import factor_capacities, ordered_abilities, refinement_of, template
from scenarios.twin_striker_crimson import CONDITION_NAMES as CRIMSON_CONDITION_NAMES
from scenarios.twin_striker_formless import CONDITION_NAMES as FORMLESS_CONDITION_NAMES
from scenarios.rotation_script import format_step


SKILL_DISPLAY_NAMES = {
    **{imagine.name: imagine.display_name for imagine in IMAGINE_REGISTRY},
    "burning_rush": "バーニングラッシュ",
    "lava_impact": "ラーヴァインパクト",
    "burning_cross": "バーニングクロス",
    "ignition": "イグニッション",
    "blaze_axe": "ブレイズアクス",
    "blazing_swing": "ブレイズスイング",
    "vortex_impact": "ヴォルテクスインパクト",
    "twin_rush": "ツインラッシュ",
    "wrath_axe": "ラースアクス",
    "axe_spiral": "アクススパイラル",
    "burning_gear": "バーニングギア",
    "spiral_blow": "スパイラルブロウ",
    "crimson_blow": "クリムゾンブロウ",
    "crimson_blow_2": "クリムゾンブロウ（2段目）",
    "energy_reflux": "エネルギー回流",
    "wrath_axe_2": "ラースアクス（2段目）",
    "wrath_axe_3": "ラースアクス（3段目）",
    "wrath_axe_4": "ラースアクス（4段目）",
}
# ジョブ固有の条件の表示名（炎舞・双炎型）
CONDITION_NAMES = {**CRIMSON_CONDITION_NAMES, **FORMLESS_CONDITION_NAMES}
GEM_GRADE_NAMES = {"normal": "通常", "sei": "精", "kiwami": "極"}


def _by_name(items):
    return {item.name: item for item in items}


_KINDS = _by_name(EQUIPMENT_KINDS)
_SERIES = _by_name(EQUIPMENT_SERIES)
_GEMS = _by_name(GEMS)
_RARES = _by_name(RARE_STATS + RAID_RARE_STATS + WEAPON_MODS)
_CONSUMABLES = _by_name(CONSUMABLE_REGISTRY)


def _factor_line(name, season):
    factor = season.factor(name)    # 一覧はグレードごとのクラスを持つ
    doc = next((cls.__doc__ for cls in factor.__mro__ if cls.__doc__), "") or ""
    summary = doc.strip().splitlines()[0] if doc.strip() else ""
    return f"{name}（{summary}）" if summary else name


def _piece_line(piece):
    slot = EquipmentSlot(piece.slot).display_name
    kind = _KINDS[piece.kind].display_name
    parts = [f"{slot:<6} {kind}{piece.level}"]
    if piece.quality != "gold" or piece.completeness != 100:
        quality = "紫・" if piece.quality == "purple" else ""
        parts.append(f"({quality}完成度{piece.completeness})")
    if piece.series:
        parts.append(f"[{_SERIES[piece.series].display_name}]")
    if piece.sub_stats:
        parts.append("/".join("なし" if s is None else SubStat.coerce(s).display_name for s in piece.sub_stats))
    if piece.rare_stat:
        parts.append(f"レア: {_RARES[piece.rare_stat].display_name}")
    if piece.mods:
        parts.append("改造: " + "/".join("なし" if m is None else _RARES[m].display_name for m in piece.mods))
    if piece.gem:
        grade = GEM_GRADE_NAMES.get(piece.gem_grade, piece.gem_grade)
        parts.append(f"ジェム: {_GEMS[piece.gem].display_name}（{grade}）")
    return "  ".join(parts)


def _piece_mark(piece, before):
    """出発点の同じ部位と比べた印（変更なし／ステータス3だけ／ジェムの付け直し）。"""
    if before is None or piece == before:
        return ""
    if needs_reattach(before, piece):
        return "  ★ ジェムの付け直し"
    gem_changed = (piece.gem, piece.gem_grade) != (before.gem, before.gem_grade)
    return "  ★ ジェムだけ" if gem_changed and piece.sub_stats == before.sub_stats else (
        "  ★ ステータス3とジェム" if gem_changed else "  ★ ステータス3だけ（同じ装備のまま）"
    )


def _diff_mark(value, before):
    return "" if before is None or value in before else "  ★"


def format_build(spec, start=None):
    """ビルドを行の列にする。`start` を渡すと、出発点から変わった所に★を付ける。"""
    tpl = template(spec.template)
    tree = AbilityTree(tpl.ability_pattern)
    lines = []

    lines.append("■ イマジン（スキル）")
    for name in spec.skills:
        mark = _diff_mark(name, None if start is None else start.skills)
        lines.append(f"  {skill_display_name(name)}{mark}")

    lines.append("■ 料理・薬")
    if not spec.consumables:
        lines.append("  なし")
    for name in spec.consumables:
        item = _CONSUMABLES[name]
        mark = _diff_mark(name, None if start is None else start.consumables)
        category = CATEGORY_DISPLAY_NAMES[item.category]
        lines.append(f"  {category}: {item.display_name}（{item.__doc__.split(': ', 1)[-1]}）{mark}")

    lines.append("■ 味方のバフ（条件。最適化では動かさない）")
    if not spec.allies:
        lines.append("  なし")
    for name in spec.allies:
        lines.append(f"  {make_ally(name).describe()}")

    level = "" if spec.oath_level is None else f"・心相晶 Lv{spec.oath_level}"
    if spec.removed_nodes:
        names = {"core": "固有効果", "refinement": "精錬"}
        level += "・外したノード " + "・".join(names.get(key, key) for key in spec.removed_nodes)
    lines.append("■ 因子パターン（" + tpl.factor_pattern.display_name + level + "）の分岐")
    for branch, choice in zip(tpl.factor_pattern.branches, spec.factor_selections):
        if choice is None:
            locked = not tpl.factor_pattern.unlocked(branch, spec.oath_level, spec.removed_nodes)
            lines.append(f"  {branch.display_name}: {'未解放' if locked else '選ばない'}")
            continue
        node = branch.option(choice)
        side = ("左", "右")[choice] if len(branch.options) == 2 else f"{choice + 1}番目"
        lines.append(f"  {branch.display_name}: {side} = {node.display_name}")
    capacities = factor_capacities(spec)
    lines.append(
        "  枠: " + " / ".join(f"{t.name}={n}" for t, n in capacities.items())
    )

    lines.append("■ 因子")
    for name in spec.factors:
        mark = _diff_mark(name, None if start is None else start.factors)
        lines.append(f"  {_factor_line(name, tpl.job.season)}{mark}")
    if spec.imprints:
        lines.append(f"■ 映痕（{len(spec.imprints)}）")
        counts = {}
        for imprint in spec.imprints:
            counts[imprint] = counts.get(imprint, 0) + 1
        for imprint, count in counts.items():
            mark = _diff_mark(imprint, None if start is None else start.imprints)
            lines.append(f"  {imprint}" + (f" ×{count}" if count > 1 else "") + mark)

    lines.append(
        f"■ アビリティ（{len(spec.abilities)}ノード。名前付き "
        f"{len(tree.named(spec.abilities))}）"
    )
    stat_counts = {}
    for node_id in ordered_abilities(tpl.ability_pattern, spec.abilities):
        node = tree.nodes[node_id]
        if tree.is_named(node_id):
            mark = _diff_mark(node_id, None if start is None else start.abilities)
            half = "後" if node.section == "second" else "前"
            lines.append(f"  [{half}] {node.display_name}（{node_id}）{mark}")
        else:
            stat_counts[node.display_name] = stat_counts.get(node.display_name, 0) + 1
    lines.append(
        "  数値ノード: " + " / ".join(f"{k}×{v}" for k, v in stat_counts.items())
    )
    if start is not None:
        dropped = tree.named(start.abilities) - tree.named(spec.abilities)
        for node_id in sorted(dropped):
            lines.append(f"  （外した: {tree.nodes[node_id].display_name}）")

    lines.append("■ 装備（★＝出発点から変更。ステータス1・2などが変わればジェムも付け直し）")
    before = {} if start is None else {p.slot: p for p in start.equipment}
    for piece in spec.equipment:
        lines.append(f"  {_piece_line(piece)}{_piece_mark(piece, before.get(piece.slot))}")
    refinement = refinement_of(spec)
    if refinement:
        lines.append("  精錬: " + "・".join(
            f"{EquipmentSlot(slot).display_name} Lv{level}" for slot, level in refinement
        ))

    if spec.skill_ranks:
        lines.append("  スキルのランク・レベル（書いていないものは G6・Lv30）: " + "・".join(
            f"{SKILL_DISPLAY_NAMES.get(name, name)} G{grade} Lv{level}" for name, grade, level in spec.skill_ranks
        ))

    lines += format_rotation(spec, start=start)
    return lines


def format_rotation(spec, start=None):
    """ローテーションの手順。`start` と違えば見出しに★を付け、出発点の手順も並べる。"""
    script = spec.rotation_script
    before = None if start is None else start.rotation_script
    changed = before is not None and before != script
    lines = [f"■ ローテーション（手数 {complexity(script)}）" + ("  ★（出発点から変更）" if changed else "")]
    lines += _script_lines(script)
    if changed:
        lines.append("  （出発点の手順）")
        lines += _script_lines(before)
    return lines


def _script_lines(script):
    names = {**SKILL_DISPLAY_NAMES, **CONDITION_NAMES, "crimson": "クリムゾンインパクト"}

    def line(step):
        if step == ("crimson",):
            return "派生したクリムゾンインパクトを押す"
        if step == ("final_strike",):
            return "派生した最後の一撃を押す"
        if step == ("wrath_axe",):
            return "ラースアクスの続きの段を押す"
        return format_step(step, names)

    lines = ["    [開幕]"]
    lines += [f"      {line(step)}" for step in script.opening]
    lines.append("    [周回]")
    lines += [f"      {line(step)}" for step in script.cycle]
    return lines


def format_stats(spec):
    """戦闘開始時（バフ無し）の主なステータス。"""
    from optimizer.spec import build_character
    from optimizer.stat_weights import status_screen_final

    final = status_screen_final(build_character(spec))
    rows = (
        ("会心率", final.crit), ("幸運率", final.luck), ("ファスト", final.fast),
        ("攻撃速度", final.attack_speed), ("器用", final.mastery),
        ("万能", final.versatility), ("火属性ボーナス", final.fire_element_bonus),
    )
    lines = ["■ ステータス（スキルのバフ無し。料理・薬は込み）"]
    lines.append(
        f"  物理攻撃力 {final.atk:,.0f} / 最大HP {final.hp:,.0f}"
        f" / 物理増強 {final.physical_amp * 100:.2f}% / 汎用ダメージ {final.dmg_bonus * 100:.2f}%"
    )
    lines.append("  " + " / ".join(f"{label} {value * 100:.2f}%" for label, value in rows))
    return lines


def _entry_line(label, entry):
    if entry.gain != entry.gain:        # NaN（取れない）
        value = "     —      "
    else:
        value = f"{entry.gain * 100:+6.2f}% ±{entry.se * 100:.2f}%"
    mark = {"装備中": "●", "系統": "◎"}.get(entry.status, "  ")
    note = f"  （{entry.note}）" if entry.note else ""
    return f"  {mark} {value}  {label}{note}"


def skill_display_name(spec):
    """スキルの表示名（イマジンの `"muku_boss:3"` は「ムークボス（3凸）」）。"""
    name, refine = split_refine(spec)
    label = SKILL_DISPLAY_NAMES.get(name, name)
    return label if refine is None else f"{label}（{refine}凸）"


def _pair_label(names, table):
    return " + ".join(table(n) for n in names.split("+"))


def format_rankings(result, spec):
    """`ranking.rankings` の結果を行の列にする。"""
    tpl = template(spec.template)
    tree = AbilityTree(tpl.ability_pattern)
    lines = [
        f"■ ランキング（最適解から1つだけ変えたときの差。各{result['runs']}本。"
        "●◎＝最適解で選んでいるもの）",
        "  ●の差は「外して次点に替えたときの損」、◎は他のアビリティへの通り道で"
        "「その系統ごと外したときの損」、印なしは「入れたときの差」。",
        "  ±の範囲に収まる差は同じくらいと読む",
        "",
        "  ［イマジン］",
    ]
    for entry in result["imagines"]:
        lines.append(_entry_line(
            _pair_label(entry.name, skill_display_name), entry,
        ))
    lines += ["", "  ［料理・薬］"]
    for entry in result["consumables"]:
        lines.append(_entry_line(
            _pair_label(entry.name, lambda n: _CONSUMABLES[n].display_name), entry,
        ))
    for factor_type, entries in result["factors"].items():
        if not entries:       # 候補が全部装備済み（恒常性）
            continue
        lines += ["", f"  ［因子: {factor_type.name}］"]
        for entry in entries:
            lines.append(_entry_line(_factor_line(entry.name, tpl.job.season), entry))
    lines += ["", "  ［アビリティ（名前付き）］"]
    for entry in result["abilities"]:
        node = tree.nodes[entry.name]
        half = "後" if node.section == "second" else "前"
        lines.append(_entry_line(f"[{half}] {node.display_name}", entry))
    return lines
