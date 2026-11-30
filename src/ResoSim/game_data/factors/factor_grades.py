"""因子のグレード（G5/G7/G10）ごとのクラスを作るファクタ。

因子は「効果の形は同じで数値だけがグレードで変わる」ものばかりなので、効果の実装は
基底クラス1つに書き、**数値だけを持つサブクラス**をここで生成する。生成されたクラスが
`name`（`polarity_x2_g7` のような一意なID）を持ち、`FACTOR_REGISTRY` に載る側になる。

基底クラス自身は `Modifier.name` の既定（None）のままにしておくこと——`name is None` は
「IDで引く対象ではない」印なので、基底がレジストリに紛れ込まない。
"""


def factor_grades(base, **by_grade):
    """`base` から `by_grade` のキー（"g5"/"g7"/"g10"）ごとのサブクラスを作って返す。

        POLARITY_X2 = factor_grades(
            PolarityX2,
            g5=dict(FLAT=70, PERCENT=0.0122),
            ...
        )

    値はクラス属性として渡されるので、効果側は `self.FLAT` のように読むだけでよい
    （基底クラスに既定値を書いておくと、何を受け取るのかがその場で分かる）。
    """
    if not getattr(base, "BASE_NAME", None):
        raise ValueError(f"{base.__name__} に BASE_NAME が無い")

    made = []
    for grade, values in by_grade.items():
        made.append(type(
            f"{base.__name__}{grade.upper()}",
            (base,),
            {"name": f"{base.BASE_NAME}_{grade}", **values},
        ))
    return tuple(made)
