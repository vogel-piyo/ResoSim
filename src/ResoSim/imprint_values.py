"""映痕の価値表のエントリーポイント（中身は `optimizer/imprint_values.py`）。

    cd src/ResoSim
    python imprint_values.py                                   # S4 のプリセットの一覧
    python imprint_values.py s4_twin_striker_crimson_320_3min       # 価値表（64本）
    python imprint_values.py s4_twin_striker_crimson_320_3min --runs 16          # 本数を減らした動作確認
    python imprint_values.py s4_twin_striker_crimson_320_3min --effects atk_up,ts_burning_rush
    python imprint_values.py s4_twin_striker_crimson_320_3min --allies verdant_oracle_forest
    python imprint_values.py s4_twin_striker_crimson_320_3min --start ../../results/best.pkl  # 保存した最適解を基準にする
    python imprint_values.py s4_twin_striker_crimson_320_3min --out ../../results/imprint_values.txt
    python imprint_values.py s4_twin_striker_crimson_320_3min --json values.json   # 結果を JSON にも書く（GUI が読む）

基準のビルドはプリセットの出発点（`optimizer/presets.py`）で、映痕はそこに着けているもの
（`scenarios/twin_striker_crimson.py` の `IMPRINTS`）。
"""

import sys
import time


def main(argv):
    from optimizer.evaluator import Evaluator
    from optimizer.imprint_values import format_table, measure
    from optimizer.presets import PRESETS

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
    effects = option("--effects")
    allies = option("--allies")
    start_file = option("--start")
    json_file = option("--json")

    if not args:
        print("presets（映痕を持つもの）:")
        for preset in PRESETS.values():
            if preset.start.imprints:
                print(f"  {preset.name:<32} {preset.description}")
        return 0

    preset = PRESETS[args[0]]
    spec = preset.start
    if start_file is not None:
        from optimizer.spec import load_spec
        spec = load_spec(start_file)
    if not spec.imprints:
        raise SystemExit(f"{preset.name} は映痕を着けていない（S4 のプリセットを選ぶ）")
    if allies:
        spec = spec.with_(allies=tuple(spec.allies) + tuple(allies.split(",")))

    started = time.time()
    with Evaluator(workers=workers, log=print) as evaluator:
        table = measure(
            evaluator, spec, runs=runs,
            effects=None if effects is None else tuple(effects.split(",")),
            log=print,
        )
        simulations = evaluator.simulations

    text = (
        f"映痕の価値表: {preset.name}（{preset.description}）\n"
        f"{simulations}本・{(time.time() - started) / 60:.1f}分\n\n"
        + format_table(table)
    )
    print()
    print(text)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    if json_file:
        import json
        from optimizer.imprint_values import table_record
        with open(json_file, "w", encoding="utf-8") as f:
            json.dump({
                "preset": preset.name, "description": preset.description, "runs": runs,
                "simulations": simulations, "minutes": (time.time() - started) / 60,
                **table_record(table),
            }, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
