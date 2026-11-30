from enum import Enum


class EquipmentSlot(Enum):
    """装備部位。値は ID 文字列（シナリオから文字列で指定できるようにするため）。

    腕輪は左右で別部位（同じ装備を2つ着けられる）なので、別のメンバーにしてある。
    """

    WEAPON = "weapon"
    HEAD = "head"
    BODY = "body"
    ARMS = "arms"
    LEGS = "legs"
    EARRING = "earring"
    NECKLACE = "necklace"
    RING = "ring"
    BRACELET_LEFT = "bracelet_left"
    BRACELET_RIGHT = "bracelet_right"
    CHARM = "charm"

    @classmethod
    def coerce(cls, spec):
        """str / EquipmentSlot のどちらでも受け取る。"""
        if isinstance(spec, cls):
            return spec
        try:
            return cls(spec)
        except ValueError:
            raise ValueError(
                f"Unknown equipment slot: {spec!r}. "
                f"available: {sorted(s.value for s in cls)}"
            ) from None

    @property
    def display_name(self):
        return SLOT_DISPLAY_NAMES[self]


SLOT_DISPLAY_NAMES = {
    EquipmentSlot.WEAPON: "武器",
    EquipmentSlot.HEAD: "頭部",
    EquipmentSlot.BODY: "胴部",
    EquipmentSlot.ARMS: "腕部",
    EquipmentSlot.LEGS: "脚部",
    EquipmentSlot.EARRING: "耳飾り",
    EquipmentSlot.NECKLACE: "首飾り",
    EquipmentSlot.RING: "指輪",
    EquipmentSlot.BRACELET_LEFT: "腕輪-左",
    EquipmentSlot.BRACELET_RIGHT: "腕輪-右",
    EquipmentSlot.CHARM: "護符",
}

# 表示順（フル装備＝この11部位）
EQUIPMENT_SLOTS = tuple(SLOT_DISPLAY_NAMES)

# 防具部位（武器以外）。武器だけが攻撃力を持ち、他は防御力を持つ。
ARMOR_SLOTS = tuple(s for s in EQUIPMENT_SLOTS if s is not EquipmentSlot.WEAPON)
