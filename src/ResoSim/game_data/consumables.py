"""料理と薬。

料理と薬は**それぞれ1つずつだけ**使える（`CharacterBuilder.consumable` が検証する）。
どちらも戦闘中ずっと効く常時効果として扱い、`Character.consumables` から
`gather_modifiers` が拾う。

| 効果の言い方 | 書く先 |
|---|---|
| 「追加で物理/魔法攻撃力+N」（料理攻撃力） | `WorkingStat.atk_flat`/`matk_flat`。攻撃力アップの**後**に足される |
| 「精鋭以上の対象に与えるダメージ+X%」 | `EliteFood.ELITE_DMG` → `FinalStat.dmg_bonus`（汎用ダメージ）。対象が精鋭以上のときだけ（対象のモデルが無ければ常時。アビリティ「焚攻」と同じ約束） |
| 「火属性強度+N」 | `WorkingStat.fire_element_strength`（率へ変換される属性強度） |
| 「物理/魔法ダメージ強化度+N」＝物理/魔法増強強度 | `WorkingStat.physical_amp_strength`/`magic_amp_strength` |

**シーズン**（`Consumable.season`）: 過去のシーズンの料理・薬は使えて値はそのまま、先のシーズンのもの
（S3 のジョブに S4 の料理）は `CharacterBuilder.consumable` が弾く（ジェムの `Gem.usable_in` と同じ）。
GUI の候補はジョブのシーズンで使えるもの（`consumables_of(category, season)`）。最適化の候補はさらに
`useful_consumables(category, job)` で、そのジョブに効かない効果（物理のジョブの魔法攻撃力など）を除いたうえで
ほかの1つ以上に全部の効果で負けているもの（S4 の物理攻撃力+335・精鋭+10% があるときの+280・酸菜魚G2 など）を除く。
"""

from game_data.battle_helpers import target_is_elite
from game_data.equipment.gem import SEASON_ORDER
from model.modifier import Modifier


FOOD = "food"
POTION = "potion"
CATEGORY_DISPLAY_NAMES = {FOOD: "料理", POTION: "薬"}


class Consumable(Modifier):
    """料理/薬1種。`EFFECTS` の `(WorkingStat のフィールド名, 加算値)` を常時足す。"""

    display_name = None
    category = None
    season = "s3"
    EFFECTS = ()

    constant_raw = True

    @classmethod
    def usable_in(cls, season):
        """シーズン `season`（id）のジョブが使えるか（そのシーズンかそれより前のもの）。"""
        return SEASON_ORDER.index(cls.season) <= SEASON_ORDER.index(season)

    def modify_raw(self, context):
        stat = context.working_stat
        for field, value in self.EFFECTS:
            setattr(stat, field, getattr(stat, field) + value)


class EliteFood(Consumable):
    """「精鋭以上の対象に与えるダメージ+X%」（`ELITE_DMG`）を持つ料理。"""

    ELITE_DMG = 0.0

    def modify_final(self, context):
        if target_is_elite(context.battle_state):
            context.final_stat.dmg_bonus += self.ELITE_DMG


# ---------------------------------------------------------------- 料理

class SuancaiFishG2(EliteFood):
    """酸菜魚G2: 追加で物理攻撃力+210、精鋭以上の対象に与えるダメージ+10%"""
    name = "suancai_fish_g2"
    display_name = "酸菜魚G2"
    category = FOOD
    EFFECTS = (("atk_flat", 210),)
    ELITE_DMG = 0.10


class SourLambHotpotG2(EliteFood):
    """サワーラム鍋G2: 追加で魔法攻撃力+210、精鋭以上の対象に与えるダメージ+10%"""
    name = "sour_lamb_hotpot_g2"
    display_name = "サワーラム鍋G2"
    category = FOOD
    EFFECTS = (("matk_flat", 210),)
    ELITE_DMG = 0.10


class FriedTsumireG2(Consumable):
    """揚げつみれG2: 追加で物理攻撃力+240"""
    name = "fried_tsumire_g2"
    display_name = "揚げつみれG2"
    category = FOOD
    EFFECTS = (("atk_flat", 240),)


class LambMeatballG2(Consumable):
    """旨うま羊肉団子G2: 追加で魔法攻撃力+240"""
    name = "lamb_meatball_g2"
    display_name = "旨うま羊肉団子G2"
    category = FOOD
    EFFECTS = (("matk_flat", 240),)


# ---------------------------------------------------------------- 薬

class BlazeLizardSprayG3(Consumable):
    """烈炎リザード脊椎のスプレー薬G3: 火属性強度+2000"""
    name = "blaze_lizard_spray_g3"
    display_name = "烈炎リザード脊椎のスプレー薬G3"
    category = POTION
    EFFECTS = (("fire_element_strength", 2000),)


class RadiantMoonEssenceG2(Consumable):
    """煌光ムーンエッセンスG2: 物理ダメージ強化度（物理増強強度）+1000"""
    name = "radiant_moon_essence_g2"
    display_name = "煌光ムーンエッセンスG2"
    category = POTION
    EFFECTS = (("physical_amp_strength", 1000),)


class SpiritMoonEssenceG2(Consumable):
    """霊息ムーンエッセンスG2: 魔法ダメージ強化度（魔法増強強度）+1000"""
    name = "spirit_moon_essence_g2"
    display_name = "霊息ムーンエッセンスG2"
    category = POTION
    EFFECTS = (("magic_amp_strength", 1000),)


# ---------------------------------------------------------------- S4
# 値は入手した資料から。ゲーム内の名前は未確認なので表示名は効果で書いた仮のもの。
# 火属性強度のものは薬（料理の攻撃力と一緒に使える。ゲーム内で確認）

class S4AttackFood335(EliteFood):
    """S4 の料理: 追加で物理攻撃力+335、精鋭以上の対象に与えるダメージ+10%"""
    name = "s4_food_atk_335"
    display_name = "S4 料理（物理攻撃力+335・精鋭+10%）"
    category = FOOD
    season = "s4"
    EFFECTS = (("atk_flat", 335),)
    ELITE_DMG = 0.10


class S4AttackFood280(EliteFood):
    """S4 の料理: 追加で物理攻撃力+280、精鋭以上の対象に与えるダメージ+10%"""
    name = "s4_food_atk_280"
    display_name = "S4 料理（物理攻撃力+280・精鋭+10%）"
    category = FOOD
    season = "s4"
    EFFECTS = (("atk_flat", 280),)
    ELITE_DMG = 0.10


class S4AttackFood220(EliteFood):
    """S4 の料理: 追加で物理攻撃力+220、精鋭以上の対象に与えるダメージ+5%"""
    name = "s4_food_atk_220"
    display_name = "S4 料理（物理攻撃力+220・精鋭+5%）"
    category = FOOD
    season = "s4"
    EFFECTS = (("atk_flat", 220),)
    ELITE_DMG = 0.05


class S4FireStrength3200(Consumable):
    """S4 の薬: 火属性強度+3200"""
    name = "s4_fire_strength_3200"
    display_name = "S4 薬（火属性強度+3200）"
    category = POTION
    season = "s4"
    EFFECTS = (("fire_element_strength", 3200),)


class S4FireStrength2500(Consumable):
    """S4 の薬: 火属性強度+2500"""
    name = "s4_fire_strength_2500"
    display_name = "S4 薬（火属性強度+2500）"
    category = POTION
    season = "s4"
    EFFECTS = (("fire_element_strength", 2500),)


class S4FireStrength1600(Consumable):
    """S4 の薬: 火属性強度+1600"""
    name = "s4_fire_strength_1600"
    display_name = "S4 薬（火属性強度+1600）"
    category = POTION
    season = "s4"
    EFFECTS = (("fire_element_strength", 1600),)


# 値は入手した資料から。精鋭以上へのダメージが付かない物理攻撃力の料理と、物理増強強度の薬。
# 名前は未確認なので表示名は効果で書いた仮のもの

def _s4_food(amount):
    return type(f"S4PlainAttackFood{amount}", (Consumable,), {
        "__doc__": f"S4 の料理: 追加で物理攻撃力+{amount}（名前は仮）",
        "name": f"s4_food_atk_{amount}",
        "display_name": f"S4 料理（物理攻撃力+{amount}）",
        "category": FOOD,
        "season": "s4",
        "EFFECTS": (("atk_flat", amount),),
    })


def _s4_amp_potion(amount):
    return type(f"S4PhysicalAmpPotion{amount}", (Consumable,), {
        "__doc__": f"S4 の薬: 物理ダメージ強化度（物理増強強度）+{amount}（名前は仮）",
        "name": f"s4_potion_physical_amp_{amount}",
        "display_name": f"S4 薬（物理増強強度+{amount}）",
        "category": POTION,
        "season": "s4",
        "EFFECTS": (("physical_amp_strength", amount),),
    })


S4_PLAIN_ATTACK_FOODS = tuple(_s4_food(a) for a in (400, 325, 225))
S4_AMP_POTIONS = tuple(_s4_amp_potion(a) for a in (2000, 1600, 1100))


# 名前で引くための唯一の一覧。料理/薬を足したらここにも足す
CONSUMABLE_REGISTRY = (
    SuancaiFishG2,
    SourLambHotpotG2,
    FriedTsumireG2,
    LambMeatballG2,
    BlazeLizardSprayG3,
    RadiantMoonEssenceG2,
    SpiritMoonEssenceG2,
    S4AttackFood335,
    S4AttackFood280,
    S4AttackFood220,
    S4FireStrength3200,
    S4FireStrength2500,
    S4FireStrength1600,
    *S4_PLAIN_ATTACK_FOODS,
    *S4_AMP_POTIONS,
)


def consumables_of(category, season=None):
    """その種類（料理/薬）の一覧。`season`（シーズンの id）を渡すと、そのシーズンのジョブが使えるもの
    （そのシーズンと過去のシーズンのもの）に絞る。"""
    return tuple(
        c for c in CONSUMABLE_REGISTRY
        if c.category == category and (season is None or c.usable_in(season))
    )


# 効果がそのジョブに効くための条件（`Job` の属性名, 値）。書いていない効果は常に効く
_EFFECT_REQUIREMENTS = {
    "atk_flat": ("damage_type", "physical"),
    "physical_amp_strength": ("damage_type", "physical"),
    "matk_flat": ("damage_type", "magic"),
    "magic_amp_strength": ("damage_type", "magic"),
    "fire_element_strength": ("element", "fire"),
}


def _effective_values(item, job):
    """そのジョブに効く効果だけの `{効果: 値}`（精鋭以上へのダメージは `"@elite"`）。"""
    values = {}
    for field, value in item.EFFECTS:
        requirement = _EFFECT_REQUIREMENTS.get(field)
        if requirement is None or getattr(job, requirement[0]) == requirement[1]:
            values[field] = values.get(field, 0) + value
    elite = getattr(item, "ELITE_DMG", 0)
    if elite:
        values["@elite"] = elite
    return values


def useful_consumables(category, job):
    """最適化の候補: そのジョブが使え、ほかのものに負けていない料理/薬。

    効く効果がすべて別の1つ以下（同じなら一覧の先のもの）のものは除く。効く効果が1つも無いものも除く。
    効果どうしの比べ方は持たない（物理攻撃力+400 と 物理攻撃力+335・精鋭+10% はどちらも残る）。
    """
    items = consumables_of(category, job.season.id)
    values = [_effective_values(item, job) for item in items]

    def dominated(i):
        if not values[i]:
            return True
        for j, other in enumerate(values):
            if j == i:
                continue
            keys = set(values[i]) | set(other)
            if all(other.get(k, 0) >= values[i].get(k, 0) for k in keys) and (
                other != values[i] or j < i
            ):
                return True
        return False

    return tuple(item for i, item in enumerate(items) if not dominated(i))
