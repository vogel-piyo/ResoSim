"""モジュールの価値表のエントリーポイント（中身は `optimizer/module_values.py`）。

    cd src/ResoSim
    python module_values.py                                        # プリセットの一覧
    python module_values.py s4_twin_striker_crimson_320_3min          # 2つの状況それぞれの価値表（64本）
    python module_values.py s4_twin_striker_crimson_320_3min --runs 16   # 本数を減らした動作確認
    python module_values.py s4_twin_striker_crimson_320_3min --conditions real   # 実戦だけ
    python module_values.py s4_twin_striker_crimson_320_3min --adaptability 0.3  # 実戦の極・適応力の稼働率
    python module_values.py s4_twin_striker_crimson_320_3min --dummy-hp-wave 1 --dummy-adaptability 0
                                                     # かかしで極・HP変動が常時発動し、極・適応力は付かないとき
    python module_values.py s4_twin_striker_crimson_320_3min --out results/module_values.txt
    python module_values.py s4_twin_striker_crimson_320_3min --cores crit_focus,strength_boost
    python module_values.py s4_twin_striker_crimson_320_3min --allies verdant_oracle_forest
    python module_values.py s4_twin_striker_crimson_320_3min --start ../../results/best.pkl   # 保存した最適解を基準にする
    python module_values.py s4_twin_striker_crimson_320_3min --inventory <手持ちのモジュール.json>
                                                     # 価値表＋手持ちから5個を選ぶ（状況ごと。5分ほど）
    python module_values.py s4_twin_striker_crimson_320_3min --current current.json --json values.json
                                                     # 今の一式を JSON で渡す・結果を JSON にも書く（GUI 用）

`--current` は今の一式（`[[[効果, リンク], ...], ...]` の JSON。無ければテンプレートの `module_items`）。
渡すと基準のビルドのモジュールもその合計にする。`--json` は価値表と手持ちから選んだ結果の JSON（GUI が読む）。

基準のビルドはプリセットの出発点（`optimizer/presets.py`）で、モジュールはテンプレートのもの
（今の一式。`scenarios/twin_striker_crimson.py` の `MODULE_ITEMS`）。

状況（`optimizer/module_values.CONDITIONS`）は2つ:

- `dummy` … かかし。極・HP変動は自分のHPの払いと回復で付き、付いていない間を `--dummy-hp-wave`（0〜1。
  既定0）の割合だけ補う（1 なら常時発動）。
  極・適応力は `--dummy-adaptability`（既定1）の割合だけ付く
- `real` … 実戦（極・HP変動が常時発動、極・適応力は `--adaptability`（既定0.5）の割合だけ付く）

`--allies` の味方のバフはどの状況にも足される。

`--inventory` にゲームから書き出した手持ち（`game_data/modules/inventory.py`）を渡すと、状況ごとに
価値表の点数で5個の組を探し（`optimizer/module_search.py`）、上位 `--top` 個（既定10）と今の一式を
シミュレーションのレースで比べる。最後に、状況ごとの最良の一式をすべての状況で測り直して並べる
（1つの一式でどの状況にも使えるかを見るため）。
"""

import sys
import time


def main(argv):
    from game_data.modules.inventory import load_inventory
    from optimizer.evaluator import Evaluator
    from optimizer.module_search import (
        combo_score, cross_conditions, format_cross, format_search, race_combos, search_with_log,
    )
    from optimizer.module_values import CONDITIONS, condition, format_table, measure
    from optimizer.presets import PRESETS
    from optimizer.spec import template

    args = list(argv)

    def option(name, default=None, cast=str):
        if name in args:
            index = args.index(name)
            value = cast(args[index + 1])
            del args[index:index + 2]
            return value
        return default

    runs = option("--runs", 64, int)
    workers = option("--workers", None, int)
    out = option("--out")
    cores = option("--cores")
    allies = option("--allies")
    inventory = option("--inventory")
    top = option("--top", 10, int)
    conditions = option("--conditions", ",".join(CONDITIONS)).split(",")
    settings = {
        "hp_wave": option("--dummy-hp-wave", 0.0, float),
        "dummy_adaptability": option("--dummy-adaptability", 1.0, float),
        "adaptability": option("--adaptability", None, float),
    }
    start_file = option("--start")
    current_file = option("--current")
    json_file = option("--json")

    if not args:
        print("presets:")
        for preset in PRESETS.values():
            print(f"  {preset.name:<32} {preset.description}")
        return 0

    preset = PRESETS[args[0]]
    if start_file is not None:
        # 保存したビルド（optimize.py --save）を基準にする
        import dataclasses
        from optimizer.spec import load_spec
        preset = dataclasses.replace(preset, start=load_spec(start_file))
    current_items = None
    if current_file is not None:
        import dataclasses
        import json
        from game_data.modules.module_item import ModuleItem, module_totals
        with open(current_file, encoding="utf-8") as f:
            current_items = tuple(
                ModuleItem(tuple((name, int(level)) for name, level in cores)) for cores in json.load(f)
            )
        preset = dataclasses.replace(
            preset, start=preset.start.with_(modules=module_totals(current_items), module_links=None),
        )
    base_allies = tuple(allies.split(",")) if allies else ()
    unknown = [name for name in conditions if name not in CONDITIONS]
    if unknown:
        raise SystemExit(f"不明な状況 {unknown}（使えるもの: {sorted(CONDITIONS)}）")

    chosen = {name: condition(name, **settings) for name in conditions}
    specs = {name: preset.start.with_(allies=base_allies + extra) for name, (_, extra) in chosen.items()}
    labels = {name: label for name, (label, _) in chosen.items()}
    items = load_inventory(inventory) if inventory else None
    if current_items is None:
        current_items = template(preset.start.template).module_items
    current = _labelled(current_items, items) if items else ()

    started = time.time()
    sections = []
    winners = []
    records = []
    with Evaluator(workers=workers, log=print) as evaluator:
        tables = {}
        for name, spec in specs.items():
            print(f"[{labels[name]}]")
            tables[name] = measure(
                evaluator, spec, runs=runs,
                cores=None if cores is None else tuple(cores.split(",")),
                log=print,
            )
        combos_of = {}
        if items:
            # 手持ちからの探索はシミュレーションと同じくらいかかるので、状況ごとの探索を並列に回す
            print("[手持ちから一式を探す]")
            found = evaluator.map(search_with_log, [(table, items, top) for table in tables.values()])
            for name, (combos_of[name], lines) in zip(tables, found):
                for line in lines:
                    print(f"{line}（{labels[name]}）")
        for name, spec in specs.items():
            table = tables[name]
            section = (
                f"■ {labels[name]}（条件: {', '.join(spec.allies) if spec.allies else 'なし'}）\n\n"
                + format_table(table)
            )
            record = {"name": name, "label": labels[name], "allies": list(spec.allies),
                      **_table_record(table)}
            records.append(record)
            if items:
                combos = combos_of[name]
                print(f"[{labels[name]}]")
                raced, base = race_combos(evaluator, spec, combos, current, log=print)
                record["current"] = {"score": combo_score(table, current), "items": _items_record(current)}
                record["combos"] = [
                    {"score": c.score, "link_total": c.link_total, "items": _items_record(c.items),
                     "totals": [list(t) for t in c.totals]}
                    for c in combos
                ]
                record["raced"] = [
                    {"items": _items_record(c.items), "totals": [list(t) for t in c.totals],
                     "mean": estimate.mean, "gain": gain, "se": se, "current": is_current}
                    for c, estimate, gain, se, is_current in raced
                ]
                section += (
                    f"\n\n手持ちから選ぶ（{inventory}・{len(items)}個）\n\n"
                    + format_search(table, combos, current, raced, base)
                )
                best = next((row[0] for row in raced if not row[4]), None)
                if best is not None and all(best.totals != w.totals for w in winners):
                    winners.append(best)
            sections.append(section)

        if winners and len(specs) > 1:
            print("[すべての状況で比べる]")
            rows = cross_conditions(evaluator, specs, winners, current)
            sections.insert(0, format_cross(rows, labels, 128))
            cross = [
                {"items": _items_record(c.items), "totals": [list(t) for t in c.totals],
                 "gains": {n: list(g) for n, g in gains.items()}}
                for c, gains in rows
            ]
        else:
            cross = []
        simulations = evaluator.simulations

    text = (
        f"モジュールの価値表: {preset.name}（{preset.description}）\n"
        f"{simulations}本・{(time.time() - started) / 60:.1f}分\n\n"
        + "\n\n\n".join(sections)
    )
    print()
    print(text)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    if json_file:
        import json
        with open(json_file, "w", encoding="utf-8") as f:
            json.dump({
                "preset": preset.name, "description": preset.description, "runs": runs,
                "simulations": simulations, "minutes": (time.time() - started) / 60,
                "inventory": len(items) if items else 0,
                "conditions": records, "cross": cross,
            }, f, ensure_ascii=False, indent=1)
    return 0


def _items_record(items):
    return [{"label": item.label, "cores": [list(core) for core in item.cores]} for item in items]


def _finite(value):
    import math
    return value if math.isfinite(value) else None


def _table_record(table):
    from game_data.modules.module_item import display_name
    return {
        "base_mean": table.base_mean, "base_links": table.base_links, "runs": table.runs,
        "link": {"value": table.link.value, "se": _finite(table.link.se)},
        "cores": [
            {"name": core.name, "display_name": display_name(core.name),
             "levels": [{"value": g.value, "se": _finite(g.se)} for g in core.levels]}
            for core in table.cores
        ],
    }


def _labelled(current, items):
    """今の一式の各個に、手持ちの同じ中身の個体の名札（`#uuid`）を付ける（無ければそのまま）。"""
    from dataclasses import replace

    labels = {}
    for item in items:
        labels.setdefault(item.cores, item.label)
    return tuple(
        replace(item, label=f"{item.label} {labels[item.cores]}".strip())
        if item.cores in labels else item
        for item in current
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
