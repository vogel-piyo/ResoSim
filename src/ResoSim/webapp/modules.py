"""モジュールの手持ち（ゲームから書き出した JSON）と、価値表のジョブの結果の読み出し。

手持ちは `results/gui_modules/inventory.json` に1つだけ置く（読み込んだ JSON——BPSR-ZDPS の書き出し・最小構成・
以前の書き出し——のうち、効果の id が分かる個体だけを最小構成で。`module_values.py --inventory` がそのまま読める）。
"""

import json
from pathlib import Path

from webapp.paths import read_text_retrying, write_text_atomic


class InventoryStore:

    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / "inventory.json"

    def load(self):
        """`{"count", "items": [{"label", "cores", "quality"}], "skipped"}`（無ければ count 0）。"""
        from game_data.modules.inventory import read_inventory

        if not self.path.is_file():
            return {"count": 0, "items": [], "skipped": 0}
        data = json.loads(read_text_retrying(self.path))
        items = [item for _raw, item in read_inventory(data)[0]]
        return {
            "count": len(items),
            "items": [
                {"label": i.label, "quality": i.quality, "cores": [list(c) for c in i.cores]} for i in items
            ],
            "skipped": data.get("skipped", 0),
        }

    def save(self, text):
        """BPSR-ZDPS の書き出し・最小構成・以前の書き出しのどれかを確かめ、読める個体だけを最小構成で保存する。"""
        from game_data.modules.inventory import minimal_json, read_inventory

        try:
            data = json.loads(text)
        except ValueError:
            raise ValueError("JSON として読めません") from None
        kept, errors = read_inventory(data)   # 形が分からなければ ValueError
        if not kept:
            raise ValueError("読める個体がありませんでした" + (f"（{errors[0]}）" if errors else ""))
        self.root.mkdir(parents=True, exist_ok=True)
        data = minimal_json(raw for raw, _item in kept)
        data["skipped"] = len(errors)
        write_text_atomic(self.path, json.dumps(data, ensure_ascii=False))
        result = self.load()
        result["errors"] = errors[:5]
        return result

    def delete(self):
        if self.path.is_file():
            self.path.unlink()

    def exists(self):
        return self.path.is_file()
