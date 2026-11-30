from dataclasses import dataclass
from itertools import product

from .factor_branch import FactorBranch
from .factor_node import FactorNode


@dataclass(frozen=True)
class FactorPattern:

    id: str

    display_name: str

    branches: tuple[FactorBranch, ...]

    nodes: tuple[FactorNode, ...] = ()

    @property
    def leveled(self):
        """心相晶のレベルで解放されるパターンか（S4 の祈願心相晶）。

        こういうパターンでは分岐を選ばずに先へ進める（選択に None を書ける）。
        """
        return any(item.unlock_level for item in (*self.branches, *self.nodes))

    def unlocked(self, item, level, removed=()):
        """ノード・分岐がそのレベルで解放されているか（level が None ならすべて解放）。

        `removed` は外したノードの印（`FactorNode.removable`）。外した親ノード（`gates`）より後の段は進めない。
        """
        level = self.reach_level(level, removed)
        return level is None or item.unlock_level <= level

    @property
    def removable(self):
        """外せるノードの印（`FactorNode.removable`）の並び。"""
        return tuple(node.removable for node in self.nodes if node.removable is not None)

    def check_removed(self, removed):
        """外すノードの印を確かめて tuple で返す。外せない印なら ValueError。"""
        removed = tuple(removed)
        unknown = [key for key in removed if key not in self.removable]
        if unknown:
            raise ValueError(f"外せないノード: {unknown}（外せるのは {list(self.removable)}）")
        return removed

    def reach_level(self, level, removed=()):
        """外した親ノードで先へ進めなくなる分を含めた、解放の上限のレベル（None なら上限なし）。"""
        for node in self.nodes:
            if node.gates and node.removable in removed:
                cap = node.unlock_level - 1
                level = cap if level is None else min(level, cap)
        return level

    def check_selections(self, selections, level=None, removed=()):
        """選択が組めるか（数・番号・解放）を確かめる。組めなければ ValueError。

        None は「分岐を選ばない」（レベルで解放されるパターンでだけ書ける）。解放されていない分岐は
        None でなければならない。
        """
        selections = tuple(selections)
        if len(selections) != len(self.branches):
            raise ValueError(
                f"Invalid number of selections: {len(selections)} (branches: {len(self.branches)})."
            )
        for branch, choice in zip(self.branches, selections):
            if choice is None:
                if not self.leveled:
                    raise ValueError(f"{branch.display_name} を選んでください（この心相儀では分岐を飛ばせません）")
                continue
            branch.option(choice)
            if not self.unlocked(branch, level, removed):
                if self.unlocked(branch, level):
                    raise ValueError(f"{branch.display_name} は外したノードより先なので選べません")
                raise ValueError(
                    f"{branch.display_name} は心相晶 Lv{branch.unlock_level} で解放されます（今は Lv{level}）"
                )

    def active_nodes(self, selections, level=None, removed=()):
        """効くノード（選んだ分岐の選択肢＋固定のノード）。`check_selections` を通すこと。

        固定のノードは解放されていれば効く（固定の効果ノード——精錬——は選ばないと先へ進めないが、
        選ばない理由が無いので、外さなければ選んだものとする）。`requires` のあるノード（最終ノード）は、その分岐を
        選んだときだけ効く。`removed` に印のあるノード（`FactorNode.removable`）は効かず、外した親ノードより後の段は
        解放されていないものとして扱う（`reach_level`）。空なら従来どおり。
        """
        removed = self.check_removed(removed)
        self.check_selections(selections, level, removed)
        level = self.reach_level(level, removed)
        chosen = {}
        nodes = []
        for branch, choice in zip(self.branches, selections):
            chosen[branch.id] = choice
            if choice is not None:
                nodes.append(branch.option(choice))
        for node in self.nodes:
            if not self.unlocked(node, level) or node.removable in removed:
                continue
            if node.requires is not None and chosen.get(node.requires, 0) is None:
                continue
            nodes.append(node)
        return nodes

    def selection_space(self, level=None, removed=()):
        """分岐の選択の全組（`FactorBuild.selections` の形。分岐ごとの選択肢の数は `FactorBranch.options`）。

        解放されていない分岐は None だけ。解放されている分岐を選ばない組は入れない（選ばない方が良くなる
        分岐は無いので、探索を増やすだけになる）。level が None なら従来どおり。外した親ノード（`removed`）より後の分岐も None だけ。
        """
        level = self.reach_level(level, self.check_removed(removed))
        return product(*(
            range(len(branch.options)) if self.unlocked(branch, level) else (None,)
            for branch in self.branches
        ))


    def find_node(self, node_id: str) -> FactorNode | None:

        for root in self.roots:
            node = self._find(root, node_id)

            if node is not None:
                return node

        return None

    def _find(self, node, node_id):

        if node.id == node_id:
            return node

        for child in node.children:

            result = self._find(child, node_id)

            if result is not None:
                return result

        return None
