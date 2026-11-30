"""モジュール（パワーコア）の基底クラスと、リンクレベル→効果レベルの解決。

ゲームでは「モジュール」1個にパワーコアが1~3種類付いており、**同じ種類のコアの
リンクレベルは装備している全モジュールぶんが加算**されて、合計が閾値を超えると
そのコアの Lv1~6 の効果が有効になる。このリポジトリはモジュール個体を持たず、
**コアごとに合計リンクレベルを直接指定する**仮の入口にしてある::

    builder.module("crit_focus", 20)   # 集中・会心のリンクレベル20 → 効果Lv6

効果の数値の出典は https://blueprotocol-fan.com/sr-module/ 。

数値は「レベル→実値」の並び（`VALUES`）で持つ。グレードごとにサブクラスを作る因子
（`factors/factor_grades.py`）と違い、レベルは**装備時に決まる**のでクラス属性では
なくインスタンスが持つ（`Module(link_level)`）。
"""

from model.modifier import Modifier


# 効果 Lv1~6 が有効になるリンクレベルの閾値
LINK_THRESHOLDS = (1, 4, 8, 12, 16, 20)
MAX_LEVEL = len(LINK_THRESHOLDS)


def effect_level(link_level):
    """リンクレベルの合計から効果レベル（0~6。0 は効果なし）を返す。"""
    level = 0
    for index, threshold in enumerate(LINK_THRESHOLDS, start=1):
        if link_level >= threshold:
            level = index
    return level


# ジョブ依存の振り分けを表すセンチネル（装備の `equipment/fields.py` と同じ考え方）。
# コアの表記「適応物理/魔法攻撃力」「適応筋力/知力/敏捷」は、そのジョブが使う側だけが
# 上がるという意味なので、行き先は Job を見て決める。
ADAPTIVE_ATK = "@adaptive_atk"              # 適応物理/魔法攻撃力
ADAPTIVE_ATK_UP = "@adaptive_atk_up"        # 同じくその乗算値（「攻撃力+6%」）
ADAPTIVE_MAIN_STAT = "@adaptive_main_stat"  # 適応筋力/知力/敏捷


def _resolve_field(key, job):
    """VALUES のキーを WorkingStat のフィールド名へ解決する（無ければ None）。"""
    if key == ADAPTIVE_ATK:
        return "atk" if job.damage_type == "physical" else "atk_magic"
    if key == ADAPTIVE_ATK_UP:
        return "atk_up" if job.damage_type == "physical" else "atk_magic_up"
    if key == ADAPTIVE_MAIN_STAT:
        return job.main_stat
    return key


class Module(Modifier):
    """パワーコア1種。`name` は ID 指定（`Job.available_modules` から引く）に使う。

    `VALUES` は「キー → Lv1~6 の値」で、キーは `WorkingStat` のフィールド名か
    上記のセンチネル。**アンダースコアで始まるキーは自動では適用されない**——
    条件付きの効果（スキル種別を見る、バフとして付く）の数値置き場で、
    サブクラスが `self.value("_...")` で読んで自分で適用する。
    """

    name = None
    display_name = ""

    VALUES: dict[str, tuple] = {}

    # VALUES の数値を足すだけ（`_` で始まる条件付きの数値は別のフックが扱う）
    constant_raw = True

    def __init__(self, link_level=0):
        if link_level < 0:
            raise ValueError(f"リンクレベルが負: {link_level}")
        self.link_level = link_level
        self.level = effect_level(link_level)

    def value(self, key):
        """現在の効果レベルでの数値（レベルが届いていなければ 0）。"""
        values = self.VALUES.get(key)
        if not values or self.level == 0:
            return 0
        return values[min(self.level, len(values)) - 1]

    def modify_raw(self, context):
        """`VALUES` の数値を `WorkingStat` へ足す。

        条件付きの効果を持つコアは、この上に `modify_final` や `on_hit` を足す
        （`super().modify_raw(context)` を呼ぶ必要はない——キーを `_` 始まりに
        しておけばここでは触らないため）。
        """
        if self.level == 0:
            return

        stat = context.working_stat
        job = context.character.job

        for key in self.VALUES:
            if key.startswith("_"):
                continue

            amount = self.value(key)
            if not amount:
                continue

            field = _resolve_field(key, job)
            if field is None:
                # メインステータスを持たないジョブ（Job.main_stat が None）
                continue

            setattr(stat, field, getattr(stat, field) + amount)


class ModuleLinkBonus(Modifier):
    """リンク効果。

    装備したリンクレベルの**合計**がそのままリンク効果の数で、1つにつき
    筋力・知力・敏捷・耐久力がそれぞれ +2。`CharacterBuilder.build` が合計を
    数えて1つだけ作る（装備しているコアの数ではなくレベルの合計であることに注意）。
    """

    PER_LINK = 2
    FIELDS = ("strength", "intellect", "agility", "endurance")

    constant_raw = True

    def __init__(self, total_link_level):
        self.total_link_level = total_link_level

    @property
    def bonus(self):
        return self.total_link_level * self.PER_LINK

    def modify_raw(self, context):
        stat = context.working_stat
        for field in self.FIELDS:
            setattr(stat, field, getattr(stat, field) + self.bonus)
