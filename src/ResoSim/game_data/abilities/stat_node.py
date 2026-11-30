from game_data.abilities.ability import Ability


class StatNodeAbility(Ability):
    """ステータスを一定量だけ上げるだけのアビリティノード。

    アビリティツリーには「耐久力+30」「筋力+10」のような数値だけのノードが大量にあるので、
    1ノード1クラスではなく WorkingStat のフィールド名と量を持つ1クラスで表す。
    name はノードidと同じものをインスタンスごとに与える（一意な name の規約）。

    持つのは不変の設定値だけなので、モジュールレベルの共有インスタンスにしてよい。
    """

    def __init__(self, name: str, field: str, amount: float):
        self.name = name
        self.field = field
        self.amount = amount

    constant_raw = True

    def modify_raw(self, context):
        stat = context.working_stat
        setattr(stat, self.field, getattr(stat, self.field) + self.amount)
