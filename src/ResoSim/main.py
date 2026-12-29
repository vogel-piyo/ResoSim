"""エントリーポイント。シナリオを選んで実行し、合計ダメージを表示する。

各シナリオの中身は scenarios/ 以下にある（1ファイル1パターン）。
シナリオを足すときは scenarios/<name>.py を作り、下の SCENARIOS に1行足すだけ。

    cd src/ResoSim
    python main.py                          # 全シナリオを実行
    python main.py s4_twin_striker_crimson_oath   # 指定したシナリオだけ実行
    python main.py --mean                   # DPSを見るとき: 固定seed 64本の平均（決定論的）
    python main.py --mean 256               # 本数を指定
    python main.py --expected               # 期待値の1本道（回帰検出用。平均とは数%ずれうる）
    python main.py --seed 1                 # 乱数を固定して実行（再現する）
"""

import sys

from scenarios import (
    twin_striker_crimson,
    twin_striker_crimson_320_final_strike,
    twin_striker_crimson_320_gold,
    twin_striker_crimson_320_gold_genmu,
    twin_striker_crimson_320_purple,
    twin_striker_crimson_350_raid,
    twin_striker_crimson_350_raid_2,
    twin_striker_crimson_5dummies,
    twin_striker_crimson_oath,
    twin_striker_formless,
    twin_striker_formless_320,
    twin_striker_formless_320_x1,
    twin_striker_formless_320_x2_lv65,
    twin_striker_formless_320_sixth_x3,
    twin_striker_formless_auto_eruption_luck,
    twin_striker_formless_auto_eruption_luck_5dummies,
    twin_striker_formless_auto_flare_burst_luck,
    twin_striker_formless_auto_flare_burst_luck_5dummies,
)


SCENARIOS = {
    scenario.id: scenario
    for scenario in (
        twin_striker_crimson.SCENARIO,
        twin_striker_crimson_oath.SCENARIO,
        twin_striker_formless.SCENARIO,
        # 実測を再現するシナリオ
        twin_striker_crimson_320_purple.SCENARIO,
        twin_striker_crimson_5dummies.SCENARIO,
        twin_striker_crimson_320_final_strike.SCENARIO,
        twin_striker_crimson_320_gold.SCENARIO,
        twin_striker_crimson_320_gold_genmu.SCENARIO,
        twin_striker_crimson_350_raid.SCENARIO,
        twin_striker_crimson_350_raid_2.SCENARIO,
        twin_striker_formless_320.SCENARIO,
        twin_striker_formless_320_x1.SCENARIO,
        twin_striker_formless_320_x2_lv65.SCENARIO,
        twin_striker_formless_320_sixth_x3.SCENARIO,
        twin_striker_formless_auto_flare_burst_luck.SCENARIO,
        twin_striker_formless_auto_flare_burst_luck_5dummies.SCENARIO,
        twin_striker_formless_auto_eruption_luck.SCENARIO,
        twin_striker_formless_auto_eruption_luck_5dummies.SCENARIO,
    )
}


def main(argv):
    args = list(argv)

    expected_damage = "--expected" in args
    if expected_damage:
        args.remove("--expected")

    mean_runs = None
    if "--mean" in args:
        index = args.index("--mean")
        following = args[index + 1] if index + 1 < len(args) else ""
        if following.isdigit():
            mean_runs = int(following)
            del args[index:index + 2]
        else:
            from scenarios.scenario import DEFAULT_MEAN_RUNS
            mean_runs = DEFAULT_MEAN_RUNS
            del args[index]

    seed = None
    if "--seed" in args:
        index = args.index("--seed")
        seed = int(args[index + 1])
        del args[index:index + 2]

    unknown = [name for name in args if name not in SCENARIOS]
    if unknown:
        print(f"Unknown scenario: {', '.join(unknown)}", file=sys.stderr)
        print(f"available: {', '.join(sorted(SCENARIOS))}", file=sys.stderr)
        return 1

    selected = [SCENARIOS[name] for name in args] if args else list(SCENARIOS.values())

    for scenario in selected:
        if mean_runs:
            mean = scenario.mean(mean_runs)
            print(
                f"{scenario.display_name}: {mean.total_damage:,.2f}"
                f"  (±{mean.standard_error:,.0f}, {mean.runs}本の平均)"
            )
            continue
        sim = scenario.run(seed=seed, expected_damage=expected_damage)
        print(f"{scenario.display_name}: {sim.result.total_damage:,.2f}")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
