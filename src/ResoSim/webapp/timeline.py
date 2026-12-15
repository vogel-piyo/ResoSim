"""1本のシミュレーションの経過（タイムライン）。

`Scenario.mean()` の1本（同じ seed・同じ設定）を、`DebugLog` を軽くした記録係（`TimelineLog`）を
付けて回し、画面のグラフにする材料を返す:

- スキルの使用（押した手と、追加発動などの手）と、発動/詠唱/継続の区間
- バフの区間（同じ種類が重なっている数つき）
- リソース（霊火・炎舞ゲージ・HP・スタミナ…）の値の推移
- 1秒ごとのダメージ（スキル別）と、押せなかった手（リキャスト・コスト不足など）
- 「押す」を待たずに飛ばした手と理由（待っても出ない: コスト不足・使用条件。`rotation_script.skip_reason`）

記録係は乱数も状態も触らないので、結果は記録しないときと同じ（`timeline` は合計ダメージが
`Scenario.mean(seeds=[seed])` と一致することをテストで確かめている）。
"""

import bisect
import re

from engine.debug_log import DebugLog


class TimelineLog(DebugLog):
    """`DebugLog` のうち、タイムラインに要るものだけを安く記録する。"""

    def __init__(self):
        super().__init__()
        self.uses = []          # (時刻, スキル)
        self.blocked = []       # (時刻, スキル, 理由)
        self.skipped = []       # (時刻, スキル, 理由, 待っている間に諦めたか)
        self.activities = []    # (時刻, start/switch/finish/cancel, スキル, 種類)
        self.derived = []       # (時刻, 派生スキル, 次の操作を待たせる時刻)
        self.buffs = []         # (時刻, apply/expire, ActiveModifier)
        self.resources = []     # (時刻, 名前, 現在値, 上限)
        self.attacks = []       # (時刻, スキル, ダメージ, 会心, 幸運)

    def log_event(self, event, phase, **details):
        pass

    def log_state(self, now, title, state):
        pass

    def log_skill_use(self, now, skill, state):
        self.uses.append((now, skill))

    def log_skill_use_blocked(self, now, skill, remaining, reason=""):
        self.blocked.append((now, skill, reason))

    def log_step_skipped(self, now, skill, reason, waited=False):
        self.skipped.append((now, skill, reason, waited))

    def log_activity(self, now, action, activity, reason=""):
        self.activities.append((now, action, activity.skill, activity.kind.value))

    def log_derived_press(self, now, skill, until):
        self.derived.append((now, skill, until))

    def log_buff_change(self, now, action, active_modifier):
        self.buffs.append((now, action, active_modifier))

    def log_attack(self, context, combat):
        self.attacks.append((combat.time, combat.skill, combat.damage, combat.critical, combat.lucky))

    def log_resource_gain(self, now, name, requested, gained, resource, source=None):
        self.resources.append((now, name, resource.current, resource.maximum))

    def log_resource_spend(self, now, name, requested, spent, resource, source=None):
        self.resources.append((now, name, resource.current, resource.maximum))


# よく出るバフの表示名（無いものはクラスの docstring の最初の句か、スキルのバフならスキルの名前）
BUFF_LABELS = {
    "RagingFlameEdge1Stack": "烈炎刃・一（会心率）",
    "RagingFlameEdge1StackS4": "烈炎刃・一（会心率）",
    "DamageAmpStack": "極・ダメージ増強",
    "FlameAreaZone": "炎舞エリア",
    "CrossRushBuff": "クロスラッシュ",
    "SpecialHitStack": "特殊攻撃のスタック",
    "LifestealBuff": "HP吸収",
    "HpWaveStack": "極・HP変動",
}

# 段階を持つバフ（`属性` の値の推移をリソースと同じ折れ線で出す）: クラス名 → (名前, 表示名, 上限, 属性)
LEVEL_BUFFS = {
    "FormlessRankBuff": ("formless_rank", "双炎ランク（6=S）", 6, "rank"),
}

BLOCK_REASONS = {
    "recast": "リキャスト中", "cost": "コスト不足", "condition": "使用条件を満たさない",
    "use_delay": "前の手の使用の遅延中", "casting": "発動中", "self_use_block": "同じスキルの実行中",
}

# 「押す」を飛ばした理由（`rotation_script.skip_reason`）
SKIP_REASONS = {
    "cost": "コスト不足", "condition": "待っても使用条件を満たさない", "recast": "リキャストが戻らない",
}


def _skip_reason_label(reason, waited):
    label = SKIP_REASONS.get(reason, reason)
    return f"待っている間に{label}になった" if waited else label


def _skill_label(skill):
    from optimizer.report import SKILL_DISPLAY_NAMES
    from webapp.builds import EXTRA_SKILL_NAMES

    name = getattr(skill, "name", None) or type(skill).__name__
    return name, EXTRA_SKILL_NAMES.get(name) or SKILL_DISPLAY_NAMES.get(name) or getattr(skill, "display_name", None) or name


def _buff_label(modifier, skill_names):
    cls = type(modifier)
    if cls.__name__ in BUFF_LABELS:
        return BUFF_LABELS[cls.__name__]
    outer = cls.__qualname__.split(".")[0]
    if outer != cls.__name__ and outer in skill_names:   # スキルの内部クラスのバフ（Ignition.Buff）
        return skill_names[outer]
    display = getattr(modifier, "display_name", None)
    if isinstance(display, str) and display:
        return display
    doc = (cls.__doc__ or "").strip()
    if not doc and cls.__name__.endswith("Buff"):   # `GaleBuff` の説明は同じモジュールの `Gale` にある
        import sys
        owner = getattr(sys.modules.get(cls.__module__), cls.__name__[:-len("Buff")], None)
        doc = ((owner.__doc__ if owner else "") or "").strip()
    if doc:
        head = re.split(r"[（(。、,:：\n]", doc, maxsplit=1)[0].strip()
        if 0 < len(head) <= 24:
            return head
    if outer != cls.__name__:   # アビリティの内部クラスのバフ（`FormlessCombo.Stack`）はアビリティの名前
        import sys
        owner = getattr(sys.modules.get(cls.__module__), outer, None)
        head = re.split(r"[（(。、,:：\n]", ((owner.__doc__ if owner else "") or "").strip(), maxsplit=1)[0].strip()
        if 0 < len(head) <= 24:
            return head
    return cls.__qualname__


def _intervals(events, end):
    """[(時刻, +1/-1)] → 重なっている数が正の区間 [(開始, 終了, 最大の重なり)]。"""
    result = []
    count, start, peak = 0, None, 0
    for time, delta in sorted(events, key=lambda e: (e[0], -e[1])):
        if count == 0 and delta > 0:
            start, peak = time, 0
        count += delta
        peak = max(peak, count)
        if count == 0 and start is not None:
            result.append([round(start, 3), round(time, 3), peak])
            start = None
    if count > 0 and start is not None:
        result.append([round(start, 3), round(end, 3), peak])
    return result


def _covered(spans):
    """並べた区間 [(開始, 終了)] の和集合の長さ（重なりは1回だけ数える）。"""
    total, cur = 0.0, None
    for a, b in spans:
        if cur is None or a > cur:
            total += b - a
            cur = b
        elif b > cur:
            total += b - cur
            cur = b
    return total


def timeline(data, seed=0):
    """`data`（画面のビルド）を seed で1本回したタイムライン。"""
    from optimizer.spec import build_scenario
    from engine.simulator import Simulator
    from webapp.builds import RESOURCE_LABELS, _check_runnable, spec_from_json

    spec = spec_from_json(data)
    _check_runnable(spec)
    scenario = build_scenario(spec)
    log = TimelineLog()
    character = scenario.build()
    simulator = Simulator(
        character, seed=int(seed), expected_damage=True, sample_events=True,
        target=scenario.target, debug_log=log,
    )
    if scenario.setup is not None:
        scenario.setup(simulator)
    initial = {
        name: (r.current, r.maximum)
        for name, r in simulator.state.resources._resources.items()
    }
    simulator.execute_action(scenario.rotation())
    simulator.run(until=scenario.duration, from_first_hit=scenario.clock_from_first_hit)
    result = simulator.result
    first_hit = result.first_hit_time or 0.0
    end = simulator.state.time
    if scenario.duration is not None and scenario.clock_from_first_hit:
        end = max(end, first_hit + scenario.duration)

    equipped = {s.name for s in character.skills}
    skill_names = {type(s).__name__: _skill_label(s)[1] for s in character.skills}
    for s in character.skills:   # 型名の親（`MukuBossS4` → `MukuBoss`）でも引けるように
        for base in type(s).__mro__[1:]:
            if base.__name__ not in skill_names and getattr(base, "name", None) == s.name:
                skill_names[base.__name__] = _skill_label(s)[1]

    # ---- スキル：押した手・追加発動・実行の区間
    lanes = {}

    # 押して出す派生スキル（クリムゾンインパクト・最後の一撃・クリムゾンブロウ）も押した手のレーンに出す。
    # 発動の区間を持つ（＝追加発動ではなく押して出した）装備していないスキル（ラースアクスの2〜4段目）も押した手にする
    derived = {_skill_label(skill)[0] for _, skill, _ in log.derived}
    derived |= {_skill_label(skill)[0] for _, _, skill, _ in log.activities}

    def lane(skill):
        name, label = _skill_label(skill)
        if name not in lanes:
            lanes[name] = {
                "name": name, "label": label, "pressed": name in equipped or name in derived,
                "uses": [], "spans": [], "blocked": [], "skipped": [], "damage": 0.0, "hits": 0,
            }
        return lanes[name]

    for time, skill in log.uses:
        lane(skill)["uses"].append(round(time, 3))
    open_spans = {}
    for time, action, skill, kind in log.activities:
        key = _skill_label(skill)[0]
        if action == "start":
            open_spans[key] = (time, kind)
        elif action == "switch":
            if key in open_spans:
                start, old = open_spans[key]
                lane(skill)["spans"].append([round(start, 3), round(time, 3), old])
            open_spans[key] = (time, kind)
        elif key in open_spans:
            start, old = open_spans.pop(key)
            lane(skill)["spans"].append([round(start, 3), round(time, 3), old + ("" if action == "finish" else "-cancel")])
    for key, (start, kind) in open_spans.items():
        lanes[key]["spans"].append([round(start, 3), round(end, 3), kind])
    # 派生スキルは Activity が立たないので、次の操作を待たせる時刻までを発動の区間にする
    # （その前に別の手を押していればそこまで）
    pressed_uses = sorted(t for t, skill in log.uses if _skill_label(skill)[0] in equipped | derived)
    for time, skill, until in log.derived:
        index = bisect.bisect_right(pressed_uses, time + 1e-9)
        stop = min(until, pressed_uses[index]) if index < len(pressed_uses) else until
        lane(skill)["spans"].append([round(time, 3), round(min(stop, end), 3), "cast"])
    for time, skill, reason in log.blocked:
        entry = lane(skill)
        if len(entry["blocked"]) < 400:
            entry["blocked"].append([round(time, 3), BLOCK_REASONS.get(reason, reason)])
    skip_counts = {}
    for time, skill, reason, waited in log.skipped:
        entry = lane(skill)
        label = _skip_reason_label(reason, waited)
        if len(entry["skipped"]) < 400:
            entry["skipped"].append([round(time, 3), label])
        key = (entry["name"], label)
        skip_counts[key] = skip_counts.get(key, 0) + 1
    skipped = [
        {"name": name, "label": lanes[name]["label"], "reason": label, "count": count}
        for (name, label), count in sorted(skip_counts.items(), key=lambda kv: -kv[1])
    ]

    # ---- ダメージ（1秒ごと・スキル別）
    seconds = int(end) + 1
    per_second = [0.0] * seconds
    by_skill = {}
    crits = 0
    for time, skill, damage, critical, lucky in log.attacks:
        entry = lane(skill)
        entry["damage"] += damage
        entry["hits"] += 1
        crits += bool(critical)
        index = min(int(time), seconds - 1)
        per_second[index] += damage
        by_skill.setdefault(entry["name"], [0.0] * seconds)[index] += damage

    # ---- バフ
    buff_events = {}
    buff_labels = {}
    for time, action, active in log.buffs:
        cls = type(active.modifier)
        key = f"{cls.__module__}.{cls.__qualname__}"
        buff_labels.setdefault(key, _buff_label(active.modifier, skill_names))
        buff_events.setdefault(key, []).append((time, 1 if action == "apply" else -1))
    levels = {}
    for time, action, active in log.buffs:
        spec = LEVEL_BUFFS.get(type(active.modifier).__name__)
        if spec is None:
            continue
        name, label, maximum, attribute = spec
        entry = levels.setdefault(name, {"name": name, "label": label, "maximum": maximum, "points": [[0.0, 0]]})
        value = getattr(active.modifier, attribute) if action == "apply" else 0
        points = entry["points"]
        if points[-1][0] == round(time, 3):   # 付け直し（同じ時刻の失効と付与）は付与の値
            points[-1][1] = value
        else:
            points.append([round(time, 3), value])
    buffs = [
        {"key": key, "label": buff_labels[key], "spans": _intervals(events, end)}
        for key, events in buff_events.items()
    ]
    for buff in buffs:
        buff["uptime"] = sum(b - a for a, b, _ in buff["spans"]) / end if end else 0.0
    buffs.sort(key=lambda b: -b["uptime"])

    # ---- リソース
    series = {
        name: {"name": name, "label": RESOURCE_LABELS.get(name, name), "maximum": maximum,
               "points": [[0.0, current]]}
        for name, (current, maximum) in initial.items()
    }
    for time, name, current, maximum in log.resources:
        entry = series.setdefault(name, {
            "name": name, "label": RESOURCE_LABELS.get(name, name), "maximum": maximum, "points": [],
        })
        entry["maximum"] = maximum
        points = entry["points"]
        if points and abs(points[-1][0] - time) < 1e-9:
            points[-1][1] = current
        else:
            points.append([round(time, 3), current])
    resources = [s for s in series.values() if len(s["points"]) > 1]
    resources += [s for s in levels.values() if len(s["points"]) > 1]

    pressed = sorted((l for l in lanes.values() if l["pressed"]), key=lambda l: l["uses"][0] if l["uses"] else 1e9)
    procs = sorted((l for l in lanes.values() if not l["pressed"]), key=lambda l: -l["damage"])
    busy = _covered(sorted((a, b) for l in pressed for a, b, _ in l["spans"]))
    return {
        "seed": int(seed),
        "end": end, "first_hit": first_hit, "duration": scenario.duration,
        "total": result.total_damage, "hits": len(log.attacks), "crits": crits,
        "busy": busy,
        "lanes": pressed + procs,
        "skipped": skipped,
        "buffs": buffs,
        "resources": resources,
        "damage": {"per_second": per_second, "by_skill": by_skill},
    }
