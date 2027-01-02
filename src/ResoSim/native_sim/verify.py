"""Rust の戦闘が Python とビット単位で同じ値を出すかを、色々な候補ビルドで確かめる。

    python -m native_sim.verify [候補の数] [seed の数] [--kinds abilities,imagines,...] [--seed N] [--mode totals|detail|probe|shadow|expected] [--preset 名前]

プリセットの出発点から、最適化が動かすもの（アビリティ・イマジン・マスタリースキル・心相晶の投影と分岐・因子・
映痕・料理と薬・ローテーション・戦闘の条件）をランダムに変えた候補を作り、`run_seeds`（Python）と
`run_seeds_native`（Rust）の seed ごとの合計を比べる。Rust が未対応の候補は理由ごとに数える。
`--mode` で、GUI のスキル別の内訳（`mean_result`）・一度も出ない手（`fired_steps`）・影の評価（`run_shadow`）・期待値の1本道（`expected_total`）も比べる。
"""

import argparse
import collections
import os
import random
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor

KINDS = ("start", "ranks", "abilities", "imagines", "mastery", "patterns", "factors", "rotation", "battle", "consumables",
         "imprints", "equipment", "allies", "mixed")


def _optimizer():
    from optimizer import presets
    from optimizer.optimizer import Optimizer
    preset = presets.PRESETS[os.environ.get("RESOSIM_VERIFY_PRESET") or presets.PRESET]
    return Optimizer(preset, evaluator=None, log=lambda *a: None), preset


def _with_imagines(spec, names):
    from optimizer.spec import imagine_name, template
    tpl = template(spec.template)
    others = [s for s in spec.skills if imagine_name(s) not in tpl.imagines]
    return spec.with_(skills=tuple(others) + tuple(names))


def make_candidates(count, kinds, rng):
    from optimizer import presets
    from optimizer.optimizer import factor_candidates, imagine_candidates
    from optimizer.spec import template
    from game_data.consumables import useful_consumables
    from game_data.skills.skill_grades import GradedSkill
    opt, preset = _optimizer()
    start = preset.start
    tpl = template(start.template)
    out = []
    imagines = list(imagine_candidates(preset, tpl))
    patterns = [p.id for p in tpl.job.season.factor_patterns]
    named_all = sorted(opt.tree.named_nodes())

    def abilities(spec):
        named = set(opt.tree.named(spec.abilities))
        for _ in range(rng.randint(1, 4)):
            op = rng.random()
            if op < 0.4 and named:
                named.discard(rng.choice(sorted(named)))
            else:
                named.add(rng.choice(named_all))
        done = opt._complete(spec, frozenset(named))
        return done

    def rotation(spec):
        script = spec.rotation_script
        for _ in range(rng.randint(1, 3)):
            neighbors = list(opt._rotation_neighbors(script, spec).values())
            if not neighbors:
                break
            script = rng.choice(neighbors)
        return spec.with_(rotation=script)

    def battle(spec):
        from optimizer.battle import REACH_SKILLS, normalize
        options = [
            (("target", "dummy"),), (("target", "dummies5"), ("dummy_hp_wave", rng.choice([0, 0.4, 1])), *((key, rng.randint(1, 4)) for key in REACH_SKILLS)), (("target", "dummy"), ("dummy_hp_wave", rng.choice([0, 0.4, 1])), ("dummy_adaptability", rng.choice([0.0, 0.5]))),
            (("target", "enemy"), ("rank", rng.choice(["normal", "elite", "boss"])),
             ("count", rng.randint(1, 12)), *((key, rng.randint(1, 12)) for key in REACH_SKILLS), ("max_hp", rng.choice([1e6, 5e7, 3e8])), ("hp_wave", rng.choice([0, 0.4, 1])), ("adaptability", 0.5)),
            (("target", "enemy"), ("count", rng.randint(1, 12)), ("decline", 1), ("duration", rng.choice([60, 120]))),
            (("duration", rng.choice([60, 120])),),
            (("start_crimson_gauge", rng.choice([0.0, 0.5, 0.95])), ("start_frame_energy", rng.choice([0.0, 1.0]))),
            (("unity", 1),),
            (("vow", rng.choice(["crit", "fast", "luck", "mastery", "versatility"])), ("vow_level", rng.randint(1, 6)),
             ("unity", rng.randint(0, 1))),
            (("start_formless_rank", rng.choice([1 / 6, 0.5, 1.0])),),
        ]
        try:
            return spec.with_(battle=normalize(rng.choice(options)))
        except Exception:
            return spec

    def one(kind, spec):
        if kind == "start":
            return spec
        if kind == "abilities":
            return abilities(spec)
        if kind == "imagines":
            return _with_imagines(spec, rng.sample(imagines, 2))
        if kind == "patterns":
            spec = presets.with_factor_pattern(spec, rng.choice(patterns))
            space = list(template(spec.template).factor_pattern.selection_space(spec.oath_level, spec.removed_nodes))
            selection = rng.choice(space)
            spec = spec.with_(factor_selections=tuple(selection),
                              factors=presets._fit_factors(spec, selection)[1])
            return spec.with_(imprints=presets._fit_imprints(spec))
        if kind == "factors":
            by_type = factor_candidates()
            types = {f.name: f.factor_type for f in tpl.job.season.factors}
            factors = list(spec.factors)
            if factors:
                i = rng.randrange(len(factors))
                choices = [n for n in by_type.get(types[factors[i]], ()) if n not in factors]
                if choices:
                    factors[i] = rng.choice(choices)
            return spec.with_(factors=tuple(factors))
        if kind == "mastery":
            swaps = list(opt.mastery_swaps(spec))
            return rng.choice(swaps)[1] if swaps else spec
        if kind == "ranks":
            names = [c.name for c in tpl.job.available_skills if issubclass(c, GradedSkill)]
            return spec.with_(skill_ranks=tuple(
                (name, rng.randint(0, 6), rng.randint(1, 30)) for name in rng.sample(names, rng.randint(1, len(names)))
            ))
        if kind == "rotation":
            return rotation(spec)
        if kind == "battle":
            return battle(spec)
        if kind == "consumables":
            food = rng.choice(useful_consumables("food", tpl.job))
            potion = rng.choice(useful_consumables("potion", tpl.job))
            return spec.with_(consumables=tuple(c.name for c in (food, potion)))
        if kind == "imprints":
            return opt_imprint(spec)
        if kind == "equipment":
            return equipment(spec)
        if kind == "allies":
            options = ["infinite_thought", "verdant_oracle", "verdant_oracle_forest", "dummy_attacking", "dummy_attacking:hp_wave=0:adaptability=0.5",
                       "real_combat:adaptability=0.3", "kiwami_luck_crit:level=6", "beat_performer_resonance",
                       "beat_performer_finale", "imagine_gatogriff", "imagine_tina", "imagine_venomine_nest",
                       "infinite_thought_late_chant", "infinite_thought_late_chant:ultimate_start=5",
                       "imagine_basilisk", "imagine_raging_gold", "imagine_foreign_bandit_chief",
                       "imagine_clock_gazer:start=4", "beat_performer_finale:extension=3",
                       "beat_performer_resonance:start=2:encore_interval=0", "imagine_tina:interval=30:refine=2",
                       "imagine_valley_vanguard", "imagine_dream_host", "imagine_goblin_guard:start=3"]
            return spec.with_(allies=tuple(rng.sample(options, rng.randint(1, 3))))
        if kind == "mixed":
            for k in rng.sample(["abilities", "imagines", "patterns", "rotation", "battle", "consumables", "equipment",
                                 "mastery", "ranks"], 4):
                spec = one(k, spec)
            return spec
        raise ValueError(kind)

    def equipment(spec):
        from optimizer.equipment_search import piece_options
        from dataclasses import replace as dc_replace
        levels = {"kyoku": 340, "takumi": 340, "kyomou": 370, "raid": 370, "eien": 380}
        pieces = list(spec.equipment)
        for i in rng.sample(range(len(pieces)), rng.randint(1, 6)):
            options = piece_options(pieces[i].slot, tpl.job, levels)
            if not options:
                continue
            choice = rng.choice(options)
            if choice.kind == "kyomou":
                choice = dc_replace(choice, series=rng.choice(["s4_raid", "s4_raid", None]))
            pieces[i] = choice
        if rng.random() < 0.5:
            armor = [i for i, p in enumerate(pieces) if p.slot in ("head", "body", "hands", "legs", "bracelet_left", "bracelet_right")]
            for i in armor[:4]:
                options = [o for o in piece_options(pieces[i].slot, tpl.job, {"kyomou": 370}) if o.kind == "kyomou"]
                if options:
                    pieces[i] = dc_replace(rng.choice(options), series="s4_raid")
        return spec.with_(equipment=tuple(pieces))

    def opt_imprint(spec):
        moves = list(opt.imprint_moves(spec))
        return rng.choice(moves)[1] if moves else spec

    for i in range(count):
        kind = kinds[i % len(kinds)]
        try:
            spec = one(kind, start)
        except Exception as e:
            out.append((kind, None, f"候補を作れない: {e!r}"))
            continue
        out.append((kind, spec, None))
    return out


def _shadow_deltas(spec):
    """影の評価で測るフィールド（最適化と同じ選び方に、武器改造の効果を足したもの）。"""
    from game_data.equipment.tables import weapon_mod_choices
    from optimizer.equipment_search import mod_field, weighted_fields
    from optimizer.optimizer import ABILITY_STAT_DELTAS
    from optimizer.stat_weights import inert_fields, timing_fields

    opt, _ = _optimizer()
    deltas = dict(weighted_fields(opt.options, opt.job))
    for name, amount in ABILITY_STAT_DELTAS.items():
        deltas.setdefault(name, amount)
    for position in (0, 3):
        for mod in weapon_mod_choices(position, opt.job.id):
            deltas.setdefault(mod_field(mod.name), 1.0)
    for name in inert_fields(spec, deltas) | timing_fields(spec, deltas):
        deltas.pop(name)
    return tuple(sorted(deltas.items()))


def _expected_characters(spec):
    """期待値の1本道で比べるキャラクター: そのまま（None）と、名前付きアビリティ・映痕を1つずつ抜いたもの
    （`optimizer/dead_weight.total_without` と同じ抜き方）の一部。"""
    from dataclasses import replace
    from optimizer.spec import build_character

    out = [None]
    character = build_character(spec)
    if character.abilities:
        out.append(replace(character, abilities=list(character.abilities)[1:]))
    if character.imprints:
        out.append(replace(character, imprints=tuple(character.imprints)[1:]))
    return out


def _python(mode, spec, seeds):
    from optimizer.evaluator import run_seeds_python
    if mode == "totals":
        return run_seeds_python(spec, seeds)
    if mode == "detail":
        from optimizer.spec import build_scenario
        r = build_scenario(spec).mean(seeds=seeds)
        return (r.total_damage, r.attack_count, list(r.skill_damage.items()), list(r.skill_count.items()),
                r.stdev, r.totals, list(r.skill_lucky.items()),
                list(r.skill_luck_damage.items()))
    if mode == "probe":
        from scenarios.rotation_script import probe_steps
        with probe_steps() as fired:
            run_seeds_python(spec, seeds)
        return sorted(fired)
    if mode == "expected":
        from optimizer.module_values import expected_total_python
        return [expected_total_python(spec, c) for c in _expected_characters(spec)]
    from optimizer.stat_weights import run_shadow_python
    return run_shadow_python(spec, seeds, _shadow_deltas(spec))


def _native(mode, spec, seeds):
    from native_sim import runner
    if mode == "totals":
        return runner.run_seeds_native(spec, seeds)
    if mode == "detail":
        if runner.run_detail_native(spec, seeds) is None:
            return None
        from optimizer.evaluator import mean_result
        r = mean_result(spec, seeds)
        return (r.total_damage, r.attack_count, list(r.skill_damage.items()), list(r.skill_count.items()),
                r.stdev, r.totals, list(r.skill_lucky.items()),
                list(r.skill_luck_damage.items()))
    if mode == "probe":
        runs = runner.run_detail_native(spec, seeds, probe=True)
        return None if runs is None else sorted({i for run in runs for i in run["probed"]})
    if mode == "expected":
        totals = [runner.expected_total_native(spec, c) for c in _expected_characters(spec)]
        return None if None in totals else totals
    return runner.run_shadow_native(spec, seeds, _shadow_deltas(spec))


def check(item, seeds, mode="totals"):
    kind, spec, error = item
    if spec is None:
        return kind, "skip", error
    from native_sim import runner
    try:
        python = _python(mode, spec, seeds)
    except Exception as e:
        return kind, "python_error", repr(e)[:200]
    try:
        native = _native(mode, spec, seeds)
    except Exception as e:
        return kind, "native_error", repr(e)[:300]
    if native is None:
        return kind, "unsupported", runner.last_unsupported
    if native != python:
        if mode == "totals":
            diffs = [(s, p, n) for s, p, n in zip(seeds, python, native) if p != n]
        else:
            diffs = (python, native)
        return kind, "mismatch", f"{diffs!r}"[:1500] + f" spec={spec!r}"[:1000]
    return kind, "same", None


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("count", type=int, nargs="?", default=60)
    parser.add_argument("seeds", type=int, nargs="?", default=3)
    parser.add_argument("--kinds", default=",".join(KINDS))
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--mode", default="totals", choices=("totals", "detail", "probe", "shadow", "expected"),
                        help="比べるもの: 合計・スキル別の内訳（GUI）・出た手・影の評価・期待値の1本道")
    parser.add_argument("--preset", default=None, help="候補を作るプリセット（既定は presets.PRESET）")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = parser.parse_args(argv)
    if args.preset:
        os.environ["RESOSIM_VERIFY_PRESET"] = args.preset
    rng = random.Random(args.seed)
    kinds = args.kinds.split(",")
    items = make_candidates(args.count, kinds, rng)
    seeds = list(range(args.seeds))
    started = time.time()
    tally = collections.Counter()
    reasons = collections.Counter()
    with ProcessPoolExecutor(args.workers) as pool:
        for kind, status, detail in pool.map(check, items, [seeds] * len(items), [args.mode] * len(items)):
            tally[(kind, status)] += 1
            if status in ("unsupported", "skip", "python_error", "native_error"):
                reasons[(status, detail)] += 1
            if status == "mismatch" or status == "native_error":
                print(f"[{status}] {kind}: {detail}", flush=True)
    print(f"--- {len(items)} 候補 × {len(seeds)} seed, {time.time() - started:.0f}秒")
    for (kind, status), n in sorted(tally.items()):
        print(f"{kind:12s} {status:12s} {n}")
    for (status, detail), n in reasons.most_common(30):
        print(f"{n:4d} {status}: {detail}")
    return 0 if not any(s in ("mismatch", "native_error") for (_, s) in tally) else 1


if __name__ == "__main__":
    sys.exit(main())
