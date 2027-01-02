"""GUI の処理（HTTP にも画面にも依存しない）。

- `options()` … 画面の選択肢（プリセット・手法・目的・ブロック・イマジン・心相投影・味方のバフ）
- `optimize_argv(request, start_file)` … 画面の指定を `optimize.py` の引数に直す。誤りは `ValueError`（メッセージは画面に出す）。
  最適化の条件はプリセットに頼らず、`scope`（ジョブ・シーズン）とすべての値を書いた形で渡す（`preset_condition`）

最適化そのものは `optimize.main` をそのまま別プロセスで呼ぶ（`webapp/jobs.py`）ので、ここでは
引数を作って確かめるだけにする。CLI と GUI で結果がずれないように、最適化の手順は持たない。
"""

BLOCK_LABELS = {
    "consumables": "料理・薬",
    "equipment": "装備",
    "imagines": "イマジン",
    "branches": "心相儀の分岐",
    "skills": "マスタリースキル",
    "factors": "因子",
    "imprints": "映痕",
    "abilities": "アビリティ",
    "rotation": "ローテーション",
}

GEM_GRADE_LABELS = {"normal": "通常", "sei": "精", "kiwami": "極"}
GEM_RARITY_LABELS = {"red": "赤", "gold": "金", "purple": "紫", "blue": "青"}
EQUIPMENT_KIND_LABELS = {"kyoku": "極", "takumi": "匠", "kyomou": "レイド装備", "raid": "レイド武器", "soukai": "蒼海", "eien": "暁光"}

OBJECTIVE_CHOICES = (
    ("mean", "平均を最大化（既定）"),
    ("tail", "平均を下げずに下位10%の平均を上げる"),
)


def scope_of(template_name):
    """テンプレートの名前 → 最適化の条件の範囲（`<シーズン>:<ジョブの id>`。例 `s4:twin_striker_crimson`）。

    保存する最適化の条件はプリセットではなくこの範囲に付く（同じジョブ・シーズンのビルドならどれにも使える）。
    """
    from optimizer.spec import template

    job = template(template_name).job
    return f"{job.season.id}:{job.id}"


def _scope_templates():
    """範囲 → その範囲の代表のテンプレート（`BASE_TEMPLATES` で最初のもの）。"""
    from optimizer.presets import BASE_TEMPLATES

    found = {}
    for tpl in BASE_TEMPLATES:
        found.setdefault(scope_of(tpl.name), tpl)
    return found


def _template_info(tpl):
    """テンプレートから決まる画面の情報（ジョブ・シーズン・イマジンの候補・心相投影・戦闘の既定）。"""
    from optimizer.battle import template_target_label
    from game_data.imagines.registry import find_imagine, imagine_name
    from optimizer.report import SKILL_DISPLAY_NAMES
    from webapp.imagine_order import in_kana_order

    season = tpl.job.season
    names = list(dict.fromkeys(imagine_name(n) for n in tpl.imagines))

    def rarity(name):
        try:
            return find_imagine(name, season.imagines).rarity
        except (ValueError, KeyError):
            return None

    return {
        "scope": scope_of(tpl.name),
        "season": season.id,
        "season_label": season.id.upper(),
        "job": tpl.job.name,
        "job_id": tpl.job.id,
        "template": tpl.name,
        "duration": tpl.duration,
        "has_template_target": tpl.target is not None,
        "template_target_label": template_target_label(tpl),
        "start_label": tpl.start_label,
        "uses_season_strength": bool(getattr(season, "uses_season_strength", False)),
        "reach_skills": battle_options(tpl.job)["reach_skills"],
        "start_resources": battle_options(tpl.job)["start_resources"],
        "imagines": in_kana_order(
            {"name": n, "display_name": SKILL_DISPLAY_NAMES.get(n, n), "rarity": rarity(n)} for n in names
        ),
        "patterns": [
            {"id": p.id, "display_name": p.display_name, "current": p is tpl.factor_pattern}
            for p in season.factor_patterns
        ],
    }


def scope_info(scope):
    from optimizer.battle import template_target_label

    templates = _scope_templates()
    if scope not in templates:
        raise ValueError(f"最適化の条件のジョブ・シーズンが不明です: {scope}")
    info = _template_info(templates[scope])
    info["label"] = f"{info['job']}・{info['season_label']}"
    # 条件は出発点を選ばないので、既定の対象はその範囲のテンプレートで揃っているときだけ中身を出す
    from optimizer.presets import BASE_TEMPLATES
    labels = {template_target_label(t) for t in BASE_TEMPLATES if scope_of(t.name) == scope}
    info["template_target_label"] = labels.pop() if len(labels) == 1 else "出発点のビルドのテンプレートの既定"
    return info


def _preset_info(preset):
    from game_data.imagines.registry import imagine_name
    from optimizer.battle import describe
    from optimizer.spec import template

    tpl = template(preset.start.template)
    info = _template_info(tpl)
    names = {i["name"] for i in info["imagines"]}
    info.update({
        "name": preset.name,
        "description": preset.description,
        "template": preset.start.template,
        "battle": describe(preset.start, tpl),
        "levels": dict(preset.levels),
        "gem_grade": preset.gem_grade,
        "gem_rarities": None if preset.gem_rarities is None else list(preset.gem_rarities),
        "imagine_rarities": None if preset.imagine_rarities is None else list(preset.imagine_rarities),
        "imagine_slots": None if preset.imagine_slots is None else list(preset.imagine_slots),
        "imagine_refines": dict(preset.imagine_refines),
        "imagine_excluded": list(preset.imagine_excluded),
        "keep_gear": preset.keep_gear,
        "no_auto_assist": preset.no_auto_assist,
        "start_imagines": [imagine_name(n) for n in preset.start.skills if imagine_name(n) in names],
    })
    return info


def preset_condition(name):
    """プリセットの条件を、保存する最適化の条件と同じ形で（すべての値を書く。プリセットを写すだけ）。"""
    from game_data.equipment.gem import RARITIES as GEM_RARITIES
    from optimizer.presets import PRESETS

    if name not in PRESETS:
        raise ValueError(f"プリセットが不明です: {name}")
    info = _preset_info(PRESETS[name])
    condition = {
        "scope": info["scope"],
        "levels": dict(info["levels"]),
        "gem_grade": info["gem_grade"],
        "gem_rarities": info["gem_rarities"] or list(GEM_RARITIES),
        "imagine_refines": dict(info["imagine_refines"]),
    }
    if info["keep_gear"]:
        condition["keep_gear"] = True
    if info["no_auto_assist"]:
        condition["no_auto_assist"] = True
    if info["imagine_slots"]:
        condition["imagine_slots"] = info["imagine_slots"]
    else:
        condition["imagine_rarities"] = info["imagine_rarities"] or _used_rarities(info["imagines"])
    if info["imagine_excluded"]:
        condition["imagine_excluded"] = info["imagine_excluded"]
    return condition


def _used_rarities(imagines):
    from game_data.imagines.imagine import RARITIES

    used = {i["rarity"] for i in imagines}
    return [r for r in RARITIES if r in used]


def battle_argument(battle):
    """戦闘の条件（dict）を `optimize.py --battle` の文字列にする（誤りは ValueError）。"""
    from optimizer.battle import normalize

    return ",".join(
        f"{k}={v:.10g}" if isinstance(v, float) else f"{k}={v}" for k, v in normalize(battle)
    )


def battle_options(job=None):
    """戦闘の条件の選択肢。`job` を渡すと開始状態はそのジョブのものだけ（炎舞ゲージは炎舞・双炎ランクは双炎型）。"""
    from optimizer.battle import (
        DEFAULT_ENEMY_HP_WAVE, DEFAULT_RANK, DEFAULT_VOW_LEVEL, DUMMY_DEFAULTS, ENEMY_DEFAULTS, MAX_DURATION,
        RANK_LABELS, RANKS, START_COUNTS, START_RESOURCES, TARGET_KINDS,
        reach_skills, start_resources,
    )

    from game_data.allies import UnityPower, VowRite

    names = list(START_RESOURCES) if job is None else start_resources(job)

    return {
        "targets": [{"name": n, "label": label} for n, label in TARGET_KINDS.items()],
        "reach_skills": [] if job is None else reach_skills(job),
        "ranks": [{"name": n, "label": RANK_LABELS[n]} for n in RANKS], "default_rank": DEFAULT_RANK,
        "enemy_defaults": ENEMY_DEFAULTS, "max_duration": MAX_DURATION,
        "uptime_defaults": {
            "hp_wave": DEFAULT_ENEMY_HP_WAVE, "adaptability": ENEMY_DEFAULTS["adaptability"], **DUMMY_DEFAULTS,
        },
        "unity_up": UnityPower.DAMAGE_UP,
        "vow": {
            "stats": [{"name": n, "label": label} for n, label in VowRite.STATS.items()],
            "per_level": VowRite.PER_LEVEL, "max_level": VowRite.MAX_LEVEL, "default_level": DEFAULT_VOW_LEVEL,
        },
        "start_resources": [
            {"name": n, "label": START_RESOURCES[n], "count": START_COUNTS.get(n)} for n in names
        ],
    }


def season_of_preset(preset):
    from optimizer.spec import template

    return template(preset.start.template).job.season.id


def options():
    from game_data.allies import PARTY_ALLIES
    from game_data.imagines.imagine import RARITIES, RARITY_DISPLAY_NAMES
    from optimizer.optimizer import BLOCKS
    from optimizer.presets import PRESETS
    from game_data.equipment.gem import RARITIES as GEM_RARITIES
    from optimizer.presets import GEM_GRADES
    from optimizer.rotation_methods import DEFAULT_METHOD, METHODS

    presets = [_preset_info(p) for p in PRESETS.values()]
    # 実装しているイマジンが1体もないレア度（イベント）は条件に出さない
    used = {i["rarity"] for p in presets for i in p["imagines"]}
    from optimizer.presets import BASE_TEMPLATES
    used |= {r["rarity"] for t in BASE_TEMPLATES for r in _template_info(t)["imagines"]}
    scopes = [scope_info(scope) for scope in _scope_templates()]
    for preset in presets:
        preset["condition"] = preset_condition(preset["name"])
    from game_data.seasons.s4 import SEASON_4
    from version import VERSION
    from native_sim import runner
    runner.library()
    return {
        "version": VERSION,
        "season": SEASON_4.name,   # 対応しているシーズン（ヘッダーに出す）
        "native_warning": runner.stale_reason,
        "presets": presets,
        "scopes": scopes,
        "blocks": [{"name": b, "label": BLOCK_LABELS.get(b, b)} for b in BLOCKS],
        "methods": [
            {"name": m.name, "description": m.description, "default": m.name == DEFAULT_METHOD}
            for m in METHODS.values()
        ],
        "objectives": [{"name": n, "label": label} for n, label in OBJECTIVE_CHOICES],
        "rarities": [{"name": r, "label": RARITY_DISPLAY_NAMES[r]} for r in RARITIES if r in used],
        "gem_grades": [{"name": g, "label": GEM_GRADE_LABELS[g]} for g in GEM_GRADES],
        "gem_rarities": [{"name": r, "label": GEM_RARITY_LABELS[r]} for r in GEM_RARITIES],
        "equipment_kinds": EQUIPMENT_KIND_LABELS,
        "equipment_levels": equipment_level_choices(),
        "battle": battle_options(),
        "allies": [
            {
                "name": cls.name,
                "display_name": cls.display_name,
                "params": {k: d for k, (d, _) in cls.PARAMS.items()},
            }
            for cls in PARTY_ALLIES
        ],
    }


SEASON_ORDER = ("s2", "s3", "s4")   # s2 は蒼海の武器 100〜180 だけ


def equipment_level_choices():
    """シーズン → 装備の種別 → 上限に選べるレベル（そのシーズンまでのもの）。

    蒼海・暁光の武器は、武器改造の4枠も最適化の候補になる（`equipment_search.piece_options`）。
    """
    from game_data.equipment import tables
    from game_data.equipment.equipment_kind import EQUIPMENT_KINDS

    result = {}
    for index, season in enumerate(SEASON_ORDER):
        allowed = SEASON_ORDER[:index + 1]
        kinds = {}
        for kind in EQUIPMENT_KINDS:
            if kind.name not in EQUIPMENT_KIND_LABELS:
                continue
            values = tables.LEVEL_VALUES.get(kind.name, {})
            levels = [
                {"level": lv, "season": values[lv].season}
                for lv in sorted(values) if lv in kind.allowed_levels and values[lv].season in allowed
            ]
            if levels:
                kinds[kind.name] = levels
        result[season] = kinds
    return result


def levels_argument(levels, info):
    """装備レベルの上限（{種別: レベル}。None・空の種別は候補にしない）の `--levels`。"""
    choices = equipment_level_choices().get(info["season"], {})
    cleaned = {}
    for kind, level in (levels or {}).items():
        if level in (None, ""):
            continue
        if kind not in choices:
            raise ValueError(f"このシーズンで上限を決められる装備の種別ではありません: {kind}")
        level = int(level)
        if level not in {c["level"] for c in choices[kind]}:
            raise ValueError(f"{EQUIPMENT_KIND_LABELS.get(kind, kind)} のレベルが正しくありません: {level}")
        cleaned[kind] = level
    if not cleaned:
        raise ValueError("装備レベルの上限を1つ以上の種別で選んでください")
    return ",".join(f"{k}={v}" for k, v in cleaned.items())


CONDITION_REQUIRED = ("levels", "gem_grade", "gem_rarities")


def optimize_argv(request, start_file=None, start_template=None):
    """画面の指定（dict）を `optimize.main` の引数にする。

    最適化の条件はプリセットに頼らない: `scope`（ジョブ・シーズン）と、装備レベルの上限・刻印・
    イマジンの条件をすべて書いた指定から、`optimize.py --start <出発点> --levels ... --gem-grade ...` の
    形（プリセットの名前を渡さない形）を作る。`start_file` は出発点のビルドの保存ファイル（必須。
    プリセットの出発点から始めるときも、その出発点を保存したもの）、`start_template` はそのテンプレートで、
    渡せば条件のジョブ・シーズンと合うかを確かめる。`report`/`save` の出力先はジョブの側が足す。
    """
    from game_data.allies import make_ally
    from optimizer.objective import objective as resolve_objective
    from optimizer.optimizer import BLOCKS
    from optimizer.rotation_methods import METHODS

    info = scope_info(request.get("scope"))
    for key in CONDITION_REQUIRED:
        if request.get(key) is None:
            raise ValueError(f"最適化の条件に {key} がありません")
    if start_template is not None and scope_of(start_template) != info["scope"]:
        start = scope_info(scope_of(start_template))
        raise ValueError(f"出発点のビルド（{start['label']}）と最適化の条件（{info['label']}）のジョブ・シーズンが違います")
    argv = []

    blocks = request.get("blocks")
    if blocks is not None:
        blocks = [b for b in BLOCKS if b in blocks]
        unknown = set(request["blocks"]) - set(BLOCKS)
        if unknown or not blocks:
            raise ValueError(f"最適化するブロックを1つ以上選んでください（不明: {sorted(unknown)}）")
        if tuple(blocks) != BLOCKS:
            argv += ["--only", ",".join(blocks)]

    method = request.get("method")
    if method:
        if method not in METHODS:
            raise ValueError(f"ローテーションの手法が不明です: {method}")
        argv += ["--rotation-method", method]

    goal = request.get("objective")
    if goal:
        resolve_objective(goal)
        argv += ["--objective", goal]

    pool = (request.get("rotation_pool") or "").strip()
    if pool:
        # 画面からは置き場（results/rotation_pool）の名前だけ（パスは受け付けない）
        import re
        from optimizer.rotation_pool import POOL_NAME
        if not re.fullmatch(POOL_NAME, pool) or pool.endswith(".json"):
            raise ValueError(f"ローテーションのプールの名前が正しくありません（英数字と _ @ . - だけ）: {pool}")
        argv += ["--rotation-pool", pool]

    if request.get("quick"):
        argv.append("--quick")
    if request.get("ranking") is False:
        argv.append("--no-ranking")

    imagines = request.get("imagines")
    if imagines:
        valid = {i["name"] for i in info["imagines"]}
        if len(imagines) != 2 or len(set(imagines)) != 2 or not set(imagines) <= valid:
            raise ValueError("固定するイマジンは、このジョブ・シーズンの候補から違う2体を選んでください")
        argv += ["--imagines", ",".join(imagines)]
    else:
        argv += _imagine_condition_argv(request, info)

    argv += _gem_condition_argv(request)
    argv += ["--levels", levels_argument(request["levels"], info)]
    if request.get("keep_gear"):
        argv.append("--keep-gear")
    if request.get("no_auto_assist"):
        argv.append("--no-auto-assist")

    battle = request.get("battle")
    if battle is not None:
        # 指定したら出発点の条件を置き換える（空ならテンプレートの既定に戻す）
        argv += ["--battle", battle_argument(battle)]

    pattern = request.get("pattern")
    if pattern:
        if pattern not in {p["id"] for p in info["patterns"]}:
            raise ValueError(f"このシーズンの心相投影ではありません: {pattern}")
        argv += ["--pattern", pattern]

    allies = [a.strip() for a in request.get("allies") or [] if a.strip()]
    if allies:
        for ally in allies:
            try:
                make_ally(ally)
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError(f"味方のバフの指定が正しくありません: {ally}（{error}）") from None
        argv += ["--allies", ",".join(allies)]

    workers = request.get("workers")
    if workers is not None and workers != "":
        workers = int(workers)
        if workers < 1:
            raise ValueError("並列数は1以上にしてください")
        argv += ["--workers", str(workers)]

    if start_file is None:
        raise ValueError("出発点のビルドを選んでください")
    argv += ["--start", str(start_file)]
    return argv


def _gem_condition_argv(request):
    """刻印（ジェム）の条件（等級・レア度）の引数。"""
    from game_data.equipment.gem import RARITIES as GEM_RARITIES
    from optimizer.presets import GEM_GRADES

    grade = request.get("gem_grade")
    if grade not in GEM_GRADES:
        raise ValueError(f"刻印の等級が不明です: {grade}")
    rarities = request.get("gem_rarities")
    unknown = set(rarities) - set(GEM_RARITIES)
    rarities = [r for r in GEM_RARITIES if r in rarities]
    if unknown or not rarities:
        raise ValueError("刻印のレア度を1つ以上選んでください")
    return ["--gem-grade", grade, "--gem-rarity", ",".join(rarities)]


def _imagine_condition_argv(request, info):
    """最適化のイマジンの条件（レア度・2枠のレア度の組・候補に含めないもの・凸）の引数。レア度も組も無ければ全部のレア度。"""
    from game_data.imagines.imagine import RARITIES

    argv = []
    slots = request.get("imagine_slots")
    if slots:
        if len(slots) != 2 or not set(slots) <= set(RARITIES):
            raise ValueError("イマジン2枠のレア度は2つ選んでください")
        argv += ["--imagine-slots", ",".join(slots)]
    else:
        rarities = request.get("imagine_rarities")
        if rarities is None:
            rarities = _used_rarities(info["imagines"])
        rarities = [r for r in RARITIES if r in rarities]
        if not rarities:
            raise ValueError("イマジンのレア度を1つ以上選んでください")
        argv += ["--imagine-rarity", ",".join(rarities)]
    excluded = request.get("imagine_excluded") or []
    if excluded:
        valid = {i["name"] for i in info["imagines"]}
        unknown = [n for n in excluded if n not in valid]
        if unknown:
            raise ValueError(f"このジョブ・シーズンのイマジンではありません: {', '.join(unknown)}")
        if len(valid - set(excluded)) < 2:
            raise ValueError("候補に含めないイマジンが多すぎます（2体以上は残してください）")
        argv += ["--imagine-exclude", ",".join(dict.fromkeys(excluded))]
    refines = {}
    refine_all = request.get("imagine_refine_all")
    if refine_all not in (None, ""):
        refine_all = int(refine_all)
        if not 0 <= refine_all <= 5:
            raise ValueError("イマジンの凸は 0〜5 にしてください")
        if refine_all != 5:
            refines = {i["name"]: refine_all for i in info["imagines"]}
    valid = {i["name"] for i in info["imagines"]}
    for name, value in (request.get("imagine_refines") or {}).items():
        if name not in valid:
            raise ValueError(f"このジョブ・シーズンのイマジンではありません: {name}")
        value = int(value)
        if not 0 <= value <= 5:
            raise ValueError("イマジンの凸は 0〜5 にしてください")
        refines[name] = value
    if refines:
        argv += ["--imagine-refine", ",".join(f"{n}:{v}" for n, v in refines.items())]
    return argv


MODULE_RUN_CHOICES = (16, 32, 64, 128)


def preset_for_template(template_name):
    """そのテンプレート（パターン違いは元のテンプレート）を使うプリセットの名前（無ければ None）。"""
    from optimizer.presets import PRESETS, base_template_name

    base = base_template_name(template_name)
    for preset in PRESETS.values():
        if preset.start.template == template_name:
            return preset.name
    for preset in PRESETS.values():
        if base_template_name(preset.start.template) == base:
            return preset.name
    return None


def module_values_argv(request, start_file, allies=(), inventory_file=None):
    """モジュールの価値表のジョブ（`module_values.main`）の引数。今の一式は `@JOB/current.json`。"""
    from optimizer.module_values import CONDITIONS
    from optimizer.presets import PRESETS

    name = request.get("preset")
    if name not in PRESETS:
        raise ValueError(f"プリセットが不明です: {name}")
    argv = [name, "--start", str(start_file), "--current", "@JOB/current.json"]
    runs = int(request.get("runs") or 64)
    if runs not in MODULE_RUN_CHOICES:
        raise ValueError(f"本数は {MODULE_RUN_CHOICES} のどれかにしてください")
    argv += ["--runs", str(runs)]
    conditions = request.get("conditions") or list(CONDITIONS)
    unknown = [c for c in conditions if c not in CONDITIONS]
    if unknown:
        raise ValueError(f"不明な状況です: {unknown}")
    argv += ["--conditions", ",".join(conditions)]
    for key, flag, label in (
        ("dummy_hp_wave", "--dummy-hp-wave", "極・HP変動を補う割合"),
        ("dummy_adaptability", "--dummy-adaptability", "極・適応力の稼働率"),
        ("adaptability", "--adaptability", "極・適応力の稼働率"),
    ):
        uptime = request.get(key)
        if uptime not in (None, ""):
            value = float(uptime)
            if not 0 <= value <= 1:
                raise ValueError(f"{label}は 0〜1 にしてください")
            argv += [flag, f"{value:g}"]
    if allies:
        argv += ["--allies", ",".join(allies)]
    if inventory_file is not None:
        top = int(request.get("top") or 10)
        argv += ["--inventory", str(inventory_file), "--top", str(max(1, min(top, 30)))]
    return argv


def module_conditions():
    from optimizer.module_values import CONDITIONS

    return [{"name": name, "label": label} for name, (label, _) in CONDITIONS.items()]


IMPRINT_RUN_CHOICES = (16, 32, 64, 128)


def imprint_values_argv(request, start_file):
    """映痕の価値表のジョブ（`imprint_values.main`）の引数。味方のバフは出発点のビルドに入っている。"""
    from optimizer.presets import PRESETS

    name = request.get("preset")
    if name not in PRESETS:
        raise ValueError(f"プリセットが不明です: {name}")
    runs = int(request.get("runs") or 64)
    if runs not in IMPRINT_RUN_CHOICES:
        raise ValueError(f"本数は {IMPRINT_RUN_CHOICES} のどれかにしてください")
    return [name, "--start", str(start_file), "--runs", str(runs)]
