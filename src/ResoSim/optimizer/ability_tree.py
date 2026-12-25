"""アビリティツリーの選択を組み立てる道具（最適化用）。

炎舞の木は59ノードから39を選ぶ DAG で、そのまま組み合わせを探すには広すぎる。ただし
ノードの半分は「耐久力+30／筋力+10／火属性攻撃力+5」の数値ノード（`StatNodeAbility`）で、
ほとんどは名前付きのアビリティへ降りるための通り道にすぎない。そこで最適化は
**名前付きのアビリティの集合**を動かし、ノードの集合はそこから決める（`complete`）:

1. 名前付きのノードすべてへ、選んだノードからの最短の道をつなぐ（有向シュタイナー木の
   貪欲法。近いものから順につなぐ）
2. 名前付きでも道でもないノードを外せるだけ外す
3. 余ったポイントを数値ノードで埋める（ステータスの重みで点数が高いものから。後半の
   解放条件に足りなければ前半から先に埋める）
4. 選んだ数値ノードを、点数の高い選んでいない数値ノードと1つずつ入れ替える（組めるものだけ）。
   同じ長さの道が2つある合流（炎舞会心の親の 筋力3-1／耐久力3-2）は、1でつなぐ順番で道が
   決まってしまうので、ここで点数の高い道へ乗り換える
"""

from game_data.abilities.stat_node import StatNodeAbility
from game_data.ability_patterns.ability_node import FIRST_HALF, SECOND_HALF


class AbilityTree:

    def __init__(self, pattern):
        self.pattern = pattern
        self.nodes = {node.id: node for node in pattern.nodes()}
        self.parents = {
            node_id: tuple(p.id for p in pattern.find_parents(node_id))
            for node_id in self.nodes
        }
        fixed = pattern.fixed_first_half_points
        self.budget = (
            pattern.point_limit - fixed if pattern.point_limit is not None
            else len(self.nodes)
        )
        self.unlock = max(0, pattern.second_half_unlock_points - fixed)
        # ノードの集合をビットで表したもの（最適化が何百万回も確かめるので、集合の演算より速く）
        self._bit = {node_id: 1 << i for i, node_id in enumerate(self.nodes)}
        self._parent_mask = {n: self._mask(parents) for n, parents in self.parents.items()}
        self._first_mask = self._mask(n for n in self.nodes if self.section(n) == FIRST_HALF)
        self._ancestor_mask = {}
        for node_id in self.nodes:
            seen, stack = {node_id}, [node_id]
            while stack:
                for parent in self.parents[stack.pop()]:
                    if parent not in seen:
                        seen.add(parent)
                        stack.append(parent)
            self._ancestor_mask[node_id] = self._mask(seen)
        self._paths = {}

    def _mask(self, node_ids):
        return sum(self._bit[n] for n in node_ids)

    # ----------------------------------------------------------------
    def is_named(self, node_id):
        return not isinstance(self.nodes[node_id].ability, StatNodeAbility)

    def named(self, selected):
        return frozenset(n for n in selected if self.is_named(n))

    def named_nodes(self):
        return tuple(sorted(n for n in self.nodes if self.is_named(n)))

    def section(self, node_id):
        return self.nodes[node_id].section

    def _first_count(self, selected):
        return sum(1 for n in selected if self.section(n) == FIRST_HALF)

    def _reachable(self, node_id, selected):
        parents = self.parents[node_id]
        return not parents or any(p in selected for p in parents)

    def is_valid(self, selected):
        """`CharacterBuilder.ability` が受け付ける選択か（ポイント・解放条件・親）。"""
        if len(selected) > self.budget:
            return False
        return self._is_valid(selected, self._mask(selected))

    def _is_valid(self, selected, mask):
        """`is_valid` の、ポイントの上限を除いた分（`mask` は `selected` のビット）。"""
        parent_mask = self._parent_mask
        for n in selected:
            parents = parent_mask[n]
            if parents and not parents & mask:
                return False
        # 親をたどると必ず根に着く（DAG なので「どれも選ばれた親を持つ」で十分）
        has_second = mask & ~self._first_mask
        return not has_second or (mask & self._first_mask).bit_count() >= self.unlock

    def addable(self, selected):
        """今の選択に1つ足せるノード。"""
        second_open = self._first_count(selected) >= self.unlock
        return [
            n for n in self.nodes
            if n not in selected
            and self._reachable(n, selected)
            and (self.section(n) == FIRST_HALF or second_open)
        ]

    def dependents(self, node_id):
        """node_id を通らないと根から辿り着けないノード（node_id 自身は含まない）。"""
        reachable = set()
        stack = [n for n, parents in self.parents.items() if not parents and n != node_id]
        while stack:
            current = stack.pop()
            if current in reachable:
                continue
            reachable.add(current)
            stack.extend(
                c.id for c in self.nodes[current].children
                if c.id != node_id and c.id not in reachable
            )
        return frozenset(n for n in self.nodes if n not in reachable and n != node_id)

    def descendants(self, node_id):
        """node_id から子を辿って行けるノードすべて（node_id 自身は含まない）。"""
        found = set()
        stack = [c.id for c in self.nodes[node_id].children]
        while stack:
            current = stack.pop()
            if current not in found:
                found.add(current)
                stack.extend(c.id for c in self.nodes[current].children)
        return frozenset(found)

    # ----------------------------------------------------------------
    def _path(self, target, selected, forbidden=frozenset()):
        """target を選ぶために足すノード（target 自身を含む）の最短の列。無ければ None。"""
        # 道は target とその先祖のうちどれを選んでいるかだけで決まるので、覚えておく
        relevant = self._ancestor_mask[target]
        key = (target, self._mask(selected) & relevant, self._mask(forbidden) & relevant)
        if key not in self._paths:
            if len(self._paths) > 200_000:
                self._paths.clear()
            self._paths[key] = self._find_path(target, selected, forbidden)
        return self._paths[key]

    def _find_path(self, target, selected, forbidden):
        if target in selected:
            return []
        queue = [(target, [target])]
        seen = {target}
        while queue:
            next_queue = []
            for node_id, path in queue:
                if self._reachable(node_id, selected):
                    return path
                for parent in self.parents[node_id]:
                    if parent not in seen and parent not in forbidden:
                        seen.add(parent)
                        next_queue.append((parent, path + [parent]))
            queue = next_queue
        return None

    def _prune(self, selected, keep):
        """`keep` のほかに外せるノードを外す（`selected` はどのノードも選んだ親を持つこと）。"""
        selected = set(selected)
        changed = True
        while changed:
            changed = False
            for node_id in sorted(selected - keep):
                trial = selected - {node_id}
                # 外して道が切れうるのは、その子だけ
                if all(self._reachable(c.id, trial) for c in self.nodes[node_id].children if c.id in trial):
                    selected = trial
                    changed = True
        return selected

    def _fill(self, selected, value, first_half_only=False, forbidden=frozenset()):
        """一番点数の高い足せるノードを1つ足す（子の点数も半分だけ見る）。"""
        candidates = [
            n for n in self.addable(selected)
            if (not first_half_only or self.section(n) == FIRST_HALF)
            and n not in forbidden
        ]
        if not candidates:
            return False

        def score(node_id):
            own = value(node_id)
            children = [
                value(c.id) for c in self.nodes[node_id].children
                if c.id not in selected
            ]
            return (
                not self.is_named(node_id),       # 名前付きは最後の手段
                own + 0.5 * max(children, default=0.0),
                node_id,
            )

        selected.add(max(candidates, key=score))
        return True

    def without(self, named, node_id, value):
        """名前付きノードの集合 `named` から `node_id` を外し、**道にも使わずに**組み直す。

        戻り値は `(一緒に外した名前付きノードの集合, ノードの集合)`（組めなければノードの集合は None）。
        `node_id` を通らないと辿り着けない名前付きノードは一緒に外す。別の道はあるのにポイントが
        足りなければ、`node_id` の下にあるものを全部外す。

        `complete(named - {node_id})` と違い、`node_id` が別の名前付きノードへの通り道でも外れ、
        道は同じ長さの別の系統へ替わる（その道の名前付きノードは通り道として入る）。名前付きの集合を
        1つ変える手では、同じ道に名前付きの死にノードが2つ並ぶと抜けられない——片方を外しても
        もう片方が同じ道を要り、道を替えるには2つとも外す必要がある。
        """
        named = frozenset(named) - {node_id}
        forbidden = {node_id}
        lost = frozenset()
        nodes = self.complete(named, value, forbidden)
        if nodes is None:
            lost = named & self.dependents(node_id)
            nodes = self.complete(named - lost, value, forbidden)
        if nodes is None:
            lost = named & self.descendants(node_id)
            nodes = self.complete(named - lost, value, forbidden)
        return lost, nodes

    def complete(self, named, value, forbidden=frozenset()):
        """名前付きノードの集合から、ポイントを使い切ったノードの集合を作る。

        `value(node_id)` は数値ノードの点数（名前付きには呼ばれても 0 でよい）。
        `forbidden` のノードは道にも埋め草にも使わない（ランキングで「それを外したとき」を
        測るため。合流ノードは別の道を通らせる）。収まらない・辿り着けなければ None。
        """
        named = frozenset(named)
        forbidden = frozenset(forbidden)
        if named & forbidden:
            return None
        selected = set()
        pending = set(named)
        while pending:
            paths = {t: self._path(t, selected, forbidden) for t in pending}
            if any(path is None for path in paths.values()):
                return None
            target = min(pending, key=lambda t: (len(paths[t]), t))
            selected.update(paths[target])
            pending = {t for t in pending if t not in selected}
        selected = self._prune(selected, named)
        if len(selected) > self.budget:
            return None

        has_second = any(self.section(n) == SECOND_HALF for n in selected)
        while has_second and self._first_count(selected) < self.unlock:
            if len(selected) >= self.budget or not self._fill(
                selected, value, first_half_only=True, forbidden=forbidden,
            ):
                return None
        while len(selected) < self.budget and self._fill(selected, value, forbidden=forbidden):
            pass
        if not self.is_valid(selected):
            return None
        return frozenset(self._swap_stat_nodes(selected, value, forbidden))

    def _swap_stat_nodes(self, selected, value, forbidden=frozenset()):
        """選んだ数値ノード1つを選んでいない数値ノード1つと入れ替えて点数が上がる限り入れ替える。

        道をつなぐ段は「その時点で選んである所からの最短の道」を取るので、同じ長さの道が2つある
        合流では、つなぐ順番（道の長さと名前）で道が決まり、点数を見ない。`_prune` は外すだけ、
        `_fill` は余ったポイントを埋めるだけなので、ここで乗り換える。入れ替えは組める選択
        （`is_valid`）だけで、名前付きのノードと `forbidden` は動かさない。
        """
        selected = set(selected)
        values = {n: value(n) for n in sorted(self.nodes) if not self.is_named(n)}
        while True:
            best = None
            mask = self._mask(selected)
            free = [n for n in values if n not in selected and n not in forbidden]
            for out in sorted(selected):
                if out not in values:
                    continue
                trial = selected - {out}
                for into in free:
                    gain = values[into] - values[out]
                    if gain <= 1e-12 or (best is not None and gain <= best[0]):
                        continue
                    if self._is_valid(trial | {into}, mask - self._bit[out] + self._bit[into]):
                        best = (gain, out, into)
            if best is None:
                return selected
            selected.remove(best[1])
            selected.add(best[2])
