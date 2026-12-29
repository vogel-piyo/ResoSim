"""映痕（S4）。

幻影因子の「因子回路」に着ける効果。モジュールと同じく**手に入るものが乱数で決まる**ので、選択（どの効果を
いくつの値で）と効果の数値を分けて持つ: `Imprint` が1つぶんの選択（効果の名前と値）、`IMPRINT_EFFECTS` が
効果の定義（属性映痕かクラス映痕か・何に足すか・不朽の値）。

装備は `CharacterBuilder.imprint("atk_up", 0.03)`（`"atk_up:0.03"` でもよい）。回路の数は装備している
幻影因子の `CIRCUITS` の合計で、`build()` が確かめる（属性映痕は「属性のみ」＋「ステータス/クラスタイプ」まで、
クラス映痕は「クラスのみ」＋「ステータス/クラスタイプ」まで、合計は全部の回路まで）。どの因子の回路に着けたかは
効果に関係しないので持たない。

**入れていないもの**: 魔法防御力・祈りダメージ軽減・精錬防御力・全属性耐性（被ダメージのモデルが無い）。
選べるが効かない（`kind="none"`）。

「進化ステータス±」（会心+／器用さ- など）は、上げる側だけが値で変わり、下げる側は値によらず6%。
同じ効果をいくつ着けても、値の一番大きい1つだけが有効（`CharacterBuilder.build` が `Imprint.inactive` を立てる）。

**仮**:
- 祈りダメージ（以前の仮称は祈願ダメージ）＝シーズンダメージの区分（`dmg_genmou`）。祈り防御無視は敵の祈願防御力（2142）から引く（ダメージ計算式の記事）
- クラス映痕「幸運の一撃」は幸運の一撃のダメージ（スキルに依存しないステータスで計算する）に掛ける
"""

from dataclasses import dataclass

from game_data.imagines.imagine import add_adaptive_atk_up
from model.modifier import Modifier


ATTRIBUTE = "attribute"
CLASS = "class"


@dataclass(frozen=True)
class ImprintEffect:
    name: str
    display_name: str
    category: str               # ATTRIBUTE / CLASS
    group: str                  # メイン / 次要 / 极性 / 韧性 / 元素 / クラス
    kind: str                   # 適用の仕方（Imprint.modify_raw / modify_final）
    max_value: float            # 不朽の値（これを超える値は弾く）
    target: object = None       # kind ごとの行き先（フィールド名・スキル名・(上げる側, 下げる側)）


def _attribute(name, display_name, group, kind, max_value, target=None):
    return ImprintEffect(name, display_name, ATTRIBUTE, group, kind, max_value, target)


ATTRIBUTE_EFFECTS = (
    # メイン
    _attribute("main_stat_up", "筋力/知力/敏捷+%", "メイン", "main_stat_up", 0.015),
    _attribute("atk_up", "物理/魔法攻撃力+%", "メイン", "atk_up", 0.03),
    # サブ（固定値）
    *(_attribute(f"{stat}_flat", f"{label}+N", "サブ", "raw", 2000, f"{stat}_raw")
      for stat, label in (("crit", "会心"), ("fast", "ファスト"), ("luck", "幸運"),
                          ("mastery", "器用さ"), ("versatility", "万能"))),
    # サブ（進化ステータス±）
    *(_attribute(f"{up}_up_{down}_down", f"{up_label}+／{down_label}-", "サブ", "conversion",
                 0.10, (up, down))
      for up, down, up_label, down_label in (
          ("crit", "mastery", "会心", "器用さ"), ("luck", "fast", "幸運", "ファスト"),
          ("mastery", "luck", "器用さ", "幸運"), ("fast", "crit", "ファスト", "会心"))),
    # 極性
    _attribute("season_damage", "祈りダメージ+%", "極性", "raw", 0.03, "dmg_genmou"),
    _attribute("season_defense_ignore", "祈り防御無視+N", "極性", "raw", 100,
               "season_defense_ignore"),
    _attribute("attack_speed", "攻撃速度+%", "極性", "raw", 0.025, "attack_speed_bonus"),
    _attribute("chant_speed", "詠唱速度+%", "極性", "raw", 0.035, "chant_speed_bonus"),
    _attribute("refinement_up", "精錬物理/魔法攻撃力+%", "極性", "raw", 0.15, "refinement_up"),
    # 耐久力
    _attribute("physical_defense", "物理防御力+N", "耐久力", "raw", 1000, "defense"),
    _attribute("magic_defense", "魔法防御力+N", "耐久力", "none", 800),
    _attribute("hp_up", "HP上限+%", "耐久力", "raw", 0.03, "hp_up"),
    _attribute("season_damage_reduction", "祈りダメージ軽減+%", "耐久力", "none", 0.02),
    _attribute("refinement_defense", "精錬防御力+%", "耐久力", "none", 0.15),
    # 属性（その属性の攻撃力。ジョブの属性と同じものだけが効く）
    *(_attribute(f"element_atk_{element}", f"{label}属性攻撃力+N", "属性", "element_atk", 180,
                 element)
      for element, label in (("fire", "火"), ("ice", "氷"), ("forest", "森"), ("thunder", "雷"),
                             ("wind", "風"), ("rock", "岩"), ("light", "光"), ("dark", "闇"))),
    _attribute("all_resist", "全属性耐性+N", "属性", "none", 300),
)


# クラス映痕の数値の型（不朽の値）。頻度の高いスキルは低い
CLASS_STANDARD = 0.20
CLASS_FREQUENT = 0.096


def _class(name, display_name, skill, max_value=CLASS_STANDARD):
    return ImprintEffect(name, display_name, CLASS, "クラス", "skill_damage", max_value, skill)


# ツインストライカー。対象のスキルが無いもの（スパイラルブロウ・流星火・鬼火・フレアバースト・
# クリムゾンブロウ）は選べるが効かない
TWIN_STRIKER_CLASS_EFFECTS = (
    _class("ts_lucky_strike", "幸運の一撃", None, 0.049),
    _class("ts_blazing_swing", "ブレイズスイング", "blazing_swing"),
    _class("ts_spiral_blow", "スパイラルブロウ", "spiral_blow"),
    _class("ts_blaze_axe", "ブレイズアクス", "blaze_axe"),
    _class("ts_vortex_impact", "ヴォルテクスインパクト", "vortex_impact"),
    _class("ts_twin_rush", "ツインラッシュ", "twin_rush"),
    _class("ts_wrath_axe", "ラースアクス", "wrath_axe"),
    _class("ts_axe_spiral", "アクススパイラル", "axe_spiral"),
    _class("ts_burning_rush", "バーニングラッシュ", "burning_rush", CLASS_FREQUENT),
    _class("ts_lava_impact", "ラーヴァインパクト", "lava_impact"),
    _class("ts_burning_cross", "バーニングクロス", "burning_cross"),
    _class("ts_eruption", "イラプション", "eruption", CLASS_FREQUENT),
    _class("ts_meteor_fire", "流星火", "hellfire_meteor"),
    _class("ts_onibi", "鬼火", "oni_bi"),
    _class("ts_flare_burst", "フレアバースト", "flare_burst"),
    _class("ts_final_strike", "バーニングラッシュ・最後の一撃", "final_strike"),
    _class("ts_crimson_blow", "クリムゾンブロウ", "crimson_blow"),
    _class("ts_flame_spin", "フレイムスピン", "flame_spin", CLASS_FREQUENT),
    _class("ts_crimson_impact", "クリムゾンインパクト", "crimson_impact", 0.135),
)


IMPRINT_EFFECTS = ATTRIBUTE_EFFECTS + TWIN_STRIKER_CLASS_EFFECTS
_BY_NAME = {effect.name: effect for effect in IMPRINT_EFFECTS}


def imprint_effect(name):
    try:
        return _BY_NAME[name]
    except KeyError:
        raise ValueError(
            f"unknown imprint effect: {name!r}（有効な名前: {', '.join(sorted(_BY_NAME))}）"
        ) from None


class Imprint(Modifier):
    """映痕1つ（効果と値）。"""

    def __init__(self, effect, value):
        if isinstance(effect, str):
            effect = imprint_effect(effect)
        if not 0 < value <= effect.max_value + 1e-9:
            raise ValueError(
                f"映痕 {effect.display_name} の値は 0 より大きく {effect.max_value} 以下（given {value}）"
            )
        self.effect = effect
        self.value = value
        # 進化ステータス±で、同じ効果の一番大きい1つではないもの（効かない）。CharacterBuilder.build が立てる
        self.inactive = False

    @property
    def name(self):
        return self.effect.name

    # modify_raw は効果と値だけで決まる（クラス映痕は modify_raw で何もしない）
    constant_raw = True

    def modify_raw(self, context):
        if self.inactive:
            return
        effect = self.effect
        stat = context.working_stat
        kind = effect.kind
        if kind == "raw":
            setattr(stat, effect.target, getattr(stat, effect.target) + self.value)
        elif kind == "main_stat_up":
            stat.main_stat_up += self.value
        elif kind == "atk_up":
            add_adaptive_atk_up(context, self.value)
        elif kind == "conversion":
            up, down = effect.target
            up_field = f"{up}_conversion_multiplier"
            down_field = f"{down}_conversion_multiplier"
            setattr(stat, up_field, getattr(stat, up_field) * (1 + self.value))
            setattr(stat, down_field, getattr(stat, down_field) * (1 - self.CONVERSION_DOWN))
        elif kind == "element_atk":
            if context.character.job.element == effect.target:
                field = f"atk_{effect.target}_element"
                setattr(stat, field, getattr(stat, field) + self.value)

    CONVERSION_DOWN = 0.06      # 進化ステータス±の下げる側

    def modify_final(self, context):
        effect = self.effect
        if effect.kind != "skill_damage":
            return
        name = context.skill.name
        if effect.target is None:
            # 幸運の一撃（スキルに依存しないステータス＝NO_SKILL で計算される）
            matched = name is None
        else:
            matched = name is not None and name.startswith(effect.target)
        if matched:
            context.final_stat.dmg_genmou += self.value

    def __repr__(self):
        return f"Imprint({self.effect.name!r}, {self.value!r})"


def parse_imprint(spec, value=None):
    """`"atk_up:0.03"` / `("atk_up", 0.03)` / `Imprint` → `Imprint`。"""
    if isinstance(spec, Imprint):
        return spec
    if isinstance(spec, tuple):
        spec, value = spec
    if value is None:
        if ":" not in spec:
            raise ValueError(f"映痕の値が無い: {spec!r}（\"名前:値\" か imprint(名前, 値)）")
        spec, text = spec.split(":", 1)
        value = float(text)
    return Imprint(spec, value)
