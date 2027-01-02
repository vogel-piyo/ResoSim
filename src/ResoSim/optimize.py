"""ビルドの最適化のエントリーポイント（中身は `optimizer/`）。

    cd src/ResoSim
    python optimize.py                               # プリセットの一覧
    python optimize.py s4_twin_striker_crimson_320_3min      # 最適化して結果を表示
    python optimize.py s4_twin_striker_crimson_320_3min --quick        # 本数を減らした動作確認
    python optimize.py s4_twin_striker_crimson_320_3min --out result.txt
    python optimize.py s4_twin_striker_crimson_320_3min --save ../../results/best.pkl   # 最適解を保存（gem_plan.py --spec で読む）
    python optimize.py s4_twin_striker_crimson_320_3min --workers 4
    python optimize.py s4_twin_striker_crimson_320_3min --no-ranking   # ランキングを省く
    python optimize.py s4_twin_striker_crimson_320_3min --only rotation   # ローテーションだけ
    python optimize.py s4_twin_striker_crimson_320_3min --only equipment,rotation
    python optimize.py s4_twin_striker_crimson_320_3min --combine   # 良い手をまとめて採用（速いが結果がやや悪くなりうる）
    python optimize.py s4_twin_striker_crimson_320_3min --imagine-rarity gold,purple   # イマジンをレア度で絞る
    python optimize.py s4_twin_striker_crimson_320_3min --imagine-slots gold,purple    # イマジン2枠のレア度の組（金1・紫1）
    python optimize.py s4_twin_striker_crimson_320_3min --imagine-refine muku_boss:3,emerald_horn:4   # イマジンの凸
    python optimize.py s4_twin_striker_crimson_320_3min --imagines muku_boss,cabbage_melancholic   # イマジンの組を固定
    python optimize.py s4_twin_striker_crimson_320_3min --imagine-exclude lolora,emerald_horn   # このイマジンは候補にしない
    python optimize.py s4_twin_striker_crimson_320_3min --gem-grade sei --gem-rarity gold,purple,blue   # 刻印（ジェム）の等級・レア度
    python optimize.py s4_twin_striker_crimson_320_3min --levels kyoku=340,takumi=340,kyomou=370,raid=370   # 装備レベルの上限（書いた種別だけが候補）
    python optimize.py s4_twin_striker_crimson_320_3min --keep-gear   # 装備の種別・品質・完成度を出発点のまま変えない
    python optimize.py s4_twin_striker_formless_320_3min --no-auto-assist   # ローテーションの最適化がオートアシストの手を新しく足さない（出発点の手は残る）
    python optimize.py s4_twin_striker_crimson_320_3min --allies verdant_oracle_forest,beat_performer_resonance:intellect=8000   # 味方のバフを条件に乗せる
    python optimize.py s4_twin_striker_crimson_320_3min --no-rotation-pool   # 過去に見つかったローテーションを使わない
    python optimize.py s4_twin_striker_crimson_320_3min --rotation-pool my_pool   # プールのファイルを選ぶ（名前なら results/rotation_pool/<名前>.json、パスも可）
    python optimize.py s4_twin_striker_crimson_320_3min --pattern battle_will   # 因子パターン（祈願心相晶）を替える
    python optimize.py s4_twin_striker_crimson_320_3min --battle duration=180,target=dummies5   # 戦闘の条件（時間・対象）
    python optimize.py s4_twin_striker_crimson_320_3min --battle target=enemy,rank=elite,season_strength=3000,max_hp=5e8
    python optimize.py s4_twin_striker_crimson_320_3min --only rotation --rotation-method precise   # ローテーションの手法
    python optimize.py s4_twin_striker_crimson_320_3min --start ../../results/best.pkl   # 保存したビルドから始める
    python optimize.py s4_twin_striker_crimson_320_3min --save ../../results/best.pkl --save-start ../../results/start.pkl   # 出発点も保存
    python optimize.py s4_twin_striker_crimson_320_3min --start ../../results/best.pkl --only rotation --objective tail   # 平均を下げずに下振れを減らす

見つかったローテーションは `results/rotation_pool/<テンプレート>.json`（`--rotation-pool` で別のファイル）に貯まり、次の回の
ローテーションの出発点の候補になる（`optimizer/rotation_pool.py`）。

`--allies` は味方から受けるバフ（`game_data/allies.py`。カンマ区切り、引数は `名前:引数=値:引数=値`）。
最適化はこれを動かさず、条件として全候補に付ける。引数なしで実行すると一覧も出る。

`--pattern` は因子パターン（`game_data/factor_patterns/registry.py` の id）。出発点をそのパターンへ移し
（分岐はいまの因子が収まる組を選ぶ）、分岐と因子はそのパターンの中で最適化する。ローテーションのプールは
パターンを替えても同じファイルを使う。

`--objective` は最適化の目的（`mean`＝平均・既定／`tail`＝平均を下げずに下位10%の平均を上げる。
`tail:0.2` で下位の割合を変える。`--mean-margin 0.001` で平均を下げてよい幅を変える。`optimizer/objective.py`）。
`tail` はレースの本数が多い（32/128/512本）ので、平均で最適化した結果から `--only rotation` で
回すのを想定している。

`--battle` は戦闘の条件（`optimizer/battle.py`。`キー=値` のカンマ区切り）: `duration`（秒）・`target`
（`dummy`＝かかし1体／`dummies5`＝かかし5体／`enemy`＝敵）と、
敵以外のときの `dummy_hp_wave`（極・HP変動を被弾・味方の回復で補う割合 0〜1。既定0）・`dummy_adaptability`（極・適応力の稼働率 0〜1。既定1）、
敵のときは同じものを `hp_wave`（既定1）・`adaptability`（既定0.5）、
敵のときの `rank`（`normal`/`elite`/`boss`。既定 `boss`）・`season_strength`・`past_season`（1/0）・`max_hp`・`count`・`adaptability`・
`mortal`（1 ならHPが0の敵は撃破される。既定は0で止まるだけ）・`decline`（1 なら敵のHPが与ダメージではなく時間で減り、戦闘時間の終わりに0になる）。
`unity=1` で団結の力（与ダメージ×1.25）、`vow=crit,vow_level=6` で誓約の儀（`crit`/`fast`/`luck`/`mastery`/`versatility`
のどれか1つの率+0.5%×レベル。1〜6）を含める。書かなければテンプレートのまま。味方のバフと同じく条件として全候補に付く。

`--oath-level 40` は心相晶のレベル（S4。1〜100）。耐久力・祈り強度を足し、解放されていない段（分岐・因子の枠・
最終ノード）を使わない（`factor_patterns/oath.py`）。最適化は動かさない。

`--only` のブロック: `consumables,equipment,imagines,branches,skills,factors,imprints,abilities,rotation`
（`imagines`＝イマジン、`branches`＝心相儀の分岐。両方なら組み合わせを一緒に選ぶ）。

`--rotation-method` はローテーションの最適化の手法（`basic`/`fast`/`standard`/`precise`/`compose`/`concise`。既定は
手数の少ないローテーションに絞る `concise`。違いは `optimizer/rotation_methods.py`）。引数なしで実行すると一覧も出る。

1本0.5秒ほどのシミュレーションを数千本回すので、既定の設定で数十分かかる。
"""

import sys
import time


def format_distribution(start, best, fraction):
    """出発点と最適化後の分布（seed ごとの合計ダメージ）を並べる。"""
    from optimizer.objective import Objective, distribution
    names = (
        ("mean", "平均"), ("stdev", "標準偏差"), ("quantile", f"下から{fraction * 100:g}%目"),
        ("tail_mean", f"下位{fraction * 100:g}%の平均"), ("worst", "最悪"),
    )
    a, b = distribution(start.values, fraction), distribution(best.values, fraction)
    tail = Objective("tail", "", fraction=fraction)
    tail_gain, tail_se = _estimate_from(best.values, tail).gain_over(_estimate_from(start.values, tail))
    lines = [f"分布（{best.runs}本）:" + "".join(f"  {label}" for _, label in names)]
    for title, d in (("出発点", a), ("最適化後", b)):
        lines.append(f"  {title:<6}" + "".join(f"  {d[key] / 1e6:,.2f}M" for key, _ in names))
    lines.append(f"  下位{fraction * 100:g}%の平均の差: {tail_gain * 100:+.2f}% ±{tail_se * 100:.2f}%")
    return lines


def _estimate_from(values, objective):
    import statistics
    from optimizer.evaluator import Estimate
    values = objective.transform(values)
    return Estimate(statistics.mean(values), statistics.stdev(values), len(values), tuple(values))


def main(argv):
    from optimizer.evaluator import Evaluator
    from optimizer.optimizer import BLOCKS, Optimizer, final_comparison
    from optimizer.rotation_methods import DEFAULT_METHOD, METHODS
    from optimizer.presets import PRESETS
    from optimizer.ranking import rankings
    from optimizer.report import format_build, format_rankings, format_stats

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

    quick = flag("--quick")
    combine = flag("--combine")
    keep_gear = flag("--keep-gear")
    no_auto_assist = flag("--no-auto-assist")
    ranking = not flag("--no-ranking")
    out = option("--out")
    save = option("--save")
    save_start = option("--save-start")
    workers = option("--workers", None, int)
    only = option("--only")
    rarity = option("--imagine-rarity")
    gem_rarity = option("--gem-rarity")
    gem_grade = option("--gem-grade")
    levels = option("--levels")
    slots = option("--imagine-slots")
    refine = option("--imagine-refine")
    fixed_imagines = option("--imagines")
    excluded_imagines = option("--imagine-exclude")
    allies = option("--allies")
    pattern = option("--pattern")
    battle = option("--battle")
    oath_level = option("--oath-level", None, int)
    start_file = option("--start")
    use_pool = not flag("--no-rotation-pool")
    pool_spec = option("--rotation-pool")
    method = option("--rotation-method", DEFAULT_METHOD)
    objective_name = option("--objective", "mean")
    mean_margin = option("--mean-margin", None, float)
    if method not in METHODS:
        print(f"Unknown rotation method: {method}. available: {sorted(METHODS)}", file=sys.stderr)
        return 1
    blocks = BLOCKS if only is None else tuple(only.split(","))
    from optimizer.objective import objective as resolve_objective
    try:
        goal = resolve_objective(objective_name)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    if mean_margin is not None:
        import dataclasses
        goal = dataclasses.replace(goal, mean_margin=mean_margin)

    if not args and start_file is None:
        print("presets:")
        for preset in PRESETS.values():
            print(f"  {preset.name:<28} {preset.description}")
        print("rotation methods (--rotation-method):")
        for item in METHODS.values():
            mark = " (既定)" if item.name == DEFAULT_METHOD else ""
            print(f"  {item.name:<28} {item.description}{mark}")
        from game_data.allies import ALLY_REGISTRY
        print("allies (--allies):")
        for cls in ALLY_REGISTRY:
            params = " ".join(f"{k}={d:g}" for k, (d, _) in cls.PARAMS.items())
            print(f"  {cls.name:<28} {cls.display_name}" + (f"  [{params}]" if params else ""))
        return 0
    if not args:
        # プリセットを使わない形（GUI の最適化の条件）: 出発点は `--start`、条件は引数だけで決まる。
        # 書かなかった条件は `Preset` の既定（レベルの上限なし・刻印は極まで・イマジンは全部）
        from optimizer.presets import Preset, base_template_name
        from optimizer.spec import load_spec
        start = load_spec(start_file)
        preset = Preset(name=base_template_name(start.template),
                        description=f"{base_template_name(start.template)}（プリセットなし）", start=start)
    elif args[0] not in PRESETS:
        print(f"Unknown preset: {args[0]}. available: {sorted(PRESETS)}", file=sys.stderr)
        return 1
    else:
        preset = PRESETS[args[0]]
    if levels is not None:
        # 装備の種別 → レベルの上限（書いた種別だけが候補。プリセットの `levels` を置き換える）
        import dataclasses
        from optimizer.presets import parse_levels
        try:
            preset = dataclasses.replace(preset, levels=parse_levels(levels))
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
    if keep_gear:
        import dataclasses
        preset = dataclasses.replace(preset, keep_gear=True)
    if no_auto_assist:
        import dataclasses
        preset = dataclasses.replace(preset, no_auto_assist=True)
    if gem_rarity is not None:
        import dataclasses
        preset = dataclasses.replace(preset, gem_rarities=tuple(gem_rarity.split(",")))
    if gem_grade is not None:
        # 候補のジェムの等級（normal/sei/kiwami）。出発点のジェムもこの等級までに下げる
        import dataclasses
        from optimizer.presets import GEM_GRADES, cap_gem_grades
        if gem_grade not in GEM_GRADES:
            print(f"Unknown gem grade: {gem_grade}. available: {list(GEM_GRADES)}", file=sys.stderr)
            return 1
        preset = dataclasses.replace(preset, gem_grade=gem_grade)
    if rarity is not None or refine is not None or slots is not None:
        import dataclasses
        changes = {}
        if rarity is not None:
            changes["imagine_rarities"] = tuple(rarity.split(","))
            changes["imagine_slots"] = None   # レア度で絞るときは2枠の組を問わない（プリセットの組を外す）
        if slots is not None:
            # イマジン2枠のレア度の組（例 gold,purple）。候補のレア度もその組に絞る
            changes["imagine_slots"] = tuple(slots.split(","))
            changes["imagine_rarities"] = tuple(dict.fromkeys(changes["imagine_slots"]))
        if refine is not None:
            changes["imagine_refines"] = {
                name: int(value)
                for name, value in (item.split(":") for item in refine.split(","))
            }
        preset = dataclasses.replace(preset, **changes)
    if excluded_imagines is not None:
        import dataclasses
        preset = dataclasses.replace(
            preset, imagine_excluded=tuple(n for n in excluded_imagines.split(",") if n))
    if fixed_imagines is not None:
        # 出発点のイマジンを差し替え、候補をその2体だけにする（レア度の条件を空にすると
        # 出発点のイマジンだけが候補に残る。optimizer.imagine_candidates）
        import dataclasses
        from game_data.imagines.registry import imagine_name
        from optimizer.spec import template
        tpl = template(preset.start.template)
        others = tuple(n for n in preset.start.skills if imagine_name(n) not in tpl.imagines)
        preset = dataclasses.replace(
            preset, start=preset.start.with_(skills=tuple(fixed_imagines.split(",")) + others),
            imagine_rarities=(),
        )
    if start_file is not None:
        # 保存したビルド（`--save`）を出発点にする。モジュール（`BuildSpec.modules`）もそのまま引き継ぐ
        import dataclasses
        from optimizer.spec import load_spec
        preset = dataclasses.replace(preset, start=load_spec(start_file))
    if gem_grade is not None:
        from optimizer.presets import cap_gem_grades
        preset = dataclasses.replace(preset, start=cap_gem_grades(preset.start, gem_grade))
    if allies is not None:
        import dataclasses
        from game_data.allies import make_ally
        names = tuple(a for a in allies.split(",") if a)
        for name in names:
            make_ally(name)   # 名前・引数の誤りをここで弾く
        preset = dataclasses.replace(preset, start=preset.start.with_(allies=names))
    if battle is not None:
        import dataclasses
        from optimizer.battle import parse as parse_battle
        try:
            settings = parse_battle(battle)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
        preset = dataclasses.replace(preset, start=preset.start.with_(battle=settings))
    if oath_level is not None:
        import dataclasses
        from optimizer.presets import with_oath_level
        try:
            preset = dataclasses.replace(preset, start=with_oath_level(preset.start, oath_level))
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
    if pattern is not None:
        import dataclasses
        from optimizer.presets import with_factor_pattern
        start = with_factor_pattern(preset.start, pattern)
        from optimizer.spec import template
        preset = dataclasses.replace(
            preset, start=start,
            description=f"{preset.description}・{template(start.template).factor_pattern.display_name}",
        )
    from optimizer.presets import base_template_name
    from optimizer.rotation_pool import load_pool, resolve_pool, save_pool
    try:
        pool_file = resolve_pool(pool_spec, base_template_name(preset.start.template))
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    pool = load_pool(pool_file) if use_pool else []

    def log(message):
        print(message, flush=True)

    settings = dict(
        stages=(2, 4), keep=(12,), shadow_runs=2, weight_runs=4, max_rounds=1,
    ) if quick else {}
    # 下位の平均は平均の約3倍ぶれるので、`tail` の最後の比較は本数を4倍にする
    final_runs = 8 if quick else (256 if goal.is_mean else 1024)
    ranking_runs = 4 if quick else 96

    started = time.time()
    with Evaluator(workers=workers, log=log) as evaluator:
        optimizer = Optimizer(
            preset, evaluator, log=log, blocks=blocks, combine=combine,
            rotation_pool=pool, rotation_method=method, objective=goal, **settings,
        )
        if save_start:
            # 出発点（`--imagines`/`--allies`/`--pattern` を当てた後）。GUI が結果との差を出すのに使う
            from optimizer.spec import save_spec
            save_spec(save_start, optimizer.start)
        if pool:
            log(f"過去のローテーション {len(pool)} 本を出発点の候補にする（{pool_file}）")
        best = optimizer.run()
        if not quick:
            save_pool(pool_file, optimizer.rotation_pool + [best.rotation_script])
        start_estimate, best_estimate, gain, se = final_comparison(
            evaluator, optimizer.start, best, runs=final_runs,
        )
        ranked = rankings(optimizer, best, runs=ranking_runs, log=log) if ranking else None
        simulations = evaluator.simulations
    elapsed = time.time() - started
    from optimizer.battle import describe as describe_battle
    from optimizer.spec import template

    lines = [
        f"# {preset.description}",
        f"ローテーションの手法: {method}（{METHODS[method].description}）",
        f"目的: {optimizer.objective.label()}",
        f"味方のバフ: {', '.join(preset.start.allies) if preset.start.allies else 'なし'}",
        f"戦闘の条件: {describe_battle(best, template(best.template))}",
        "",
        f"出発点（今のビルドを装備レベルだけ上げたもの）: {start_estimate.mean:,.0f}"
        f"  (±{start_estimate.standard_error:,.0f}, {start_estimate.runs}本の平均)",
        f"最適化後: {best_estimate.mean:,.0f}"
        f"  (±{best_estimate.standard_error:,.0f}, {best_estimate.runs}本の平均)",
        f"差: {gain * 100:+.2f}% ±{se * 100:.2f}%"
        f"   （シミュレーション {simulations:,} 本・{elapsed / 60:.1f} 分）",
        "",
        *format_distribution(start_estimate, best_estimate, goal.fraction or 0.1),
        "",
        "ブロックごとの計算量:",
        *(f"  {name:<12} シミュレーション {n:>7,} 本・{sec / 60:5.1f} 分"
          for name, (n, sec) in optimizer.costs.items()),
        "",
        "採用した変更:",
        *(f"  {label}: {g * 100:+.2f}% ±{s * 100:.2f}%" for label, g, s in optimizer.history),
        "",
        *format_build(best, start=optimizer.start),
        *format_stats(best),
        *([""] + format_rankings(ranked, best) if ranked else []),
    ]
    report = "\n".join(lines)
    print()
    print(report)
    if out:
        with open(out, "w", encoding="utf-8") as handle:
            handle.write(report + "\n")
    if save:
        from optimizer.spec import save_spec
        save_spec(save, best)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
