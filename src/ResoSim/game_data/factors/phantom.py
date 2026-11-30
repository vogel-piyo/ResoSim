"""S4 の幻影因子の共通部品。

幻影因子は因子本体の効果と「因子回路」（映痕を着ける枠）を持つ。グレード（G1〜G3）で変わるのは
**回路の数だけ**（本体の効果は同じ。G4以上は未確認）なので、S3 と同じく
`factor_grades` で数値だけのサブクラスを作り、回路の数（`CIRCUITS`）を持たせる。

回路の種類のゲームの名前は ステータスタイプ（コードでは属性映痕・`ATTRIBUTE`）と クラスタイプ（クラス映痕・`CLASS`）。

グレードごとの回路の数は  に書いてある。
"""

from game_data.factors.factor import Factor
from game_data.factors.factor_grades import factor_grades


PHANTOM_GRADES = dict(
    g1=dict(CIRCUITS=(1, 1, 0)),
    g2=dict(CIRCUITS=(1, 1, 1)),
    g3=dict(CIRCUITS=(2, 2, 0)),
)


class PhantomFactor(Factor):
    """幻影因子の基底。`CIRCUITS` は (ステータスタイプのみ, クラスタイプのみ, ステータス/クラスタイプ) の数。"""

    CIRCUITS = (0, 0, 0)


def phantom_grades(base):
    return factor_grades(base, **PHANTOM_GRADES)
