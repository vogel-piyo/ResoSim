"""コンテンツ（スキル/モジュール/因子）を名前・クラス・インスタンスのどれからでも解決する。

ID（文字列）指定を主とするが、クラス/インスタンス渡しも受け続ける。
テストでその場で作るスキルのように、どのジョブの候補一覧にも載らない
アドホックなクラスは名前では引けないため。
"""


def resolve(spec, candidates, kind, *args, **kwargs):
    """spec を Modifier のインスタンスに解決する。

    - str      … candidates（クラスの列）から name で引いてインスタンス化する
    - type     … そのままインスタンス化する
    - instance … そのまま返す

    `args`/`kwargs` はインスタンス化するときだけコンストラクタへ渡される
    （モジュールのリンクレベル。インスタンスを渡した場合はそれが持っている値が使われる）。

    名前が見つからない場合は、有効な名前一覧を含む ValueError を送出する。
    """
    if isinstance(spec, str):
        for candidate in candidates:
            if candidate.name == spec:
                return candidate(*args, **kwargs)
        raise ValueError(
            f"Unknown {kind}: {spec!r}. available: {available_names(candidates)}"
        )

    if isinstance(spec, type):
        return spec(*args, **kwargs)

    return spec


def available_names(candidates):
    """候補クラス列から、指定可能な名前の一覧を返す（エラーメッセージ用）。"""
    return sorted(c.name for c in candidates if c.name is not None)
