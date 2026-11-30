import dataclasses
from dataclasses import dataclass

from .ability_node import AbilityNode, FIRST_HALF, SECOND_HALF


@dataclass(frozen=True)
class AbilityPattern:
    """アビリティツリー。

    構造は木ではなく **DAG**（有向非巡回グラフ）で、1つのノードが複数の親を持ちうる
    （ゲーム側で「合流」と呼ばれるもの）。合流は同じ AbilityNode インスタンスを複数の親の
    children に入れることで表すので、ノードの定義は葉から根へ向かって書くことになる。

    ポイント制（1ノード1ポイント）を持つ木は point_limit 以下を設定する。
    設定しなければ（Frost Mage の木）ポイントの検証は行われない。
    """

    id: str

    display_name: str

    roots: tuple[AbilityNode, ...]

    # ポイント上限。None なら上限なし
    point_limit: int | None = None

    # 前半でこの点数を使うと後半が解放される
    second_half_unlock_points: int = 0

    # 木の外にある必須アビリティが前半で消費しているポイント
    # （Twin Striker Crimson の共通アビリティ30pt + 炎舞型1pt のように、
    #   選択の余地が無いので Job.passives に置いたが、ゲーム内ではポイントを使っているもの）
    fixed_first_half_points: int = 0

    def __post_init__(self):
        nodes: dict[str, AbilityNode] = {}
        parents: dict[str, list[AbilityNode]] = {}
        visited: set[int] = set()

        def walk(node: AbilityNode):
            known = nodes.get(node.id)
            if known is None:
                nodes[node.id] = node
                parents[node.id] = []
            elif known is not node:
                # 合流は同じインスタンスを共有して表す。別インスタンスで同じidが出るのは
                # コピペによるid衝突なので、黙って上書きせずに落とす。
                raise ValueError(f"Duplicate ability node id: {node.id}")

            # 合流ノードは複数の経路から辿り着くが、子を辿るのは1度でよい
            if id(node) in visited:
                return
            visited.add(id(node))

            for child in node.children:
                if node.section == SECOND_HALF and child.section == FIRST_HALF:
                    raise ValueError(
                        f"{child.id} is in the first half but hangs off {node.id} "
                        f"in the second half."
                    )
                walk(child)
                parents[child.id].append(node)

        for root in self.roots:
            walk(root)

        object.__setattr__(self, "_nodes", nodes)
        object.__setattr__(
            self, "_parents", {key: tuple(value) for key, value in parents.items()}
        )

    def with_abilities(self, replacements, pattern_id=None, display_name=None):
        """一部のノードのアビリティだけを差し替えた木（シーズン違いの木。構造・ノードid・ポイントは同じ）。

        `replacements` は「元のアビリティの型 → 新しいアビリティのインスタンス」。合流（同じノードを
        複数の親が持つ）は保ったまま作り直す。
        """
        rebuilt: dict[int, AbilityNode] = {}

        def rebuild(node):
            done = rebuilt.get(id(node))
            if done is not None:
                return done
            new = dataclasses.replace(
                node,
                ability=replacements.get(type(node.ability), node.ability),
                children=tuple(rebuild(child) for child in node.children),
            )
            rebuilt[id(node)] = new
            return new

        return dataclasses.replace(
            self,
            id=self.id if pattern_id is None else pattern_id,
            display_name=self.display_name if display_name is None else display_name,
            roots=tuple(rebuild(root) for root in self.roots),
        )

    def find_node(self, node_id: str) -> AbilityNode | None:
        """id でノードを探す（存在しなければ None）"""
        return self._nodes.get(node_id)

    def find_parents(self, node_id: str) -> tuple[AbilityNode, ...]:
        """指定ノードの親ノードを全て返す。ルート（または未発見）なら空タプル。

        合流ノードは複数の親を持ち、そのうち1つでも選択済みなら解禁される
        （CharacterBuilder.ability の前提チェック）。
        """
        return self._parents.get(node_id, ())

    def nodes(self) -> tuple[AbilityNode, ...]:
        """木に含まれる全ノード（合流ノードも1つだけ数える）。"""
        return tuple(self._nodes.values())

    def section_nodes(self, section: str) -> tuple[AbilityNode, ...]:
        return tuple(node for node in self._nodes.values() if node.section == section)
