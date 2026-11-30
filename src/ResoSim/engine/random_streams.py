import random


class RandomStreams:
    """用途ごとに独立した乱数の流れ（1回のシミュレーションぶん）。

    乱数を1本の流れから順に引くと、ビルドが少し違うだけで（ヒットが1回増える、発動効果が
    1回多く出る）それ以降の**すべての**判定に別の乱数が当たり、seed を揃えても別の経過に
    なってしまう。候補どうしの差を測る最適化では、その分だけ差のばらつきが大きくなる。

    そこで乱数を用途（会心ならスキルごと）の流れに分け、各流れは `seed` と用途の名前だけで
    決まるようにする。「そのスキルの n 回目の会心判定」には、ほかで何が起きていても
    同じ乱数が当たる。1本ごとの結果は乱択のまま偏りが無く、seed を揃えた比較だけが
    よく揃うようになる（共通乱数法）。

    流れの名前は文字列で、`random.Random(str)` は文字列を SHA-512 で種にするので、
    プロセスをまたいでも（`PYTHONHASHSEED` に依らず）同じ乱数になる。
    """

    def __init__(self, seed=None):
        # seed なしは「毎回違う実行」。流れの種の元だけを OS の乱数で決める
        self.seed = seed if seed is not None else random.SystemRandom().getrandbits(64)
        self._streams = {}

    def stream(self, key):
        """用途 `key`（文字列）の乱数源。初めて引いたときに作る。"""
        rng = self._streams.get(key)
        if rng is None:
            rng = self._streams[key] = random.Random(f"{self.seed}/{key}")
        return rng
