"""手持ちのモジュールの JSON を最小構成に直す（`game_data/modules/inventory.py`）。

    python module_inventory.py <ModulesSaveData.json> <書き出す先.json>

BPSR-ZDPS の書き出し（ModulesSaveData.json）・最小構成・以前の書き出しのどれでも読み、効果の名前とリンクレベルだけを残した
`{"modules": {"<uuid>": "極・HP吸収7 集中・幸運7 集中・会心5", ...}}` を書く（`--ids` なら効果をゲームの id で
`[[id, リンクレベル], ...]`）。読めない個体は除いて知らせる。出力先を省くと標準出力へ。
"""

import json
import sys

from game_data.modules.inventory import minimal_json, named_json, read_inventory


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    ids = "--ids" in argv
    argv = [arg for arg in argv if arg != "--ids"]
    with open(argv[0], encoding="utf-8") as f:
        kept, errors = read_inventory(json.load(f))
    write = minimal_json if ids else named_json
    modules = write(raw for raw, _item in kept)["modules"]
    lines = [f"  {json.dumps(uuid)}: {json.dumps(parts, ensure_ascii=False)}" for uuid, parts in modules.items()]
    text = '{"modules": {\n' + ",\n".join(lines) + "\n}}"
    if len(argv) > 1:
        with open(argv[1], "w", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)
    print(f"{len(kept)} 個を書きました" + (f"（読めない {len(errors)} 個を除きました）" if errors else ""), file=sys.stderr)
    for error in errors[:5]:
        print("  " + error, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
