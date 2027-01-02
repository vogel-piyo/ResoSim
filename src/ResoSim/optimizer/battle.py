"""戦闘の条件（`BuildSpec.battle`）: 戦闘時間と、攻撃する対象。

テンプレートは戦闘時間（`Template.duration`）と対象（`Template.target`）を持つが、GUI と `optimize.py --battle`
ではビルドごとに上書きできる。`BuildSpec.battle` は `((キー, 値), ...)` で、**空ならテンプレートのまま**
（従来とビット単位で同じ）。味方のバフと同じく最適化の条件で、最適化はこれを動かさない。

| キー | 意味 |
|---|---|
| `duration` | 戦闘時間（秒）。最初のヒットから数える（`Template.clock_from_first_hit`） |
| `target` | 対象の種類（`TARGET_KINDS`）。`template` ならテンプレートの対象 |
| `rank` | 敵（`enemy`）の種別（`RANKS`: `normal` ノーマル・`elite` 精鋭・`boss` ボス）。精鋭打撃・焚攻・料理の「精鋭以上へ」は精鋭とボスに、装備の「対ボスダメージ」はボスにだけ乗る。以前の `elite`（1/0）も受け付け、1 はボス・0 はノーマルに読む（1 は種別を持つ前と同じ結果になる） |
| `season_strength` | 敵の祈り強度（S4。0 なら補正なし） |
| `past_season` | 過去のシーズンの敵（与ダメージ+100%。1/0） |
| `max_hp` | 敵の最大HP（敵1体あたり） |
| `count` | 敵の数（1〜20） |
| `mortal` | 敵が撃破されるか（1/0。既定0で、0は書かないのと同じ）。1 ならHPが0になった敵には以後当たらず、撃破時の効果（霊火刈奪など）が働く。全滅した後は戦闘時間の終わりまでダメージが入らない |
| `decline` | 敵のHPを時間で減らすか（1/0。既定0で、0は書かないのと同じ）。1 なら、最初のヒットから戦闘時間の終わりまでに全員のHPが100%から0%へ直線で減り、与えたダメージでは減らない（`max_hp` は結果に影響しない）。どのビルドも同じ減り方で比べるためのもの。`mortal` とは一緒に使えない |
| `axe_targets`・`swing_targets`・`twin_rush_targets`・`wrath_axe_targets` | ブレイズアクス・ブレイズスイング・ツインラッシュ・ラースアクス（1・3段目。2・4段目は全員に当たる）の当たる敵の数の上限（`REACH_SKILLS`。敵は 1〜20、かかし5体は 1〜5（ブレイズアクスは 1〜4）。既定は3で、3は書かないのと同じ）。敵の密集のしかたで変わるため |
| `hp_wave` | 敵（`enemy`）での、極・HP変動を被弾・味方の回復で補う割合（0〜1。既定1で、1は書かないのと同じ）。自分のHPの払い・回復で付いている間はこの値に関係なく付き、付いていない間にこの割合を掛けた量が乗る。1 なら常時発動 |
| `adaptability` | 敵での極・適応力の稼働率（0〜1。既定0.5） |
| `dummy_hp_wave` / `dummy_adaptability` | 敵以外（テンプレートの既定・かかし）での同じ2つ（既定は 0 と 1 で、既定の値は書かないのと同じ） |
| `unity` | 団結の力（与ダメージ×1.25。1/0。`allies.UnityPower`） |
| `vow` / `vow_level` | 誓約の儀: 選んだステータス（`crit`/`fast`/`luck`/`mastery`/`versatility`）の率+0.5%×レベル（1〜6。既定6。`allies.VowRite`） |
| `start_<リソース>` | 開始状態: そのリソースの上限に対する割合（0〜1。`START_RESOURCES`）。書いたものだけ、テンプレートの開始状態（`Template.setup`）の後に上書きする。`start_formless_rank` は双炎ランク（0〜1 × 6。リソースではなくバフ。`set_start_rank`） |

かかし（`dummy`/`dummies5`）は測定用の対象をそのまま使う。祈り強度の補正は掛からず
（`Target.season_strength` が None）、かかし1体は精鋭・かかし5体はノーマル（どちらもボスではない。ゲーム内で確認）。
かかしとテンプレートの既定は、2つの割合を既定から変えたときだけ戦闘の状況 `dummy_attacking`（`allies.DummyCondition`）を、
敵は `real_combat`（`allies.RealCombat`）を載せる。味方のバフの欄に状況を自分で
書いてあればそちらを優先する（画面の欄には無く、`--allies` でだけ書ける。以前の保存にあるものは `move_conditions` が
この設定へ移す）。以前の対象 `dummy_attacking`（攻撃してくるかかし1体）は、`dummy` に
`dummy_hp_wave=1`・`dummy_adaptability=0` を付けたものとして読む（結果は同じ）。敵は `mortal=1` でなければ撃破されず（HPは0で止まる）、無敵のラインも無い。
"""

import math
from dataclasses import replace

from engine.battle.target import MAX_TARGETS, RANK_LABELS, RANKS

TARGET_KINDS = {
    "template": "テンプレートの既定",
    "dummy": "かかし1体",
    "dummies5": "かかし5体",
    "enemy": "敵（かかし以外）",
}

# 敵の既定値（GUI の初期値）
ENEMY_DEFAULTS = {
    "season_strength": 0.0, "past_season": 0.0, "max_hp": 100_000_000.0,
    "count": 1.0, "adaptability": 0.5,
}
# 敵での極・HP変動を補う割合の既定値（既定の値は書かない）
DEFAULT_ENEMY_HP_WAVE = 1.0
# 敵以外での割合の既定値（既定の値は書かないのと同じ）。敵の `hp_wave`・`adaptability` と別の名前なのは、既定が違い、対象を敵から
# かかしに替えたビルドに残っている敵の値を読まないため
DUMMY_DEFAULTS = {"dummy_hp_wave": 0.0, "dummy_adaptability": 1.0}
UPTIME_LABELS = {"hp_wave": "極・HP変動を補う割合", "adaptability": "極・適応力の稼働率"}
# 以前の対象「攻撃してくるかかし1体」
LEGACY_ATTACKING_DUMMY = "dummy_attacking"
# 開始状態に指定できるリソース（名前 → 表示名）。ジョブに無いリソースは何もしない。
# 双炎ランク（formless_rank）はリソースではなくバフ（`FormlessRankBuff`）で、割合×6 の段で始める
START_RESOURCES = {
    "hp": "HP", "frame_energy": "霊火", "frame_soul": "炎魂", "crimson_gauge": "炎舞ゲージ",
    "formless_rank": "双炎ランク", "stamina": "スタミナ",
}
# 型に固有の開始状態（名前 → その型のジョブの id）。双炎型も炎舞ゲージのリソースを持つが、何にも使わない
START_JOB_ONLY = {"crimson_gauge": "twin_striker_crimson", "formless_rank": "twin_striker_formless"}
# 個数で書く開始状態（名前 → 上限。画面とレポートは個数で出す）
START_COUNTS = {"frame_soul": 5, "formless_rank": 6}
# 届く範囲が狭く、当たる敵の数が配置で変わるスキル（→ `Target.skill_reach`）:
# キー → (表示名, スキル名の並び（最初が装備するもの）, かかし5体で選べる最大)。
# かかし5体のブレイズアクスは、並び方から最大4体
REACH_SKILLS = {
    "axe_targets": ("ブレイズアクス", ("blaze_axe",), 4),
    "swing_targets": ("ブレイズスイング", ("blazing_swing",), 5),
    "twin_rush_targets": ("ツインラッシュ", ("twin_rush",), 5),
    "wrath_axe_targets": ("ラースアクス", ("wrath_axe", "wrath_axe_3"), 5),
}
DEFAULT_REACH = 3
START_KEYS = tuple(f"start_{name}" for name in START_RESOURCES)
# 敵の種別（`Target.rank`）。既定はボス
DEFAULT_RANK = "boss"
DEFAULT_VOW_LEVEL = 6
KEYS = ("duration", "target", "rank", *ENEMY_DEFAULTS, "hp_wave", *DUMMY_DEFAULTS, "mortal", "decline", *REACH_SKILLS, "unity", "vow", "vow_level", *START_KEYS)
MAX_DURATION = 600


def _uptime(items, key, default):
    """割合 0〜1 の項目（空なら既定値）。"""
    value = items.get(key)
    value = default if value in (None, "") else float(value)
    if not 0 <= value <= 1:
        raise ValueError(f"{UPTIME_LABELS[key.removeprefix('dummy_')]}は 0〜1 にしてください")
    return value


def move_conditions(allies, battle):
    """味方のバフの並びにある戦闘の状況（`allies.BattleCondition`）を戦闘の条件へ移した `(allies, battle)`。

    以前は画面の味方のバフの欄に状況（実戦・かかし）があり、戦闘の条件より優先された。`battle` は `normalize` した形。
    """
    from game_data.allies import BattleCondition, make_ally

    conditions = [a for a in map(make_ally, allies) if isinstance(a, BattleCondition)]
    if not conditions:
        return tuple(allies), battle
    prefix = "" if dict(battle).get("target") == "enemy" else "dummy_"
    wave = max(c.hp_wave_uptime for c in conditions)
    uptime = math.prod(c.adaptability_uptime for c in conditions)
    names = {c.name for c in conditions}
    return (
        tuple(a for a in allies if a.split(":")[0] not in names),
        normalize({**dict(battle), f"{prefix}hp_wave": wave, f"{prefix}adaptability": uptime}),
    )


def normalize(battle):
    """`{キー: 値}` か `((キー, 値), ...)` を確かめて、並べた `((キー, 値), ...)` にする（誤りは ValueError）。

    使わないキー（かかしの敵の設定など）は落とす。数値は float、`target`・`rank` は文字列。
    以前の `elite`（1/0）は `rank`（ボス／ノーマル）に、対象 `dummy_attacking` はかかし1体の割合の設定に直す。
    """
    items = dict(battle or ())
    legacy = items.pop("elite", None)
    if legacy not in (None, "") and items.get("rank") in (None, ""):
        items["rank"] = "boss" if float(legacy) else "normal"
    if items.get("target") == LEGACY_ATTACKING_DUMMY:
        items.update(target="dummy", dummy_hp_wave=1, dummy_adaptability=0.0)
    unknown = set(items) - set(KEYS)
    if unknown:
        raise ValueError(f"戦闘の条件に不明な項目があります: {sorted(unknown)}（使えるもの: {KEYS}）")
    result = {}
    duration = items.get("duration")
    if duration not in (None, ""):
        duration = float(duration)
        if not 1 <= duration <= MAX_DURATION:
            raise ValueError(f"戦闘時間は 1〜{MAX_DURATION} 秒にしてください")
        result["duration"] = duration
    kind = items.get("target") or "template"
    if kind not in TARGET_KINDS:
        raise ValueError(f"対象の種類が不明です: {kind}（{sorted(TARGET_KINDS)}）")
    if kind != "template":
        result["target"] = kind
    if kind == "enemy":
        rank = items.get("rank") or DEFAULT_RANK
        if rank not in RANKS:
            raise ValueError(f"敵の種別が不明です: {rank}（{RANKS}）")
        result["rank"] = rank
        for key, default in ENEMY_DEFAULTS.items():
            value = items.get(key)
            result[key] = default if value in (None, "") else float(value)
        if result["max_hp"] <= 0:
            raise ValueError("敵の最大HPは正の値にしてください")
        if result["count"] not in range(1, MAX_TARGETS + 1):
            raise ValueError(f"敵の数は 1〜{MAX_TARGETS} にしてください")
        if result["season_strength"] < 0:
            raise ValueError("敵の祈り強度は 0 以上にしてください")
        _uptime(result, "adaptability", None)
        wave = _uptime(items, "hp_wave", DEFAULT_ENEMY_HP_WAVE)
        if wave != DEFAULT_ENEMY_HP_WAVE:
            result["hp_wave"] = wave
        if float(items.get("mortal") or 0):
            result["mortal"] = 1
        if float(items.get("decline") or 0):
            if "mortal" in result:
                raise ValueError("「HPが時間で減る」（decline）と「撃破される」（mortal）は一緒に選べません")
            result["decline"] = 1
    if kind != "enemy":
        for key, default in DUMMY_DEFAULTS.items():
            value = _uptime(items, key, default)
            if value != default:
                result[key] = value
    for key, (label, _, _) in REACH_SKILLS.items():
        reach, limit = items.get(key), reach_limits(key).get(kind)
        if limit is None or reach in (None, ""):
            continue
        reach = float(reach)
        if reach not in range(1, limit + 1):
            raise ValueError(f"{label}の当たる数は 1〜{limit} にしてください（{TARGET_KINDS[kind]}）")
        if reach != DEFAULT_REACH:
            result[key] = reach
    if float(items.get("unity") or 0):
        result["unity"] = 1
    if items.get("vow"):
        from game_data.allies import VowRite
        level = items.get("vow_level")
        vow = VowRite(items["vow"], DEFAULT_VOW_LEVEL if level in (None, "") else float(level))
        result["vow"], result["vow_level"] = vow.stat, vow.level
    for key in START_KEYS:
        value = items.get(key)
        if value in (None, ""):
            continue
        value = float(value)
        if not 0 <= value <= 1:
            raise ValueError(f"開始状態（{START_RESOURCES[key[6:]]}）は上限に対する割合 0〜1 にしてください")
        result[key] = value
    return tuple(sorted(result.items()))


def parse(text):
    """`optimize.py --battle` の `duration=180,target=enemy,rank=elite` を `normalize` した形にする。"""
    items = {}
    for part in (p.strip() for p in text.split(",")):
        if not part:
            continue
        key, sep, value = part.partition("=")
        if not sep:
            raise ValueError(f"戦闘の条件は `キー=値` で書いてください（{part!r}）")
        items[key.strip()] = value.strip()
    return normalize(items)


def duration(spec, tpl):
    """その spec の戦闘時間（秒。None なら打ち切らない）。"""
    return dict(spec.battle).get("duration", tpl.duration)


def target(spec, tpl):
    """その spec の攻撃する対象（`Target`。None なら対象のモデル無し）。"""
    settings = dict(spec.battle)
    kind = settings.get("target")
    if kind is None:
        return tpl.target
    if kind == "dummy":
        from scenarios.targets import MEASURED_TARGET
        return MEASURED_TARGET
    if kind == "dummies5":
        from scenarios.targets import FIVE_DUMMIES
        return replace(FIVE_DUMMIES, skill_reach=_skill_reach(settings))
    from engine.battle.target import Target
    strength = settings["season_strength"]
    seconds = duration(spec, tpl) if settings.get("decline") else None
    if settings.get("decline") and not seconds:
        raise ValueError("敵のHPを時間で減らすには、戦闘時間を決めてください")
    return Target(
        max_hp=settings["max_hp"], count=int(settings["count"]),
        season_strength=strength if strength > 0 else None,
        past_season=bool(settings["past_season"]), rank=settings.get("rank", DEFAULT_RANK),
        mortal=bool(settings.get("mortal")), skill_reach=_skill_reach(settings),
        decline_seconds=seconds,
    )


def reach_limits(key):
    """`REACH_SKILLS` のキーごとの、対象の種類 → 選べる最大の体数（書いていない対象では使わない）。"""
    return {"enemy": MAX_TARGETS, "dummies5": REACH_SKILLS[key][2]}


def _skill_reach(settings):
    return tuple(
        (name, int(settings[key]))
        for key, (_, names, _) in REACH_SKILLS.items() if key in settings
        for name in names
    )


def reach_skills(job):
    """そのジョブで当たる数を選べるスキル（画面の欄。`REACH_SKILLS` の順）。"""
    available = {skill.name for skill in job.available_skills}
    return [
        {"key": key, "label": label, "default": DEFAULT_REACH, "max": reach_limits(key)}
        for key, (label, names, _) in REACH_SKILLS.items() if names[0] in available
    ]


def start_ratios(spec):
    """開始状態で上書きするリソース `{名前: 上限に対する割合}`（書いていなければ空）。"""
    return {key[6:]: value for key, value in spec.battle if key in START_KEYS}


def effective_start_ratios(spec, tpl):
    """実際に当てる開始状態 `{名前: 割合}`: テンプレートの既定（`Template.start_defaults`）に spec の `start_<名前>` を重ねたもの。"""
    ratios = dict(tpl.start_defaults)
    ratios.update(start_ratios(spec))
    return ratios


def start_resources(job):
    """そのジョブの開始状態に出す名前（`START_RESOURCES` の順。画面の選択肢）。"""
    names = {d.name for d in job.resources}
    return [
        name for name in START_RESOURCES
        if START_JOB_ONLY.get(name, job.id) == job.id and (name in names or name in START_JOB_ONLY)
    ]


def setup(spec, tpl):
    """その spec の開始状態を作る関数（`setup(simulator)`。何もしなければ None）。

    テンプレートの開始状態（`Template.setup`）の後に、`start_<リソース>` を書いたリソースだけ上書きする。
    何も書いていなければテンプレートの `setup` そのもの（従来とビット単位で同じ）。
    """
    ratios = effective_start_ratios(spec, tpl)
    if not ratios:
        return tpl.setup

    def apply(simulator):
        if tpl.setup is not None:
            tpl.setup(simulator)
        resources = simulator.state.resources
        for name, ratio in ratios.items():
            if name == "formless_rank":
                _start_rank(simulator, ratio)
                continue
            try:
                resource = resources.get(name)
            except KeyError:
                continue   # そのジョブに無いリソース
            resource.current = resource.maximum * ratio
    return apply


def _start_rank(simulator, ratio):
    from game_data.job_passives.twin_striker_formless import set_start_rank
    set_start_rank(simulator, round(ratio * START_COUNTS["formless_rank"]))


def condition(spec):
    """その対象で載せる戦闘の状況（`allies` の名前。無ければ None）。"""
    settings = dict(spec.battle)
    if settings.get("target") == "enemy":
        wave = settings.get("hp_wave", DEFAULT_ENEMY_HP_WAVE)
        return f"real_combat:hp_wave={wave:g}:adaptability={settings['adaptability']:g}"
    if any(key in settings for key in DUMMY_DEFAULTS):
        wave, uptime = (settings.get(key, default) for key, default in DUMMY_DEFAULTS.items())
        return f"dummy_attacking:hp_wave={wave:g}:adaptability={uptime:g}"
    return None


def party_effects(spec):
    """極限空間の効果（団結の力・誓約の儀）のうち、選んであるものの `Ally` の並び（無ければ空）。"""
    settings = dict(spec.battle)
    effects = []
    if settings.get("unity"):
        from game_data.allies import UnityPower
        effects.append(UnityPower())
    if settings.get("vow"):
        from game_data.allies import VowRite
        effects.append(VowRite(settings["vow"], settings["vow_level"]))
    return effects


NO_TARGET_LABEL = "対象のモデルなし（対象のHPを見る効果は常に最大）"


def template_target_label(tpl):
    """テンプレートの既定の対象の中身（画面の選択肢・レポートに出す）。"""
    from scenarios.targets import MEASURED_TARGET

    target = tpl.target
    if target is None:
        return NO_TARGET_LABEL
    if target == MEASURED_TARGET:
        return TARGET_KINDS["dummy"]
    label = f"かかし{target.count}体" if target.max_hp == MEASURED_TARGET.max_hp else f"対象{target.count}体・HP {target.max_hp:,.0f}"
    notes = []
    if target.initial_ratio < 1:
        notes.append(f"HP{target.initial_ratio * 100:g}%から")
    if target.invulnerable_ratio:
        notes.append(f"{target.invulnerable_ratio * 100:g}%で無敵")
    if target.rank != "boss":
        notes.append(RANK_LABELS[target.rank])
    return label + (f"（{'・'.join(notes)}）" if notes else "")


def describe(spec, tpl):
    """レポート・画面に出す1行の説明。"""
    settings = dict(spec.battle)
    seconds = duration(spec, tpl)
    parts = [f"{seconds:g}秒" if seconds else "時間の打ち切りなし"]
    kind = settings.get("target")
    if kind != "enemy":
        if kind is None:
            parts.append(template_target_label(tpl) if tpl.target is not None else "対象のモデルなし")
        else:
            parts.append(TARGET_KINDS[kind])
        parts.extend(
            f"{UPTIME_LABELS[key.removeprefix('dummy_')]} {settings[key] * 100:g}%" for key in DUMMY_DEFAULTS if key in settings
        )
    else:
        enemy = f"敵{int(settings['count'])}体・HP"
        enemy += "が時間で減る（100%→0%）" if settings.get("decline") else f" {settings['max_hp']:,.0f}"
        enemy += "・" + RANK_LABELS[settings.get("rank", DEFAULT_RANK)]
        if settings["season_strength"] > 0:
            enemy += f"・祈り強度 {settings['season_strength']:g}"
        if settings["past_season"]:
            enemy += "・過去のシーズン"
        if settings.get("mortal"):
            enemy += "・撃破あり"
        if "hp_wave" in settings:
            enemy += f"・{UPTIME_LABELS['hp_wave']} {settings['hp_wave'] * 100:g}%"
        enemy += f"・極・適応力の稼働率 {settings['adaptability'] * 100:g}%"
        parts.append(enemy)
    parts.extend(
        f"{label}は{int(settings[key])}体まで" for key, (label, _, _) in REACH_SKILLS.items() if key in settings
    )
    parts.extend(effect.describe() for effect in party_effects(spec))
    ratios = start_ratios(spec)
    if ratios:
        parts.append("開始: " + "・".join(
            f"{START_RESOURCES[name]}{_start_text(name, ratio)}" for name, ratio in ratios.items()
        ))
    elif tpl.start_label:
        parts.append(f"開始: {tpl.start_label}")
    return "・".join(parts)


def _start_text(name, ratio):
    if name == "formless_rank":
        rank = round(ratio * START_COUNTS[name])
        return "S" if rank == START_COUNTS[name] else f"{rank}"
    if name in START_COUNTS:
        return f"{ratio * START_COUNTS[name]:g}"   # 炎魂は個数（上限5）で書く
    return f"{ratio * 100:g}%"
