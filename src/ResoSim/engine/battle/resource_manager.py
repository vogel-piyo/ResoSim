from engine.battle.resource import Resource


class ResourceManager:
    """リソース管理クラス"""

    def __init__(self):
        self._resources = {}

    def add(self, name, maximum, initial=None):
        """リソース追加。

        ResourceDefinition ではなく解決済みの数値を受け取る（HP のように
        上限がステータスから決まるものがあるため、解決は呼び出し側の責任）。
        initial が None なら満タンで始まる。
        """
        current = maximum if initial is None else initial
        self._resources[name] = Resource(
            name=name,
            current=current,
            maximum=maximum,
        )

    def get(self, name):
        """リソース取得"""
        return self._resources[name]

    def consume(self, name, value):
        """リソース消費"""
        resource = self.get(name)

        if resource.current < value:
            return False
        
        resource.current -= value
        return True

    def gain(self, name, value):
        """リソース回復"""
        resource = self.get(name)
        resource.current = min(
            resource.maximum,
            resource.current + value,
        )

    def snapshot(self):
        """デバッグ表示用に「名前→現在値」を返す。"""
        return {
            name: resource.current
            for name, resource in self._resources.items()
        }

    def can_pay(self, costs):
        """コスト（ResourceCost の列）を全て払えるか。

        実際の支払いは Simulator.spend_resource を通す（デバッグログと集計を
        そこに一本化しているため）。
        """
        return all(
            self.get(cost.resource).current >= cost.amount
            for cost in costs
        )