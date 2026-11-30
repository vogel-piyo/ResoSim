class SpeedModel:
    """速度（攻撃速度/詠唱速度/リキャスト速度）による時間短縮の計算式。

    式を差し替えたい場合はここ1箇所だけを書き換えればよい。
    依存を持たない単独モジュールに置いてある（TimingCalculator と RecastManager の
    両方が使うため。timing.py に置くと battle_state 経由で循環importになる）。
    """

    @staticmethod
    def rate(speed):
        """単位時間あたりに進む量。速度が2倍なら1秒で2秒分進む。

        RecastManager のように「残り時間を少しずつ消化する」側はこちらを使う
        （速度が途中で変わっても、変わった時点から新しい割合で消化できる）。
        """
        return 1 + max(speed, -0.99)

    @staticmethod
    def apply(base, speed):
        """時間 ÷ (1 + 速度)"""
        if base <= 0:
            return 0.0
        return base / SpeedModel.rate(speed)
