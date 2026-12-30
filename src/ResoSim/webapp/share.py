"""共有の URL（`#c<辞書の番号>=<符号>`）に入れるビルドの圧縮と復元。

符号は「重複と既定値を省いた JSON → 固定の辞書つきの deflate → URL に使える base64」。辞書（`share_dictionary_<番号>.py`）は、
どのビルドにも出てくる名前の並びとアビリティの並びで、**一度公開したら変えない**（1文字でも変えると、それまでの URL を
開けなくなる）。名前が増えて縮みが悪くなったら、新しい番号の辞書を足して `CURRENT` を上げ、古いものも残す。
`slim`/`restore` の形も同じで、変えるなら新しい番号で分ける。辞書に無い名前・項目はそのままの文字で入るので、辞書が古くても値は正しい。

以前の形（`#b=`。辞書なしの deflate）は画面（`static/build.js`）が読む。
"""

import base64
import json
import re
import zlib

from webapp import share_dictionary_1


DICTIONARIES = {1: share_dictionary_1}
CURRENT = 1
CODE_LIMIT = 100_000        # これより長い符号は開かない
JSON_LIMIT = 2_000_000      # 展開した後の大きさの上限

SLOTS = ("weapon", "head", "body", "arms", "legs", "earring", "necklace", "ring", "bracelet_left", "bracelet_right", "charm")
PIECE_KEYS = ("slot", "level", "kind", "sub_stats")
PIECE_DEFAULTS = {
    "rare_stat": None, "gem": None, "gem_grade": None, "series": None, "completeness": 100, "quality": "gold", "mods": [],
}
# 値がこれと同じ項目は書かない。項目そのものが無いビルド（意味が違うことがある）は `MISSING` に名前を書く
DEFAULTS = {
    "oath_level": None, "oath_endurance_all_levels": True, "removed_nodes": [], "consumables": [], "allies": [],
    "rotation": None, "modules": None, "module_links": None, "extra_imprint_circuits": 0, "stat_overrides": [],
    "battle": {}, "skill_ranks": {},
}
MISSING = "-"


def _dump(value, **options):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), **options)


def _same(a, b):
    """JSON として同じか（1 と 1.0・true は別のもの）。"""
    return _dump(a, sort_keys=True) == _dump(b, sort_keys=True)


def _copy(value):
    return json.loads(_dump(value))


# ---- 1つずつの項目 ---------------------------------------------------------

def _slim_abilities(names, orders):
    """`[並びの番号, 取ったノードの印（16進）, 並びに無い名前...]`。"""
    chosen = set(names)
    if not names or list(names) != sorted(chosen):
        return names
    index = max(range(len(orders)), key=lambda i: len(chosen.intersection(orders[i])))
    order = orders[index]
    bits = sum(1 << i for i, name in enumerate(order) if name in chosen)
    return [index, format(bits, "x"), *sorted(chosen.difference(order))]


def _restore_abilities(value, orders):
    if not value or isinstance(value[0], str):
        return value
    index, bits, *extra = value
    bits = int(bits, 16)
    return sorted([name for i, name in enumerate(orders[index]) if bits >> i & 1] + extra)


def _slim_piece(piece):
    if not all(key in piece for key in (*PIECE_KEYS, *PIECE_DEFAULTS)):
        return piece
    rest = {
        key: value for key, value in piece.items()
        if key not in PIECE_KEYS and not (key in PIECE_DEFAULTS and _same(value, PIECE_DEFAULTS[key]))
    }
    return [*(piece[key] for key in PIECE_KEYS), *([rest] if rest else [])]


def _restore_piece(value):
    if isinstance(value, dict):
        return value
    rest = value[4] if len(value) > 4 else {}
    return {**dict(zip(PIECE_KEYS, value)), **_copy(PIECE_DEFAULTS), **rest}


def _module_totals(items):
    totals = {}
    for item in items:
        for name, level in item:
            totals[name] = totals.get(name, 0) + level
    return [[name, level] for name, level in totals.items()]


def _factor_bases(factors):
    return [re.sub(r"_g\d+$", "", name) for name in factors]


def _slim_slots(slots, imprints, factors):
    """因子ごとの映痕を `imprints` の番号で書く。因子の並びどおりなら因子の名前も省く。"""
    free = list(enumerate(imprints))

    def cell(text):
        for position, (index, imprint) in enumerate(free):
            if text is not None and imprint == text:
                del free[position]
                return index
        return text

    bases = _factor_bases(factors)
    if len(set(bases)) == len(bases) and set(bases) == set(slots):
        return [[cell(text) for text in slots[base]] for base in bases]
    return {base: [cell(text) for text in cells] for base, cells in slots.items()}


def _restore_slots(value, imprints, factors):
    rows = value if isinstance(value, dict) else dict(zip(_factor_bases(factors), value))
    return {base: [imprints[c] if isinstance(c, int) else c for c in cells] for base, cells in rows.items()}


# ---- ビルド全体 ------------------------------------------------------------

def slim(spec, orders):
    """画面のビルドの JSON から、重複と既定値を省く（`restore` で元に戻る）。"""
    result = dict(spec)
    missing = [key for key in DEFAULTS if key not in spec]
    items = spec.get("module_items")
    if items is not None:
        result["module_items"] = [[part for core in item for part in core] for item in items]
        if "modules" in spec and _same(spec["modules"], _module_totals(items)):
            del result["modules"]
    if spec.get("imprint_slots") is not None:
        result["imprint_slots"] = _slim_slots(spec["imprint_slots"], spec["imprints"], spec["factors"])
    if "abilities" in spec:
        result["abilities"] = _slim_abilities(spec["abilities"], orders)
    if "equipment" in spec:
        result["equipment"] = [_slim_piece(piece) for piece in spec["equipment"]]
    refinement = spec.get("refinement")
    if isinstance(refinement, dict) and set(refinement) == set(SLOTS):
        result["refinement"] = [refinement[slot] for slot in SLOTS]
    for key, default in DEFAULTS.items():
        # 個体があるときの「モジュールの合計なし」は、書かないと個体の合計と区別できない
        if key in result and _same(result[key], default) and not (key == "modules" and items is not None):
            del result[key]
    if missing:
        result[MISSING] = missing
    return result


def restore(value, orders):
    result = dict(value)
    missing = result.pop(MISSING, [])
    if result.get("module_items") is not None:
        items = [[list(pair) for pair in zip(item[::2], item[1::2])] for item in result["module_items"]]
        result["module_items"] = items
        result.setdefault("modules", _module_totals(items))
    if result.get("imprint_slots") is not None:
        result["imprint_slots"] = _restore_slots(result["imprint_slots"], result["imprints"], result["factors"])
    if "abilities" in result:
        result["abilities"] = _restore_abilities(result["abilities"], orders)
    if "equipment" in result:
        result["equipment"] = [_restore_piece(piece) for piece in result["equipment"]]
    if isinstance(result.get("refinement"), list):
        result["refinement"] = dict(zip(SLOTS, result["refinement"]))
    for key, default in DEFAULTS.items():
        result.setdefault(key, _copy(default))
    for key in missing:
        result.pop(key, None)
    return result


def _slim_or_none(spec, orders):
    """省いた形。元に戻らない形のビルドなら None（そのまま入れる）。"""
    try:
        value = slim(spec, orders)
        return value if _same(restore(_copy(value), orders), spec) else None
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None


def pack(record):
    """保存したビルドのファイルと同じ形 `{name, preset, spec, measured}` → `"<辞書の番号>=<符号>"`。

    計算の記録は版・本数・平均だけを入れる（スキル別の長い小数は縮まない）。
    """
    spec = record.get("spec")
    if not isinstance(spec, dict):
        raise ValueError("ビルドの形が正しくありません")
    table = DICTIONARIES[CURRENT]
    measured = record.get("measured")
    if measured:
        # 比べるときの許容（1e-9）より細かい桁は要らない
        measured = [measured["version"], measured["runs"], float(f"{measured['mean']:.12g}")]
    short = _slim_or_none(spec, table.ABILITIES)
    payload = [record.get("name") or "", record.get("preset"), measured or 0, *([short] if short is not None else [0, spec])]
    packer = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, table.DICTIONARY.encode())
    data = packer.compress(_dump(payload).encode()) + packer.flush()
    return f"{CURRENT}={base64.urlsafe_b64encode(data).decode().rstrip('=')}"


def unpack(text):
    """`pack` の逆。ビルドの中身は確かめない（`builds.open_record` が見る）。"""
    if not isinstance(text, str) or len(text) > CODE_LIMIT:
        raise ValueError("URL が長すぎます")
    match = re.fullmatch(r"(\d{1,4})=([A-Za-z0-9_-]+)", text)
    if not match:
        raise ValueError("URL が途中で切れているか、壊れています")
    table = DICTIONARIES.get(int(match[1]))
    if table is None:
        raise ValueError("この URL は新しい版の ResoSim で作られています。ページを読み込み直してください")
    try:
        code = match[2]
        unpacker = zlib.decompressobj(-15, table.DICTIONARY.encode())
        data = unpacker.decompress(base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)), JSON_LIMIT)
        if not unpacker.eof:
            raise ValueError("途中で切れている")
        name, preset, measured, *rest = json.loads(data)
        spec = restore(rest[0], table.ABILITIES) if len(rest) == 1 else rest[1]
        record = {"name": name, "preset": preset, "spec": spec}
        if measured:
            version, runs, mean = measured
            record["measured"] = {"version": version, "runs": runs, "mean": mean, "skills": {}}
        return record
    except (zlib.error, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        raise ValueError("URL が途中で切れているか、壊れています") from None
