"""スキルのランク（G0〜G6）。

数値だけがランクで変わるスキルは、`GRADES`（ランク → クラス属性の上書き）を持つ `GradedSkill` にする。
装備は `.skill("twin_rush", 0)` か `.skill("twin_rush:0")`（イマジンの凸と同じ書き方）。省略すると
`DEFAULT_GRADE`（G6。これまでの値）。

ランクごとに**数値だけのサブクラス**を作る（イマジンの凸と同じ理由: リキャストやチャージ・攻撃は型の属性として
読まれ、`RecastManager` は型をキーにする）。`name` は同じなので、ローテーションの文字列はランクに依らない。
"""


class GradedSkill:
    """ランクを持つスキルの混ぜ込み。`Skill` より前に継承する。"""

    DEFAULT_GRADE = 6
    # ランク → {クラス属性: 値}。DEFAULT_GRADE の値はクラス自身に書く
    GRADES = {}
    grade = DEFAULT_GRADE

    def __new__(cls, grade=None, **kwargs):
        if grade is not None and grade != cls.grade:
            cls = cls.at_grade(grade)
        return super().__new__(cls)

    def __init__(self, grade=None, **kwargs):
        super().__init__(**kwargs)

    @classmethod
    def at_grade(cls, grade):
        """そのランクの（数値だけの）サブクラス。既定のランクなら元のクラスそのもの。"""
        base = cls.__dict__.get("_grade_base") or cls
        if grade == base.DEFAULT_GRADE:
            return base
        if grade not in base.GRADES:
            raise ValueError(
                f"{base.name}: G{grade} の値が無い（入っているのは "
                f"{sorted({base.DEFAULT_GRADE, *base.GRADES})}）"
            )
        cache = base.__dict__.get("_graded")
        if cache is None:
            cache = {}
            setattr(base, "_graded", cache)
        graded = cache.get(grade)
        if graded is None:
            graded = type(base.__name__, (base,), {
                **base.GRADES[grade],
                "grade": grade,
                "_grade_base": base,
                "__module__": base.__module__,
                "__qualname__": f"{base.__qualname__}[G{grade}]",
            })
            cache[grade] = graded
        return graded
