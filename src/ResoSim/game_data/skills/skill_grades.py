"""スキルのランク（G0〜G6）とレベル（Lv1〜30）。

倍率はランクだけ、固定値はレベルだけで変わる（リキャスト・チャージ・時間は変わらない。値は `skill_rank_tables.py`）。
数値がランク・レベルで変わるスキルは `GradedSkill` を混ぜ、`rank_props(ランク, レベル)` でその値のクラス属性を返す。
クラス自身の値は `DEFAULT_GRADE`・`DEFAULT_LEVEL`（G6・Lv30）のもの。

キャラクターが持つ性質なので、ビルドでは装備とは別に持つ（`CharacterBuilder.skill_rank`・`BuildSpec.skill_ranks`）。
基本攻撃・特殊攻撃・究極スキルのように自動で装備されるものも同じ。ランクだけなら `.skill("twin_rush", 0)`・
`.skill("twin_rush:0")` とも書ける。

ランク・レベルごとに**数値だけのサブクラス**を作る（イマジンの凸と同じ理由: リキャストやチャージ・攻撃は型の属性として
読まれ、`RecastManager` は型をキーにする）。`name` は同じなので、ローテーションの文字列はランクに依らない。

派生スキル（クリムゾンインパクト・炎舞エリア・クリムゾンブロウ）は、派生元のスキル（`RANK_SOURCE`）のランク・レベルに従う
（`derived_class`）。
"""

from game_data.skills.skill_rank_tables import MAX_GRADE, MAX_LEVEL

# (元のクラス, ランク, レベル) → 数値だけのサブクラス。クラスの属性に持たせると、属性を読む側（書き出し）に見えてしまう
_RANKED = {}
_BASES = {}


def check_rank(name, grade, level):
    """ランク・レベルを整数にして返す（範囲の外なら ValueError）。"""
    if grade != int(grade) or not 0 <= grade <= MAX_GRADE:
        raise ValueError(f"{name}: ランクは G0〜G{MAX_GRADE}（{grade}）")
    if level != int(level) or not 1 <= level <= MAX_LEVEL:
        raise ValueError(f"{name}: レベルは Lv1〜{MAX_LEVEL}（{level}）")
    return int(grade), int(level)


class GradedSkill:
    """ランク・レベルを持つスキルの混ぜ込み。`Skill` より前に継承する。"""

    DEFAULT_GRADE = MAX_GRADE
    DEFAULT_LEVEL = MAX_LEVEL
    grade = DEFAULT_GRADE
    level = DEFAULT_LEVEL
    # 派生スキルなら、ランク・レベルの元になるスキルの名前
    RANK_SOURCE = None

    def __new__(cls, grade=None, level=None, **kwargs):
        if grade is not None or level is not None:
            cls = cls.at_rank(grade, level)
        return super().__new__(cls)

    def __init__(self, grade=None, level=None, **kwargs):
        super().__init__(**kwargs)

    @classmethod
    def rank_props(cls, grade, level):
        """そのランク・レベルで変わるクラス属性。"""
        raise NotImplementedError

    @classmethod
    def at_rank(cls, grade=None, level=None):
        """そのランク・レベルの（数値だけの）サブクラス。省略した方は今のまま、既定の値なら元のクラスそのもの。"""
        base = _BASES.get(cls, cls)
        grade, level = check_rank(
            base.name, cls.grade if grade is None else grade, cls.level if level is None else level,
        )
        if (grade, level) == (base.DEFAULT_GRADE, base.DEFAULT_LEVEL):
            return base
        key = (base, grade, level)
        ranked = _RANKED.get(key)
        if ranked is None:
            ranked = type(base.__name__, (base,), {
                **base.rank_props(grade, level),
                "grade": grade,
                "level": level,
                "__module__": base.__module__,
                "__qualname__": f"{base.__qualname__}[G{grade} Lv{level}]",
            })
            _BASES[ranked] = base
            _RANKED[key] = ranked
        return ranked


def derived_class(character, cls):
    """派生スキル `cls` を、派生元のスキル（`cls.RANK_SOURCE`）のランク・レベルにしたクラス。"""
    for skill in character.skills or ():
        if skill.name == cls.RANK_SOURCE:
            return cls.at_rank(skill.grade, skill.level)
    return cls
