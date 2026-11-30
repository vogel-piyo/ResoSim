"""ジェムの付け方の計画のエントリーポイント（中身は `optimizer/gem_plan.py`）。

    cd src/ResoSim
    python gem_plan.py                                     # プリセットの一覧
    python gem_plan.py s4_twin_striker_crimson_320_3min            # 価値表・予算の計画・ステータス3の組み直し
    python gem_plan.py s4_twin_striker_crimson_320_3min --budget 500,2000   # 予算ごとの部位の指示を出す
    python gem_plan.py s4_twin_striker_crimson_320_3min --cost red=80/90    # 赤のコスト（通常装着/上級装着）
    python gem_plan.py s4_twin_striker_crimson_320_3min --gems head=kyouritsu_fang:sei,body=kiwami
                                                    # 実際に出た等級を固定して計画し直す
    python gem_plan.py s4_twin_striker_crimson_320_3min --runs 32 --no-verify   # 動作確認（1分ほど）
    python gem_plan.py s4_twin_striker_crimson_320_3min --spec ../../results/best.pkl
                                                    # optimize.py --save の最適解を目標にする
    python gem_plan.py s4_twin_striker_crimson_320_3min --current <今の装備.json> --spec ...
                                                    # 今の装備（JSON。optimizer/gem_plan.load_gear）から移る
                                                    # --spec のときは狙う種類を目標のビルドに合わせる
                                                    # （--table-kinds で価値表の最良に従う）

基準のビルドはプリセットの出発点（ジェムは実物の等級。`optimizer/presets.py`）に `--gems` を当てたもの。
`--spec` を渡すとその最適解の装備が基準になり、今の装備（出発点）からジェムの付け直しになる部位は
ジェム無し、そのまま使える部位（ステータス3だけの変更を含む）は今のジェムと等級を残して計画する
（最適解のジェムの種類・等級は使わない）。
等級はその都度確率で決まるので、ジェムを付けたら `--gems` に結果を書いて回し直すと、残りの部位の計画と
ステータス3の組み直し（同じ装備のまま無料で変えられる）が出る。
"""

import sys
import time


def main(argv):
    from game_data.equipment.gem_attach import attach_costs, parse_cost_overrides
    from optimizer.evaluator import Evaluator
    from optimizer.gem_plan import (
        budget_plan, format_plan, format_retune, format_values, gem_values, parse_gems,
        retune_stat3, verify as verify_plan,
    )
    from optimizer.optimizer import Optimizer, start_spec
    from optimizer.presets import PRESETS
    from optimizer.stat_model import RateModel

    args = list(argv)

    def option(name, default=None, cast=str):
        if name in args:
            index = args.index(name)
            value = cast(args[index + 1])
            del args[index:index + 2]
            return value
        return default

    def flag(name):
        if name in args:
            args.remove(name)
            return True
        return False

    runs = option("--runs", 128, int)
    workers = option("--workers", None, int)
    out = option("--out")
    gems = option("--gems")
    target = option("--spec")
    current = option("--current")
    budgets = option("--budget")
    costs = attach_costs(parse_cost_overrides(option("--cost")))
    verify = not flag("--no-verify")
    table_kinds = flag("--table-kinds")

    if not args:
        print("presets:")
        for preset in PRESETS.values():
            print(f"  {preset.name:<32} {preset.description}")
        return 0

    preset = PRESETS[args[0]]
    spec = start_spec(preset)
    reference = None
    targets = {}
    if current:
        from optimizer.gem_plan import load_gear
        spec = spec.with_(equipment=load_gear(current))
    transition = None
    if target:
        from optimizer.gem_plan import format_transition, transition_spec
        from optimizer.spec import load_spec
        loaded = load_spec(target)
        targets = {p.slot: p.gem for p in loaded.equipment if p.gem}
        transition = format_transition(spec, loaded)
        # 今の装備のまま、それ以外（料理・アビリティ・ローテーション…）を目標にしたもの（比較用）
        reference = ("今の装備（ほかは目標のビルド）", loaded.with_(equipment=spec.equipment))
        spec = transition_spec(spec, loaded)
    spec = parse_gems(gems, spec)

    started = time.time()
    sections = [transition] if transition else []
    with Evaluator(workers=workers, log=print) as evaluator:
        optimizer = Optimizer(
            preset, evaluator, log=print, shadow_runs=max(4, runs // 8), weight_runs=runs,
        )
        job = optimizer.job
        weights = optimizer.measure_weights(spec, verbose=False)
        model = RateModel(spec, weights, optimizer.weight_deltas)

        # ステータス3を先に組み直す（無料なので、計画はその後の装備で立てる）。目標のビルドへ移る途中
        # （--spec）は付け直しの部位のジェムがまだ無いので、その状態に合わせて組み直さない
        if transition:
            sections.append([
                "■ ステータス3の組み直し",
                "  目標へ移る途中（ジェムの付いていない部位がある）なので出さない。"
                "ジェムを付けたら --gems に出た等級を書いて回し直す",
            ])
        else:
            predicted, retuned = retune_stat3(spec, job, model)
            measured = None
            if retuned != spec.equipment:
                new = spec.with_(equipment=retuned)
                if verify:
                    evaluator.ensure([spec, new], runs)
                    measured = evaluator.estimate(new, runs).gain_over(evaluator.estimate(spec, runs))
                sections.append(format_retune(spec, retuned, predicted, measured))
                if measured is None or measured[0] > -2 * measured[1]:
                    spec = new
                    weights = optimizer.measure_weights(spec, verbose=False)
                    model = RateModel(spec, weights, optimizer.weight_deltas)
            else:
                sections.append(format_retune(spec, retuned, predicted, None))

        values = gem_values(spec, job, model)
        planned = values
        if targets and not table_kinds:
            from optimizer.gem_plan import kind_differences, restrict_kinds
            differences = kind_differences(values, targets)
            planned = restrict_kinds(values, targets, costs)
        steps = budget_plan(planned, costs)
        missing = {
            row.rarity for v in values for row in v.gems if row.rarity not in costs
        }
        if budgets:
            points = [float(b) for b in budgets.split(",")]
        else:
            points = _auto_budgets(steps)
        sections.append(format_values(values, targets))
        if targets and not table_kinds and differences:
            sections[-1] += [
                "  ※ 価値表の最良と目標のビルドで種類が違う部位（計画は目標の種類で立てる。"
                "部位ごとの予測には、複数の部位で同じステータスを上げたときの効き方が入らないため。"
                "--table-kinds で価値表の最良に従う）:",
                *(f"    {_slot(s)}: 価値表 {_gem(a)} / 目標 {_gem(b)}" for s, a, b in differences),
            ]
        sections.append(format_plan(steps, planned, points, missing))

        if verify:
            sections.append(verify_plan(evaluator, spec, job, model, planned, runs, reference))
        simulations = evaluator.simulations

    text = (
        f"ジェムの計画: {preset.name}（{preset.description}）\n"
        f"コスト（通常装着/上級装着）: "
        + " ".join(f"{r}={n:g}/{u:g}" for r, (n, u) in costs.items())
        + f"\nシミュレーション {simulations}本・{(time.time() - started) / 60:.1f}分\n\n"
        + "\n\n".join("\n".join(section) for section in sections)
    )
    print()
    print(text)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return 0


def _slot(slot):
    from game_data.equipment.equipment_slot import EquipmentSlot
    return EquipmentSlot(slot).display_name


def _gem(name):
    from game_data.equipment.gem import GEMS
    return next(g.display_name for g in GEMS if g.name == name)


def _auto_budgets(steps):
    """計画の伸びの合計の 50% / 80% / 95% に届く累計コスト。"""
    if not steps:
        return []
    total = steps[-1].total_gain
    points = []
    for share in (0.5, 0.8, 0.95):
        step = next(s for s in steps if s.total_gain >= share * total)
        if step.total_cost not in points:
            points.append(step.total_cost)
    return points


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
