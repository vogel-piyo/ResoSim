from dataclasses import dataclass

from game_data.character_stat import CharacterStat
from game_data.equipment.equipment_set import EquipmentSet
from game_data.skills.skill import Skill
from game_data.stat_conversion import StatConversion
from model.modifier import Modifier
from game_data.jobs.job import Job

@dataclass
class Character:
    """戦闘開始時の固定データ（変更しない！）。装備、モジュール、因子等すべて含む。"""
    job: Job

    stat: CharacterStat
    stat_conversion: StatConversion
    
    factor_capacities: dict[str, int]
    factor_modifiers: tuple[Modifier, ...]
    factors: tuple[Modifier, ...]

    skills: list[Skill] = None
    abilities: list[Modifier] = None
    modules: list[Modifier] = None

    # 装備の内訳（参照・レポート用）。装備由来の**ステータス**はビルド時に stat へ
    # 畳み込まれているので、gather_modifiers はこれを見ない。
    equipment: EquipmentSet = None

    # 装備のセット効果（「スキルXのダメージ+Y%」のような条件付きの効果）。
    # 数値の集約と違って足し算に畳み込めないので Modifier として持ち、
    # gather_modifiers が拾う。何部位揃っているかはビルド時に確定するので、
    # CharacterBuilder.build が EquipmentSet.set_modifiers() を1度だけ評価する。
    equipment_modifiers: tuple[Modifier, ...] = ()

    # 映痕（S4。game_data/imprints/）。幻影因子の回路に着けたもの。常時効果として gather_modifiers が拾う
    imprints: tuple[Modifier, ...] = ()

    # 料理と薬（それぞれ最大1つ。game_data/consumables.py）。常時効果として gather_modifiers が拾う
    consumables: tuple[Modifier, ...] = ()

    # 味方（パーティメンバー）から受けるバフ（game_data/allies.py）。自分では選べない戦闘の条件
    allies: tuple[Modifier, ...] = ()

    def skill(self, name):
        """装備済みスキルを名前で引く（ローテーションの文字列指定の解決先）。

        使用するのは「装備しているそのインスタンス」でなければならない。別インスタンスを
        渡すと gather_modifiers が装備リストとは別のオブジェクトを積むことになる。
        """
        for skill in self.skills or ():
            if skill.name == name:
                return skill

        raise ValueError(
            f"{name!r} is not equipped. "
            f"equipped: {sorted(s.name for s in (self.skills or ()) if s.name)}"
        )

    def modifiers(self):

        modifiers = []

        modifiers.extend(
            self.factor_modifiers
        )

        modifiers.extend(
            self.factors
        )

        return tuple(modifiers)