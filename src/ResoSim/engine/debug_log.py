from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class DebugEntry:
    time: float
    category: str
    title: str
    details: dict[str, Any] = field(default_factory=dict)


class DebugLog:
    def __init__(self):
        self.entries: list[DebugEntry] = []

    def record(self, time: float, category: str, title: str, **details):
        self.entries.append(
            DebugEntry(
                time=time,
                category=category,
                title=title,
                details=details,
            )
        )

    def log_event(self, event, phase: str, **details):
        title = f"{phase} {type(event).__name__}"
        payload = {
            "event": self._describe_event(event),
            **details,
        }
        self.record(event.time, "event", title, **payload)

    def log_skill_use_blocked(self, now: float, skill, remaining: float, reason: str = ""):
        self.record(
            now,
            "skill",
            "blocked",
            skill=self._describe_skill(skill),
            reason=reason,
            remaining_recast=remaining,
        )

    def log_step_skipped(self, now: float, skill, reason: str, waited: bool = False):
        """ローテーションの「押す」を、待っても出ないので押さずに飛ばした（`waited` は待っている間に諦めた）。"""
        self.record(now, "skill", "skipped", skill=self._describe_skill(skill), reason=reason, waited=waited)

    def log_activity(self, now: float, action: str, activity, reason: str = ""):
        details = {
            "skill": self._describe_skill(activity.skill),
            "kind": activity.kind.value,
            "end_time": activity.end_time,
        }
        if reason:
            details["reason"] = reason
        self.record(now, "activity", action, **details)

    def log_derived_press(self, now: float, skill, until: float):
        """押して出す派生スキル（クリムゾンインパクト・最後の一撃・クリムゾンブロウ）を出した。

        派生スキルは `trigger_skill`（free）で撃つので `Activity` が立たない。次の操作を待たせる
        `busy_until`（`until`）までを、発動の区間として記録する。
        """
        self.record(now, "activity", "derived", skill=self._describe_skill(skill), end_time=until)

    def log_skill_use(self, now: float, skill, state):
        self.record(
            now,
            "skill",
            "use",
            skill=self._describe_skill(skill),
            state=self._describe_state(state),
        )

    def log_buff_change(self, now: float, action: str, active_modifier):
        self.record(
            now,
            "buff",
            action,
            modifier=self._describe_modifier(active_modifier.modifier),
            expire_time=active_modifier.expire_time,
        )

    def log_attack(self, context, combat):
        self.record(
            combat.time,
            "attack",
            "resolved",
            skill=self._describe_skill(combat.skill),
            attack=asdict(combat.attack),
            state=self._describe_state(context.battle_state),
            working_stat=asdict(context.working_stat),
            final_stat=asdict(context.final_stat),
            result={
                "damage": combat.damage,
                "critical": combat.critical,
                "lucky": combat.lucky,
            },
        )

    def log_resource_gain(self, now: float, name, requested, gained, resource, source=None):
        self.record(
            now,
            "resource",
            "gain",
            resource=name,
            requested=requested,
            gained=gained,
            current=resource.current,
            maximum=resource.maximum,
            source=self._describe_modifier(source) if source is not None else None,
        )

    def log_resource_spend(self, now: float, name, requested, spent, resource, source=None):
        self.record(
            now,
            "resource",
            "spend",
            resource=name,
            requested=requested,
            spent=spent,
            current=resource.current,
            maximum=resource.maximum,
            source=self._describe_modifier(source) if source is not None else None,
        )

    def log_state(self, now: float, title: str, state):
        self.record(now, "state", title, state=self._describe_state(state))

    def render(self, categories=None):
        """categories を渡すと、そのカテゴリ（event/skill/activity/buff/attack/resource/state）だけを出す。"""
        lines = []
        for entry in self.entries:
            if categories is not None and entry.category not in categories:
                continue
            lines.append(
                f"[{entry.time:8.3f}] {entry.category:<6} {entry.title}: "
                f"{self._format_details(entry.details)}"
            )
        return "\n".join(lines)

    def _describe_event(self, event):
        details = {}
        skill = getattr(event, "skill", None)
        if skill is not None:
            details["skill"] = self._describe_skill(skill)
        attack = getattr(event, "attack", None)
        if attack is not None:
            details["attack"] = asdict(attack)
        active_modifier = getattr(event, "active_modifier", None)
        if active_modifier is not None:
            details["active_modifier"] = {
                "modifier": self._describe_modifier(active_modifier.modifier),
                "expire_time": active_modifier.expire_time,
            }
        index = getattr(event, "index", None)
        if index is not None:
            details["index"] = index
        return details

    def _describe_state(self, state):
        return {
            "time": state.time,
            "active_modifiers": [
                {
                    "modifier": self._describe_modifier(active.modifier),
                    "expire_time": active.expire_time,
                }
                for active in state.active_modifiers
            ],
            "recasts": state.recasts.snapshot(state.time),
            "resources": state.resources.snapshot(),
            "activity": state.describe_activity(),
            "busy_until": state.busy_until,
            "target": state.describe_target(),
        }

    def _describe_skill(self, skill):
        return getattr(skill, "name", None) or type(skill).__name__

    def _describe_modifier(self, modifier):
        return getattr(modifier, "name", None) or type(modifier).__name__

    def _format_details(self, details):
        parts = []
        for key, value in details.items():
            parts.append(f"{key}={self._format_value(value)}")
        return ", ".join(parts) if parts else "-"

    def _format_value(self, value):
        if isinstance(value, dict):
            items = ", ".join(
                f"{key}={self._format_value(item)}"
                for key, item in value.items()
            )
            return "{" + items + "}"
        if isinstance(value, list):
            items = ", ".join(self._format_value(item) for item in value)
            return "[" + items + "]"
        return repr(value)
