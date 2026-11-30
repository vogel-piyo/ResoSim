"""浮動小数点の値を左から順に足す。

組み込みの `sum()` は Python 3.12 から浮動小数点の誤差を補正して足す（Neumaier の方法）ので、
3つ以上の値を足すと 3.11 までと最後の1桁が変わる。ダメージの計算でそれを使うと、同じビルド・同じ seed でも
Python の版で合計が変わり、Rust の戦闘（左から順に足す）ともビット単位で合わなくなる。
戦闘の中で浮動小数点を足すところはこれを使う（整数の個数を数えるところは `sum()` のままでよい）。
"""


def plain_sum(values):
    total = 0
    for value in values:
        total += value
    return total
