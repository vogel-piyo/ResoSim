
from collections import defaultdict


class SimulationResult:

    def __init__(self):
        self.total_damage = 0
        self.attack_count = 0
        self.critical_count = 0
        self.lucky_count = 0
        self.skill_damage = defaultdict(float)
        self.skill_count = defaultdict(int)
        # skill_count のヒットのうち、幸運の一撃のダメージも出た数
        self.skill_lucky = defaultdict(int)
        # skill_damage のうち、幸運の一撃のダメージの分
        self.skill_luck_damage = defaultdict(float)
        # リソース獲得の累計。generated は稼いだ総量（上限で切り捨てられた分も含む）で、
        # gained は実際にリソースへ入った量。両者の差が「溢れた分」になる。
        self.resource_generated = defaultdict(float)
        self.resource_gained = defaultdict(float)
        # リソース消費の累計（実際に減った量）。
        self.resource_spent = defaultdict(float)
        # 最初のヒットの時刻（まだ無ければ None）。戦闘時間を最初のヒットから数えるのに使う
        self.first_hit_time = None

    def record(self, combat):
        if self.first_hit_time is None:
            self.first_hit_time = combat.time
        self.total_damage += combat.damage
        self.attack_count += 1

        if combat.critical:
            self.critical_count += 1

        if combat.lucky:
            self.lucky_count += 1

        self.skill_damage[combat.skill.name] += combat.damage
        self.skill_count[combat.skill.name] += 1
        self.skill_lucky[combat.skill.name] += int(combat.lucky and combat.luck_damage > 0)
        self.skill_luck_damage[combat.skill.name] += (
            combat.luck_damage if combat.luck_total is None else combat.luck_total)

    def record_resource_gain(self, name, requested, gained):
        self.resource_generated[name] += requested
        self.resource_gained[name] += gained

    def record_resource_spend(self, name, spent):
        self.resource_spent[name] += spent
