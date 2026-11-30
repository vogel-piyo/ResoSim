"""バトルイマジンの一覧（名前で引くための唯一の一覧）と、レア度での絞り込み。

装備の候補（`Job.available_skills` とイマジン枠 `SkillSlot("imagine")`）はこの一覧をそのまま使う。
イマジンはジョブに紐づかない（攻撃の種別や「現在の型のメインステータス」はジョブ側で決まる）。

凸は名前に含めず、`"muku_boss:3"` のように `:凸` を付けた文字列でも指定できる
（`CharacterBuilder.skill` と最適化の `BuildSpec.skills` が受ける。`split_refine`）。
"""

from game_data.imagines.gold import GOLD_IMAGINES
from game_data.imagines.imagine import RARITIES
from game_data.imagines.new_s4 import S4_NEW_IMAGINES
from game_data.imagines.purple import PURPLE_IMAGINES


# S1〜S3 のイマジン（金・紫）と、S4 で増えた14種
IMAGINE_REGISTRY = GOLD_IMAGINES + PURPLE_IMAGINES + S4_NEW_IMAGINES


def imagines_of(rarities=None):
    """レア度で絞ったイマジン（クラスの並び）。`rarities` は1つの値か並び、None なら全部。"""
    if rarities is None:
        return IMAGINE_REGISTRY
    if isinstance(rarities, str):
        rarities = (rarities,)
    unknown = set(rarities) - set(RARITIES)
    if unknown:
        raise ValueError(f"Unknown rarity: {sorted(unknown)}. available: {RARITIES}")
    return tuple(imagine for imagine in IMAGINE_REGISTRY if imagine.rarity in rarities)


def imagine_names(rarities=None):
    return tuple(imagine.name for imagine in imagines_of(rarities))


def split_refine(spec):
    """`"muku_boss:3"` → `("muku_boss", 3)`、`"muku_boss"` → `("muku_boss", None)`。"""
    if isinstance(spec, str) and ":" in spec:
        name, refine = spec.split(":", 1)
        return name, int(refine)
    return spec, None


def imagine_name(spec):
    """凸の付いた指定からイマジンの名前だけを取る。"""
    return split_refine(spec)[0]


def find_imagine(name, registry=IMAGINE_REGISTRY):
    """名前でイマジンを引く（`registry` は一覧。既定は全部）。"""
    for imagine in registry:
        if imagine.name == name:
            return imagine
    return None
