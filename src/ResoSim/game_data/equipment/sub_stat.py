from enum import Enum


class SubStat(Enum):
    """装備の「ステータス1~3」に乗る生ステータス。

    値は `CharacterStat` のフィールド名そのもの。集約時に getattr/setattr で使う。
    """

    CRIT = "crit_raw"                   # 会心
    FAST = "fast_raw"                   # ファスト
    LUCK = "luck_raw"                   # 幸運
    MASTERY = "mastery_raw"             # 器用
    VERSATILITY = "versatility_raw"     # 万能

    @classmethod
    def coerce(cls, spec):
        """str / SubStat のどちらでも受け取る。

        `"crit"` のような短い名前と `"crit_raw"` のようなフィールド名の両方を許す。
        """
        if isinstance(spec, cls):
            return spec
        if isinstance(spec, str):
            for member in cls:
                if spec in (member.value, member.name.lower()):
                    return member
        raise ValueError(
            f"Unknown sub stat: {spec!r}. "
            f"available: {sorted(m.name.lower() for m in cls)}"
        )

    @property
    def field(self):
        """加算先の `CharacterStat` フィールド名。"""
        return self.value

    @property
    def display_name(self):
        return SUB_STAT_DISPLAY_NAMES[self]


SUB_STAT_DISPLAY_NAMES = {
    SubStat.CRIT: "会心",
    SubStat.FAST: "ファスト",
    SubStat.LUCK: "幸運",
    SubStat.MASTERY: "器用",
    SubStat.VERSATILITY: "万能",
}

# ステータス1~3 に出うる5種すべて（この中から部位/メインステータスごとに1種が除外される）
ALL_SUB_STATS = tuple(SUB_STAT_DISPLAY_NAMES)
