"""GUI（`src/ResoSim/webapp/`）のテスト。最適化そのものは回さない。

- 画面の選択肢が組めて、画面の指定が `optimize.py` の引数に直ること（誤りは ValueError）
- ジョブの管理（起動・ログの続き・完了/失敗/中止・同時に1つ・削除・前回の実行中は中断扱い）。
  コマンドは軽い python に差し替える
- サーバーの API（書き込みの独自ヘッダー・Host の確認・静的ファイル）
- 最適化の条件（`webapp/conditions.py`）: 保存した条件が確かめられ、`optimize.py` の引数（`--levels` など）に直ること
- ビルド編集（`webapp/builds.py`）: ビルドの JSON が全プリセットで往復すること、選択肢と配置（炎舞・双炎型の木は
  ゲーム画面の配置が全ノードにあり重ならない）、組めるかの判定、シミュレーションが `Scenario.mean()` と同じこと、
  保存
"""

import contextlib
import io
import json
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from pathlib import Path

import _bootstrap  # noqa: F401  (sys.path 設定)
from version import VERSION
from webapp import builds, conditions, paths, service, timeline
from webapp.modules import InventoryStore
from webapp.jobs import JobError, JobManager
from webapp.server import App, make_server
from optimizer.presets import PRESETS


def fake_command(script):
    """ジョブのコマンドを `python -c script <引数>` に差し替える。"""
    def command(kind, argv):
        return [sys.executable, "-c", script, kind, *argv]
    return command


ECHO = "import sys; print('start', *sys.argv[1:3]); print('== 第1周 =='); sys.stdout.flush()"
SLEEP = "import time; print('sleeping', flush=True); time.sleep(60)"
FAIL = "import sys; print('boom'); sys.exit(3)"


def wait_finished(jobs, job_id, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        meta = jobs.get(job_id)
        if meta["status"] not in ("running", "queued"):
            return meta
        time.sleep(0.05)
    raise AssertionError("job did not finish")



@contextlib.contextmanager
def other_scope_preset():
    """ジョブ（条件のスコープ）の違う出発点のプリセット（出発点と条件のスコープの確かめ用）。PRESETS に一時的に足す。"""
    from dataclasses import replace
    from optimizer import presets

    tpl = presets.TWIN_STRIKER_CRIMSON
    other = presets.register_template(
        replace(tpl, name="_test_other_scope", job=replace(tpl.job, id="test_other_job")))
    base = presets.PRESETS[presets.PRESET]
    preset = replace(base, name="_test_other_scope_preset", start=base.start.with_(template=other.name))
    presets.PRESETS[preset.name] = preset
    try:
        yield preset
    finally:
        del presets.PRESETS[preset.name]

class ServiceTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.options = service.options()

    def s4_preset(self):
        return next(p for p in self.options["presets"] if p["season"] == "s4")

    def test_options_list_s4_presets_with_their_candidates(self):
        preset = self.s4_preset()
        names = {i["name"] for i in preset["imagines"]}
        self.assertTrue(set(preset["start_imagines"]) <= names)
        self.assertEqual(len(preset["start_imagines"]), 2)
        self.assertEqual(sum(p["current"] for p in preset["patterns"]), 1)
        self.assertEqual(sum(m["default"] for m in self.options["methods"]), 1)
        json.dumps(self.options)   # そのまま JSON にできる

    def condition(self, preset=None, **changes):
        """プリセットの値を写した条件（すべての値を書いた形）に changes を当てたもの。"""
        preset = preset or self.s4_preset()
        return {**service.preset_condition(preset["name"]), **changes}

    def test_preset_conditions_hold_every_value_and_the_scope(self):
        preset = self.s4_preset()
        condition = preset["condition"]
        self.assertEqual(condition, service.preset_condition(preset["name"]))
        self.assertEqual(condition["scope"], preset["scope"])
        self.assertIn(preset["scope"], {s["scope"] for s in self.options["scopes"]})
        self.assertNotIn("preset", condition)
        self.assertNotIn("base", condition)
        for key in service.CONDITION_REQUIRED:
            self.assertIn(key, condition)

    def test_request_needs_a_start_and_does_not_use_the_preset(self):
        condition = self.condition()
        all_blocks = [b["name"] for b in self.options["blocks"]]
        with self.assertRaises(ValueError):
            service.optimize_argv({**condition, "blocks": all_blocks})
        argv = service.optimize_argv({**condition, "blocks": all_blocks, "preset": "no_such_preset"},
                                     start_file="start.pkl")
        self.assertNotIn(self.s4_preset()["name"], argv)
        self.assertEqual(argv[-2:], ["--start", "start.pkl"])
        for flag in ("--levels", "--gem-grade", "--gem-rarity"):
            self.assertIn(flag, argv)
        self.assertTrue("--imagine-rarity" in argv or "--imagine-slots" in argv)

    def test_start_build_must_match_the_scope(self):
        with other_scope_preset() as other, self.assertRaises(ValueError):
            service.optimize_argv(self.condition(), start_file="s.pkl", start_template=other.start.template)
        service.optimize_argv(self.condition(), start_file="s.pkl", start_template=self.s4_preset()["template"])

    def test_request_becomes_optimize_arguments(self):
        preset = self.s4_preset()
        other = next(p["id"] for p in preset["patterns"] if not p["current"])
        imagines = [i["name"] for i in preset["imagines"][:2]]
        condition = self.condition(levels={"kyoku": 340}, gem_grade="sei", gem_rarities=["gold"])
        argv = service.optimize_argv({
            **condition, "blocks": ["rotation", "equipment"], "method": "fast",
            "objective": "tail", "quick": True, "ranking": False, "imagines": imagines,
            "pattern": other, "allies": ["verdant_oracle_forest"], "workers": 2,
        }, start_file="best.pkl")
        self.assertEqual(argv, [
            "--only", "equipment,rotation", "--rotation-method", "fast",
            "--objective", "tail", "--quick", "--no-ranking", "--imagines", ",".join(imagines),
            "--gem-grade", "sei", "--gem-rarity", "gold", "--levels", "kyoku=340",
            "--pattern", other, "--allies", "verdant_oracle_forest", "--workers", "2",
            "--start", "best.pkl",
        ])

    def test_keep_gear_becomes_an_argument_and_s3_presets_are_hidden(self):
        self.assertIn("--keep-gear", self.argv(keep_gear=True))
        self.assertNotIn("--keep-gear", self.argv())
        self.assertNotIn("keep_gear", conditions.normalize(self.condition(keep_gear=False)))
        self.assertTrue(conditions.normalize(self.condition(keep_gear=True))["keep_gear"])

    def test_no_auto_assist_becomes_an_argument(self):
        self.assertIn("--no-auto-assist", self.argv(no_auto_assist=True))
        self.assertNotIn("--no-auto-assist", self.argv())
        self.assertNotIn("no_auto_assist", conditions.normalize(self.condition(no_auto_assist=False)))
        self.assertTrue(conditions.normalize(self.condition(no_auto_assist=True))["no_auto_assist"])

    def test_rare_stats_show_their_values(self):
        catalog = builds.catalog(self.s4_preset()["template"])
        weapon = next(s for s in catalog["equipment"] if s["slot"] == "weapon")
        kyoku = next(k for k in weapon["kinds"] if k["name"] == "kyoku")
        rares = {r["name"]: r for r in kyoku["levels"][-1]["rare_stats"]}
        self.assertEqual(rares["weapon_atk_up"]["value_text"], "+3.5%")

    def argv(self, start="s.pkl", **changes):
        return service.optimize_argv(self.condition(**changes), start_file=start)

    def value(self, argv, flag):
        return argv[argv.index(flag) + 1] if flag in argv else None

    def test_imagine_conditions_and_battle_become_arguments(self):
        from optimizer.battle import parse
        preset = self.s4_preset()
        first = preset["imagines"][0]["name"]
        argv = self.argv(imagine_rarities=["purple", "gold"], imagine_slots=None, imagine_refine_all=5,
                         imagine_refines={first: 3},
                         battle={"duration": 180, "target": "enemy", "rank": "elite", "max_hp": 5e8})
        self.assertEqual(self.value(argv, "--imagine-rarity"), "gold,purple")
        self.assertEqual(self.value(argv, "--imagine-refine"), f"{first}:3")
        self.assertEqual(dict(parse(self.value(argv, "--battle"))), {
            "duration": 180.0, "target": "enemy", "rank": "elite", "max_hp": 5e8, "count": 1.0,
            "season_strength": 0.0, "past_season": 0.0, "adaptability": 0.5,
        })
        # 2枠のレア度の組はレア度より優先する。一律の凸は全候補に付く
        argv = self.argv(imagine_slots=["gold", "purple"], imagine_rarities=["gold"], imagine_refine_all=4)
        self.assertEqual(self.value(argv, "--imagine-slots"), "gold,purple")
        self.assertNotIn("--imagine-rarity", argv)
        self.assertEqual(len(self.value(argv, "--imagine-refine").split(",")), len(preset["imagines"]))
        # レア度も組も書かなければ全部のレア度（プリセットの値には頼らない）
        argv = self.argv(imagine_slots=None, imagine_rarities=None)
        used = {i["rarity"] for i in preset["imagines"]}
        self.assertEqual(set(self.value(argv, "--imagine-rarity").split(",")), used)
        # 候補に含めないイマジン
        second = preset["imagines"][1]["name"]
        argv = self.argv(imagine_excluded=[first, second])
        self.assertEqual(self.value(argv, "--imagine-exclude"), f"{first},{second}")
        self.assertNotIn("--imagine-exclude", self.argv(imagine_excluded=[]))
        with self.assertRaises(ValueError):
            self.argv(imagine_excluded=["no_such_imagine"])
        with self.assertRaises(ValueError):
            self.argv(imagine_excluded=[i["name"] for i in preset["imagines"]])
        # 凸を書かなければ付けない（5凸）
        self.assertNotIn("--imagine-refine", self.argv(imagine_refines={}))
        # 戦闘の条件を空で指定すると、出発点の条件をテンプレートの既定に戻す
        self.assertEqual(self.value(self.argv(battle={}), "--battle"), "")
        # イマジンを固定したらレア度の条件は付けない
        imagines = [i["name"] for i in preset["imagines"][:2]]
        argv = self.argv(imagines=imagines, imagine_rarities=["gold"])
        self.assertNotIn("--imagine-rarity", argv)

    def test_gem_conditions_become_arguments(self):
        other = next(g["name"] for g in self.options["gem_grades"] if g["name"] != "kiwami")
        argv = self.argv(gem_grade=other, gem_rarities=["purple", "gold"])
        self.assertEqual((self.value(argv, "--gem-grade"), self.value(argv, "--gem-rarity")), (other, "gold,purple"))
        for bad in ({"gem_grade": "no_such_grade"}, {"gem_rarities": []}, {"gem_rarities": ["green"]},
                    {"gem_grade": None}, {"gem_rarities": None}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.argv(**bad)

    def test_equipment_level_caps_become_arguments(self):
        from optimizer.presets import parse_levels
        preset = self.s4_preset()
        # 上限の選択肢はそのシーズンまでのレベル（S4 の画面に S3 の 270 も出る・S3 に S4 のレベルは出ない）
        s4 = self.options["equipment_levels"]["s4"]
        self.assertIn(270, [c["level"] for c in s4["raid"]])
        self.assertIn(370, [c["level"] for c in s4["raid"]])
        self.assertNotIn(370, [c["level"] for c in self.options["equipment_levels"]["s3"]["raid"]])
        self.assertIn(380, [c["level"] for c in s4["eien"]])   # 暁光の武器（武器改造の4枠も候補になる）
        # プリセットと同じでも書く
        self.assertEqual(parse_levels(self.value(self.argv(), "--levels")), preset["levels"])
        levels = {**preset["levels"], "kyoku": 340, "takumi": None}
        argv = self.argv(levels=levels)
        self.assertEqual(parse_levels(self.value(argv, "--levels")), {k: v for k, v in levels.items() if v})
        self.assertEqual(parse_levels(self.value(self.argv(levels={**preset["levels"], "eien": 380}), "--levels"))["eien"], 380)
        for bad in ({"kyoku": 999}, {"eien": 999}, {}, {"kyoku": None}, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.argv(levels=bad)
        for bad in ("kyoku", "nope=300", "kyoku=abc", "kyoku=10", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_levels(bad)

    def test_saved_conditions_are_checked_and_become_arguments(self):
        preset = self.s4_preset()
        with tempfile.TemporaryDirectory() as root:
            store = conditions.ConditionStore(Path(root) / "conditions")
            self.assertEqual(store.list(), [])
            condition = self.condition(levels={**preset["levels"], "kyoku": 340}, gem_grade="sei",
                                       imagine_rarities=["gold"], imagine_slots=None, allies=["verdant_oracle"],
                                       battle={"duration": 180}, unknown=1)
            saved = store.save(" 340まで ", condition)
            self.assertEqual(saved["name"], "340まで")
            self.assertNotIn("unknown", saved["condition"])
            self.assertEqual(saved["condition"]["scope"], preset["scope"])
            self.assertEqual(store.load(saved["id"])["condition"], saved["condition"])
            self.assertEqual([c["id"] for c in store.list()], [saved["id"]])
            argv = service.optimize_argv(conditions.request_fields(saved["condition"]), start_file="s.pkl")
            for pair in (["--levels"], ["--gem-grade", "sei"], ["--imagine-rarity", "gold"],
                         ["--allies", "verdant_oracle"], ["--battle", "duration=180"]):
                index = argv.index(pair[0])
                self.assertEqual(argv[index:index + len(pair)], pair)
            again = store.save("改名", saved["condition"], saved["id"])
            self.assertEqual((again["id"], len(store.list())), (saved["id"], 1))
            good = self.condition()
            for bad_name, bad in (("x", {**good, "scope": "s9:nope"}), ("x", {**good, "gem_grade": "bad"}),
                                  ("x", {**good, "levels": {"kyoku": 999}}), ("", good),
                                  ("x", {k: v for k, v in good.items() if k != "levels"}),
                                  ("x", {"base": preset["name"]})):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    store.save(bad_name, bad)
            store.delete(saved["id"])
            self.assertEqual(store.list(), [])
            with self.assertRaises(ValueError):
                store.load("../x")

    def test_old_conditions_on_a_preset_are_frozen_with_its_values(self):
        preset = self.s4_preset()
        with tempfile.TemporaryDirectory() as root:
            store = conditions.ConditionStore(Path(root))
            path = Path(root) / "old.json"
            path.write_text(json.dumps({"name": "古い", "saved": 1, "condition": {
                "base": preset["name"], "gem_grade": "sei", "imagine_rarities": ["gold"]}}), encoding="utf-8")
            condition = store.load("old")["condition"]
            self.assertNotIn("base", condition)
            self.assertEqual(condition["scope"], preset["scope"])
            self.assertEqual(condition["levels"], preset["levels"])
            self.assertEqual((condition["gem_grade"], condition["imagine_rarities"]), ("sei", ["gold"]))
            self.assertNotIn("imagine_slots", condition)
            # 書き戻してあるので、以後はプリセットを見ない
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["condition"], condition)
            service.optimize_argv(conditions.request_fields(condition), start_file="s.pkl")

    def test_rarities_without_imagines_are_not_offered(self):
        offered = {r["name"] for r in self.options["rarities"]}
        used = {i["rarity"] for p in self.options["scopes"] for i in p["imagines"]}
        self.assertEqual(offered, used)

    def test_start_gems_are_capped_to_the_grade(self):
        from optimizer.presets import GEM_GRADES, PRESETS, cap_gem_grades
        start = PRESETS["s4_twin_striker_crimson_320_3min"].start
        capped = cap_gem_grades(start, "normal")
        self.assertTrue(all(p.gem is None or p.gem_grade == "normal" for p in capped.equipment))
        self.assertEqual(cap_gem_grades(start, "kiwami"), start)   # 上げはしない
        self.assertEqual(GEM_GRADES[-1], "kiwami")

    def test_imagines_and_branches_are_separate_blocks(self):
        names = [b["name"] for b in self.options["blocks"]]
        self.assertIn("imagines", names)
        self.assertIn("branches", names)
        self.assertEqual(self.argv(blocks=["branches"])[:2], ["--only", "branches"])

    def test_rotation_pool_becomes_an_argument(self):
        from optimizer.rotation_pool import pool_path, resolve_pool
        self.assertEqual(self.value(self.argv(rotation_pool="s4_mine"), "--rotation-pool"), "s4_mine")
        self.assertNotIn("--rotation-pool", self.argv(rotation_pool=" "))
        for bad in ("../x", "a/b", "x.json", "名前"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.argv(rotation_pool=bad)
        # 空ならテンプレートごとの既定、名前なら置き場の中、パスならそのファイル
        self.assertEqual(resolve_pool(None, "tpl"), pool_path("tpl"))
        self.assertEqual(resolve_pool("mine", "tpl"), pool_path("mine"))
        self.assertEqual(resolve_pool("x/y.json", "tpl"), Path("x/y.json"))   # 区切り文字は OS ごとに違うので Path で比べる

    def test_invalid_requests_are_rejected(self):
        for changes in (
            {"scope": "s9:no_such_job"},
            {"scope": None},
            {"blocks": []},
            {"blocks": ["no_such_block"]},
            {"method": "no_such_method"},
            {"objective": "no_such_objective"},
            {"imagines": ["muku_boss"]},
            {"imagines": ["muku_boss", "muku_boss"]},
            {"pattern": "no_such_pattern"},
            {"allies": ["no_such_ally"]},
            {"workers": 0},
            {"imagine_rarities": [], "imagine_slots": None},
            {"imagine_slots": ["gold"]},
            {"imagine_refine_all": 6},
            {"imagine_refines": {"no_such_imagine": 3}},
            {"battle": {"duration": 0}},
            {"battle": {"target": "no_such_target"}},
            {"battle": {"target": "enemy", "count": 21}},
            {"battle": {"no_such_key": 1}},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.argv(**changes)


class WriteTextAtomicTest(unittest.TestCase):
    def test_retries_when_the_replace_is_refused(self):
        # Windows では読んでいる途中のファイルへの置き換えが拒まれる。少し待って試し直す
        real_replace = paths.os.replace
        calls = []

        def flaky_replace(src, dst):
            calls.append(dst)
            if len(calls) < 3:
                raise PermissionError("denied")
            real_replace(src, dst)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "meta.json"
            target.write_text("old", encoding="utf-8")
            paths.os.replace = flaky_replace
            try:
                paths.write_text_atomic(target, "new", interval=0)
            finally:
                paths.os.replace = real_replace
            self.assertEqual(target.read_text(encoding="utf-8"), "new")
            self.assertEqual(len(calls), 3)
            self.assertFalse(target.with_suffix(".tmp").exists())


class JobManagerTest(unittest.TestCase):

    def setUp(self):
        # 落ちたテストが残したジョブのプロセスがログを開いたままでも片付けを止めない（Windows）
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_job_runs_and_its_log_can_be_followed(self):
        jobs = JobManager(self.root, command=fake_command(ECHO))
        meta = jobs.start("optimize", ["preset_x"], {"preset": "preset_x"}, "title")
        self.assertIn("--out", meta["argv"])
        done = wait_finished(jobs, meta["id"])
        self.assertEqual(done["status"], "succeeded")
        self.assertEqual(done["returncode"], 0)
        self.assertEqual(done["version"], VERSION)
        text, offset = jobs.read_log(meta["id"])
        self.assertIn("start optimize preset_x", text)
        self.assertEqual(jobs.read_log(meta["id"], offset), ("", offset))
        self.assertIsNone(jobs.running())

    def test_failure_is_recorded(self):
        jobs = JobManager(self.root, command=fake_command(FAIL))
        meta = jobs.start("optimize", [], {}, "title", outputs=False)
        done = wait_finished(jobs, meta["id"])
        self.assertEqual((done["status"], done["returncode"]), ("failed", 3))

    def test_only_one_job_at_a_time_and_cancel_stops_it(self):
        jobs = JobManager(self.root, command=fake_command(SLEEP))
        meta = jobs.start("optimize", [], {}, "title", outputs=False)
        self.assertEqual(meta["status"], "running")
        with self.assertRaises(JobError):
            jobs.delete(meta["id"])
        jobs.cancel(meta["id"])
        self.assertEqual(wait_finished(jobs, meta["id"])["status"], "cancelled")
        jobs.delete(meta["id"])
        self.assertEqual(jobs.list(), [])

    def test_queue_order_holds_when_the_clock_does_not_move(self):
        # Windows では time.time() が続けて同じ値を返す。作った順に並ぶこと
        from webapp import jobs as jobs_module
        real_time = jobs_module.time.time
        jobs = JobManager(self.root, command=fake_command(SLEEP))
        jobs_module.time.time = lambda: 1000.0
        try:
            started = [jobs.start("optimize", [], {}, str(i), outputs=False) for i in range(4)]
        finally:
            jobs_module.time.time = real_time
        created = [meta["created"] for meta in started]
        self.assertEqual(created, sorted(set(created)))   # 同じ値が無く、作った順に増える
        self.assertEqual(jobs.queued(), [meta["id"] for meta in started[1:]])
        for meta in reversed(started):
            jobs.cancel(meta["id"])
        wait_finished(jobs, started[0]["id"])

    def test_jobs_started_while_one_runs_are_queued_and_run_in_order(self):
        jobs = JobManager(self.root, command=fake_command(SLEEP))
        first = jobs.start("optimize", [], {}, "1", outputs=False)
        second = jobs.start("optimize", [], {}, "2", outputs=False)
        third = jobs.start("optimize", [], {}, "3", outputs=False)
        fourth = jobs.start("optimize", [], {}, "4", outputs=False)
        self.assertEqual([second["status"], third["status"]], ["queued", "queued"])
        self.assertEqual(jobs.queued(), [second["id"], third["id"], fourth["id"]])
        # 待っているジョブは実行せずに中止・削除できる
        jobs.cancel(third["id"])
        self.assertEqual(jobs.get(third["id"])["status"], "cancelled")
        self.assertIsNone(jobs.get(third["id"])["started"])
        jobs.delete(fourth["id"])
        self.assertEqual(jobs.queued(), [second["id"]])
        # 前のジョブが終わると、待ち行列の先頭が始まる
        jobs.cancel(first["id"])
        self.assertEqual(wait_finished(jobs, first["id"])["status"], "cancelled")
        deadline = time.time() + 20
        while jobs.running() != second["id"] and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(jobs.running(), second["id"])
        self.assertEqual(jobs.get(second["id"])["status"], "running")
        self.assertEqual(jobs.queued(), [])
        jobs.cancel(second["id"])
        self.assertEqual(wait_finished(jobs, second["id"])["status"], "cancelled")

    def test_the_queue_survives_a_restart(self):
        jobs = JobManager(self.root, command=fake_command(SLEEP))
        first = jobs.start("optimize", [], {}, "1", outputs=False)
        second = jobs.start("optimize", [], {}, "2", outputs=False)
        jobs.shutdown()
        wait_finished(jobs, first["id"])
        self.assertEqual(jobs.get(second["id"])["status"], "queued")   # 閉じるときは次を始めない
        restarted = JobManager(self.root, command=fake_command(ECHO))
        self.assertEqual(wait_finished(restarted, second["id"])["status"], "succeeded")

    def test_outputs_depend_on_the_kind_and_files_are_written_first(self):
        jobs = JobManager(self.root, command=fake_command(ECHO))
        meta = jobs.start("module_values", ["p", "--current", "@JOB/current.json"], {}, "t",
                          files={"current.json": "[]"})
        folder = self.root / meta["id"]
        self.assertEqual(meta["argv"][:3], ["p", "--current", str(folder / "current.json")])
        self.assertIn("--json", meta["argv"])
        self.assertNotIn("--save", meta["argv"])
        self.assertEqual((folder / "current.json").read_text(encoding="utf-8"), "[]")
        wait_finished(jobs, meta["id"])
        meta = jobs.start("optimize", ["p"], {}, "t")
        self.assertIn("--save-start", meta["argv"])
        wait_finished(jobs, meta["id"])

    def test_jobs_left_running_by_a_previous_server_are_interrupted(self):
        jobs = JobManager(self.root, command=fake_command(SLEEP))
        meta = jobs.start("optimize", [], {}, "title", outputs=False)
        restarted = JobManager(self.root)
        self.assertEqual(restarted.get(meta["id"])["status"], "interrupted")
        jobs.shutdown()
        wait_finished(jobs, meta["id"])

    def test_name_and_memo_survive_the_job_finishing(self):
        jobs = JobManager(self.root, command=fake_command(SLEEP))
        first = jobs.start("optimize", [], {}, "1", outputs=False)
        second = jobs.start("optimize", [], {}, "2", outputs=False)
        jobs.set_label(first["id"], name="  極320の比較 ", memo="1行目\n2行目")
        jobs.set_label(second["id"], name="待ち")
        jobs.set_label(second["id"], memo="後から")   # 書いた方だけ変わる
        jobs.cancel(first["id"])
        wait_finished(jobs, first["id"])
        done = jobs.get(first["id"])
        self.assertEqual((done["name"], done["memo"], done["title"]), ("極320の比較", "1行目\n2行目", "1"))
        self.assertEqual((jobs.get(second["id"])["name"], jobs.get(second["id"])["memo"]), ("待ち", "後から"))
        self.assertEqual(jobs.set_label(first["id"], name="")["name"], "")   # 消せる
        for bad in ({"name": "x" * 101}, {"memo": 1}):
            with self.subTest(bad=bad), self.assertRaises(JobError):
                jobs.set_label(first["id"], **bad)
        jobs.shutdown()
        wait_finished(jobs, second["id"])

    def test_paths_outside_the_job_are_refused(self):
        jobs = JobManager(self.root)
        for job_id in ("..", "../x", "a/b", ""):
            with self.subTest(job_id=job_id), self.assertRaises(JobError):
                jobs.get(job_id)


class WindowTest(unittest.TestCase):

    def test_closing_asks_while_unsaved_or_running(self):
        import gui
        window = unittest.mock.MagicMock(confirm_close=False, localization={})
        handlers = []
        window.events.closing.__iadd__.side_effect = handlers.append
        webview = unittest.mock.Mock(settings={})
        webview.create_window.return_value = window
        running = []
        asked = {}

        def start(**options):   # ウィンドウを開いている間に、状態を変えて閉じようとする
            api = webview.create_window.call_args.kwargs["js_api"]
            for unsaved, job in ((False, False), (True, False), (False, True), (True, True), (False, False)):
                api.set_unsaved(unsaved)
                running[:] = ["job"] if job else []
                handlers[0]()
                asked[unsaved, job] = window.localization["global.quitConfirmation"] if window.confirm_close else None

        webview.start.side_effect = start
        with unittest.mock.patch.dict(sys.modules, {"webview": webview}):
            self.assertTrue(gui._open_window("http://127.0.0.1:1/", lambda: bool(running)))
        self.assertIsNone(asked[False, False])
        for (unsaved, job), message in asked.items():
            with self.subTest(unsaved=unsaved, job=job):
                self.assertEqual(gui.CLOSE_UNSAVED_MESSAGE in (message or ""), unsaved)
                self.assertEqual(gui.CLOSE_RUNNING_MESSAGE in (message or ""), job)


class ServerTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app = App(
            JobManager(Path(self.tmp.name) / "jobs", command=fake_command(ECHO)),
            store=builds.BuildStore(Path(self.tmp.name) / "builds"), parallel=False,
            inventory=InventoryStore(Path(self.tmp.name) / "modules"),
            condition_store=conditions.ConditionStore(Path(self.tmp.name) / "conditions"),
        )
        self.server = make_server(0, app)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.app.close()
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def test_running_instance_reports_its_version(self):
        import gui
        import version
        port = self.server.server_address[1]
        self.assertEqual(gui._running_instance(port), version.VERSION)
        # 同じ版なら開くだけ、別の版（古い版の閉じ忘れ）なら開かずに知らせて止まる
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gui.main(["--port", str(port), "--no-browser"]), 0)
        with unittest.mock.patch.object(version, "VERSION", "9.9.9"), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(gui.main(["--port", str(port), "--no-browser"]), 1)

    def test_imprint_values_need_imprints(self):
        spec = dict(builds.preset_build(PRESETS["s4_twin_striker_crimson_320_3min"].name)["spec"], imprints=[])
        status, body = self.request("/api/imprints/values", "POST", {"spec": spec}, {"X-ResoSim": "1"})
        self.assertEqual(status, 400)
        self.assertIn("映痕", json.loads(body)["error"])

    def test_static_files_and_options(self):
        status, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"ResoSim", body)
        self.assertEqual(self.request("/app.js")[0], 200)
        self.assertEqual(self.request("/../webapp/server.py")[0], 404)
        status, body = self.request("/api/options")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["presets"])

    def test_writes_need_the_header_and_hosts_are_checked(self):
        preset = next(p for p in service.options()["presets"] if p["season"] == "s4")
        request = {**preset["condition"], "start_preset": preset["name"]}
        self.assertEqual(self.request("/api/jobs", "POST", request)[0], 403)
        self.assertEqual(self.request("/api/options", headers={"Host": "evil.example"})[0], 403)
        status, body = self.request("/api/jobs", "POST", request, {"X-ResoSim": "1"})
        self.assertEqual(status, 201)
        job_id = json.loads(body)["id"]
        job = wait_finished(self.server.app.jobs, job_id)
        self.assertNotIn(preset["name"], job["argv"])   # プリセットは出発点を作るのに使うだけ
        self.assertIn("--start", job["argv"])
        status, body = self.request(f"/api/jobs/{job_id}/log?offset=0")
        self.assertIn("start optimize", json.loads(body)["text"])
        status, body = self.request("/api/jobs", "POST", {**request, "start_preset": "nope"}, {"X-ResoSim": "1"})
        self.assertEqual(status, 400)
        self.assertIn("プリセット", json.loads(body)["error"])
        status, body = self.request("/api/jobs", "POST", preset["condition"], {"X-ResoSim": "1"})
        self.assertEqual(status, 400)
        self.assertIn("出発点", json.loads(body)["error"])
        # 出発点のジョブ・シーズンが条件と違えば始めない
        with other_scope_preset() as other:
            status, body = self.request("/api/jobs", "POST", {**request, "start_preset": other.name}, {"X-ResoSim": "1"})
        self.assertEqual(status, 400)

    def test_conditions_api_and_a_job_with_a_saved_condition(self):
        write = {"X-ResoSim": "1"}
        preset = next(p for p in service.options()["presets"] if p["season"] == "s4")
        condition = {**preset["condition"], "levels": {**preset["levels"], "kyoku": 340}}
        status, body = self.request("/api/conditions", "POST", {"name": "極340", "condition": condition}, write)
        self.assertEqual(status, 201)
        saved = json.loads(body)
        status, body = self.request("/api/conditions")
        self.assertEqual([c["name"] for c in json.loads(body)["conditions"]], ["極340"])
        self.assertEqual(self.request("/api/conditions", "POST", {"name": "x", "condition": {**condition, "scope": "nope"}}, write)[0], 400)
        request = {**conditions.request_fields(saved["condition"]), "start_preset": preset["name"],
                   "condition_id": saved["id"], "condition_label": "極340"}
        status, body = self.request("/api/jobs", "POST", request, write)
        self.assertEqual(status, 201)
        job = wait_finished(self.server.app.jobs, json.loads(body)["id"])
        self.assertIn("--levels", job["argv"])
        self.assertTrue(job["title"].startswith("極340："))
        self.assertEqual(job["request"]["condition_id"], saved["id"])
        # ビルドは選んだ条件のキーと一緒に保存できる
        spec = builds.preset_build(preset["name"])["spec"]
        status, body = self.request("/api/builds", "POST", {"name": "b", "spec": spec, "preset": preset["name"],
                                                            "condition": f"cond:{saved['id']}"}, write)
        self.assertEqual(status, 201)
        listed = json.loads(self.request("/api/builds")[1])["builds"][0]
        self.assertEqual(listed["condition"], f"cond:{saved['id']}")
        self.assertEqual(self.request("/api/builds", "POST", {"name": "b", "spec": spec, "condition": "x"}, write)[0], 400)
        self.assertEqual(self.request(f"/api/conditions/{saved['id']}", "DELETE", headers=write)[0], 200)
        self.assertEqual(self.request(f"/api/conditions/{saved['id']}")[0], 400)

    def test_build_api(self):
        write = {"X-ResoSim": "1"}
        status, body = self.request("/api/build/preset?name=s4_twin_striker_crimson_320_3min")
        self.assertEqual(status, 200)
        spec = json.loads(body)["spec"]
        status, body = self.request(f"/api/build/catalog?template={spec['template']}")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["abilities"]["nodes"])
        status, body = self.request("/api/build/evaluate", "POST", {"spec": spec}, write)
        self.assertTrue(json.loads(body)["ok"])
        status, body = self.request("/api/build/simulate", "POST", {"spec": spec, "runs": 1}, write)
        self.assertEqual(status, 200)
        self.assertGreater(json.loads(body)["mean"], 0)
        status, body = self.request("/api/builds", "POST", {"name": "a", "spec": spec}, write)
        self.assertEqual(status, 201)
        build_id = json.loads(body)["id"]
        status, body = self.request("/api/builds")
        self.assertEqual([b["id"] for b in json.loads(body)["builds"]], [build_id])
        self.assertEqual(self.request(f"/api/builds/{build_id}", "DELETE", headers=write)[0], 200)
        self.assertEqual(self.request("/api/build/preset?name=nope")[0], 400)


class BuildEditorTest(unittest.TestCase):

    def test_every_named_ability_has_an_effect_text(self):
        from game_data.abilities.stat_node import StatNodeAbility
        from game_data.ability_patterns.twin_striker_crimson import TWIN_STRIKER_CRIMSON_ABILITY_TREE

        for pattern in (TWIN_STRIKER_CRIMSON_ABILITY_TREE,):
            catalog = builds._ability_catalog(pattern)
            for node in pattern.nodes():
                if isinstance(node.ability, StatNodeAbility):
                    continue
                with self.subTest(node=node.id):
                    self.assertTrue(node.ability.EFFECT)
                    described = next(n for n in catalog["nodes"] if n["id"] == node.id)
                    self.assertEqual(described["description"], node.ability.EFFECT)

    S4 = "s4_twin_striker_crimson_320_3min"

    def test_every_preset_round_trips_through_json(self):
        from optimizer.optimizer import start_spec
        from optimizer.presets import PRESETS

        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                data = json.loads(json.dumps(builds.preset_build(name)["spec"]))
                self.assertEqual(builds.spec_from_json(data), start_spec(preset))

    def test_crimson_trees_use_the_in_game_layout(self):
        for template in ("s4_twin_striker_crimson", "s4_twin_striker_crimson_180"):
            with self.subTest(template=template):
                tree = builds.catalog(template)["abilities"]
                self.assertTrue(tree["from_game"])
                positions = [(n["x"], n["y"]) for n in tree["nodes"]]
                self.assertEqual(len(set(positions)), len(positions))
                # 子は親より下にある（画面は上から下へ伸びる）
                y = {n["id"]: n["y"] for n in tree["nodes"]}
                for n in tree["nodes"]:
                    for c in n["children"]:
                        self.assertGreater(y[c], y[n["id"]], (n["id"], c))

    def test_formless_trees_use_the_in_game_layout(self):
        """双炎型の木もゲーム画面の配置（列0〜6）。子は親と同じ行か下にある（横につながるノードがある）。"""
        for template in ("s4_twin_striker_formless", "s4_twin_striker_formless_180"):
            with self.subTest(template=template):
                tree = builds.catalog(template)["abilities"]
                self.assertTrue(tree["from_game"])
                self.assertEqual(tree["columns"], 7)
                self.assertFalse(tree["half_markers"])
                positions = [(n["x"], n["y"]) for n in tree["nodes"]]
                self.assertEqual(len(set(positions)), len(positions))
                self.assertTrue(all(0 <= x < 7 for x, _ in positions))
                y = {n["id"]: n["y"] for n in tree["nodes"]}
                for n in tree["nodes"]:
                    for c in n["children"]:
                        self.assertGreaterEqual(y[c], y[n["id"]], (n["id"], c))

    def test_oath_patterns_map_onto_the_skeleton(self):
        cat = builds.catalog("s4_twin_striker_crimson")
        steps = {s["step"]: s for s in cat["oath_layout"]["steps"]}
        oath = [p for p in cat["patterns"] if p["oath"]]
        self.assertEqual(len(oath), 8)
        # 分岐C は右上が特異点（1つめの選択肢）、最終ノードへは分岐E からだけ線を引く
        self.assertEqual(tuple(steps["c"]["options"][0]), (1150, 220))
        self.assertNotIn(["sixth_sense_2", "capstone"], [list(link) for link in cat["oath_layout"]["links"]])
        for pattern in oath:
            for branch in pattern["branches"]:
                self.assertLessEqual(len(branch["options"]), len(steps[branch["step"]]["options"]))
                # 投影ごとの位置の上書きは選択肢の数と同じだけあり、位置が重ならない
                positions = pattern["option_positions"].get(branch["step"])
                if positions is not None:
                    self.assertEqual(len(positions), len(branch["options"]), (pattern["id"], branch["step"]))
                    self.assertEqual(len({tuple(p) for p in positions}), len(positions))
            self.assertTrue(set(pattern["option_positions"]) <= {b["step"] for b in pattern["branches"]})
            self.assertTrue(pattern["steps"]["core"]["description"].startswith("固有効果"))

    def test_evaluate_reports_errors_instead_of_raising(self):
        spec = builds.preset_build(self.S4)["spec"]
        self.assertTrue(builds.evaluate(spec)["ok"])
        broken = dict(spec, factors=spec["factors"][:-1] + ["no_such_factor"])
        result = builds.evaluate(broken)
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])
        self.assertFalse(builds.evaluate(dict(spec, template="nope"))["ok"])

    def test_simulation_matches_scenario_mean(self):
        from optimizer.spec import build_scenario

        spec = builds.preset_build(self.S4)["spec"]
        expected = build_scenario(builds.spec_from_json(spec)).mean(3)
        result = builds.simulate(spec, runs=3)
        self.assertAlmostEqual(result["mean"], expected.total_damage, delta=1e-6 * expected.total_damage)
        self.assertAlmostEqual(result["standard_error"], expected.standard_error, delta=1e-6 * expected.total_damage)
        self.assertAlmostEqual(sum(s["damage"] for s in result["skills"]), sum(expected.skill_damage.values()), delta=1)
        # 幸運の一撃は元のスキルから分けて1行にまとめる（ゲームのログと同じ）
        rows = {row["name"]: row for row in result["skills"]}
        strike = rows.pop("lucky_strike")
        self.assertEqual(strike["display_name"], "幸運の一撃")
        self.assertGreater(strike["damage"], 0)
        self.assertAlmostEqual(strike["count"], sum(expected.skill_lucky.values()))
        self.assertAlmostEqual(strike["damage"], sum(expected.skill_luck_damage.values()), delta=1)
        for name, row in rows.items():
            self.assertAlmostEqual(row["count"], expected.skill_count[name])
            self.assertAlmostEqual(
                row["damage"], expected.skill_damage[name] - expected.skill_luck_damage[name], delta=1)

    def test_scenario_mean_over_seeds_matches_the_plain_mean(self):
        from optimizer.spec import build_scenario

        scenario = build_scenario(builds.spec_from_json(builds.preset_build(self.S4)["spec"]))
        self.assertEqual(scenario.mean(seeds=[0, 1]).total_damage, scenario.mean(2).total_damage)

    def test_changing_the_pattern_keeps_a_valid_build(self):
        spec = builds.preset_build(self.S4)["spec"]
        moved = builds.change_pattern(spec, "illusion_collapse")
        self.assertIn("@illusion_collapse", moved["template"])
        self.assertTrue(builds.evaluate(moved)["ok"])

    def test_base_stat_overrides_reach_the_character(self):
        from optimizer.spec import build_character

        spec = builds.preset_build(self.S4)["spec"]
        before = builds.evaluate(spec)["base_stats"]
        fitted = builds.fit_base_stat(spec, "endurance", 350000)
        self.assertAlmostEqual(fitted["display"], 350000, delta=10)   # 耐久力は整数に丸めるので数HPずれる
        self.assertAlmostEqual(builds.evaluate(fitted["spec"])["base_stats"]["endurance"], fitted["display"])
        refined = builds.fit_base_stat(spec, "atk_refinement", before["atk_refinement"] + 100)
        self.assertAlmostEqual(refined["display"], before["atk_refinement"] + 100, delta=1)
        strength = builds.fit_base_stat(spec, "season_strength", before["season_strength"] + 300)
        self.assertEqual(strength["display"], before["season_strength"] + 300)
        stamina = builds.fit_base_stat(spec, "stamina_max", 1500)["spec"]
        character = build_character(builds.spec_from_json(stamina))
        self.assertEqual(next(r.maximum for r in character.job.resources if r.name == "stamina"), 1500)
        with self.assertRaises(ValueError):
            build_character(builds.spec_from_json(dict(spec, stat_overrides=[["crit_raw", 1]])))
        # 上書きはJSONを往復する
        data = json.loads(json.dumps(fitted["spec"]))
        self.assertEqual(builds.spec_from_json(data), builds.spec_from_json(fitted["spec"]))

    def test_no_overrides_keep_the_preset_unchanged(self):
        from optimizer.spec import build_character
        from optimizer.stat_weights import _neutral_final

        spec = builds.preset_build(self.S4)["spec"]
        default = _neutral_final(build_character(builds.spec_from_json(spec)))
        same = dict(spec, stat_overrides=[["endurance", builds.catalog(spec["template"])["base_stats"][0]["default"]]])
        self.assertEqual(_neutral_final(build_character(builds.spec_from_json(same))).hp, default.hp)

    def test_rotation_referring_to_unequipped_skills_is_reported(self):
        spec = builds.preset_build(self.S4)["spec"]
        report = builds.evaluate(spec)["rotation"]
        self.assertEqual(len(report["steps"]), len(builds.spec_from_json(spec).rotation_script.steps))
        self.assertFalse(any(step["missing"] for step in report["steps"]))
        swapped = dict(spec, skills=[s for s in spec["skills"] if s != "burning_gear"] + ["lava_impact"])
        result = builds.evaluate(swapped)
        self.assertFalse(result["ok"])
        missing = [i for i, step in enumerate(result["rotation"]["steps"]) if step["missing"]]
        steps = builds.spec_from_json(spec).rotation_script.steps
        # バーニングギアを使う手（条件付きも）
        self.assertTrue(missing)
        self.assertTrue(all("burning_gear" in str(steps[i]) for i in missing))
        self.assertIn("stats", result)   # 組めなくてもステータスは出す
        with self.assertRaises(ValueError):
            builds.simulate(swapped, runs=1)

    def test_rotation_catalog_offers_the_job_steps(self):
        rotation = builds.catalog("s4_twin_striker_crimson")["rotation"]
        kinds = [k["kind"] for k in rotation["step_kinds"]]
        self.assertIn("crimson", kinds)
        self.assertTrue(rotation["moves"])
        self.assertEqual(rotation["default"]["steps"][0], ["imagines"])
        self.assertIn("stamina", [r["name"] for r in rotation["resources"]])
        # ラースアクスに頼る手順は、ラースアクスを装備していなければ画面が選択肢から外す
        wrath = {k["kind"]: k["skill"] for k in rotation["step_kinds"]}
        self.assertEqual(wrath["wrath_axe"], "wrath_axe")
        self.assertIsNone(wrath["press"])
        moves = [m for m in rotation["moves"] if ["wrath_axe"] in m["steps"]]
        self.assertTrue(moves)
        self.assertTrue(all("wrath_axe" in m["skills"] for m in moves))

    def test_step_block_is_offered_evaluated_and_checked(self):
        """「もし〜なら（複数の手順）」は画面で選べて、中の手順の装備も確かめる。"""
        rotation = builds.catalog("s4_twin_striker_crimson")["rotation"]
        self.assertIn("if_steps", [k["kind"] for k in rotation["step_kinds"]])
        spec = builds.preset_build(self.S4)["spec"]
        script = spec["rotation"] or rotation["default"]
        block = ["if_steps", ["resource", "frame_energy", ">=", 50], [["press", "blaze_axe"], ["press", "burning_cross"]]]
        ok = builds.evaluate(dict(spec, rotation={"steps": [*script["steps"], block], "loop_from": script["loop_from"]}))
        self.assertTrue(ok["ok"])
        self.assertIn("→", ok["rotation"]["steps"][-1]["text"])
        bad = ["if_steps", ["resource", "frame_energy", ">=", 50], [["press", "blaze_axe"], ["wrath_axe"]]]
        result = builds.evaluate(dict(spec, rotation={"steps": [*script["steps"], bad], "loop_from": script["loop_from"]}))
        self.assertFalse(result["ok"])
        self.assertEqual(result["rotation"]["steps"][-1]["missing"], ["wrath_axe"])

    def test_job_conditions_are_offered(self):
        """ジョブ固有の条件（S4 の熱き戦意中）は、組めるテンプレートでだけ条件の選択肢に出る。"""
        rotation = builds.catalog("s4_twin_striker_crimson")["rotation"]
        boiling = [c for c in rotation["conditions"] if c["kind"] == "boiling"]
        self.assertEqual(boiling, [{"kind": "boiling", "label": "熱き戦意中", "args": [], "extra": True}])
        spec = builds.preset_build(self.S4)["spec"]
        script = spec["rotation"] or rotation["default"]
        step = ["if", ["boiling"], ["press", "vortex_impact"]]
        result = builds.evaluate(dict(spec, rotation={"steps": [*script["steps"], step], "loop_from": script["loop_from"]}))
        self.assertTrue(result["ok"])
        self.assertIn("熱き戦意中", result["rotation"]["steps"][-1]["text"])

    def test_buff_conditions_offer_only_skills_with_their_own_buff_and_effects(self):
        """「スキルのバフ」の条件は自分のバフを持つスキルだけ、アビリティなどの効果は「効果」の条件で選ぶ。"""
        rotation = builds.catalog("s4_twin_striker_crimson")["rotation"]
        self.assertIn("ignition", rotation["buff_skills"])
        self.assertIn("muku_boss", rotation["buff_skills"])
        self.assertNotIn("burning_cross", rotation["buff_skills"])
        self.assertNotIn("burning_rush", rotation["buff_skills"])
        effects = {e["name"]: e for e in rotation["effects"]}
        self.assertIn("cross_rush", effects)
        self.assertTrue(effects["raging_flame_edge"]["stacks"])
        kinds = [c["kind"] for c in rotation["conditions"]]
        for kind in ("effect", "effect_remaining", "effect_stacks", "psychoscope"):
            self.assertIn(kind, kinds)
        spec = builds.preset_build(self.S4)["spec"]
        script = spec["rotation"] or rotation["default"]
        step = ["if", ["effect_remaining", "cross_rush", ">=", 1.0], ["press", "burning_rush"]]
        result = builds.evaluate(dict(spec, rotation={"steps": [*script["steps"], step], "loop_from": script["loop_from"]}))
        self.assertTrue(result["ok"])
        self.assertIn("クロスラッシュ", result["rotation"]["steps"][-1]["text"])

    def test_wrath_axe_follow_up_without_wrath_axe_is_reported(self):
        spec = builds.preset_build(self.S4)["spec"]
        self.assertNotIn("wrath_axe", spec["skills"])
        script = spec["rotation"] or builds.catalog(spec["template"])["rotation"]["default"]
        broken = dict(spec, rotation={"steps": [*script["steps"], ["wrath_axe"]], "loop_from": script["loop_from"]})
        result = builds.evaluate(broken)
        self.assertFalse(result["ok"])
        self.assertEqual(result["rotation"]["steps"][-1]["missing"], ["wrath_axe"])

    def test_effects_are_described(self):
        cat = builds.catalog("s4_twin_striker_crimson")
        self.assertTrue(all(c["description"] for c in cat["consumables"]))
        gems = [g for slot in cat["equipment"] for g in slot["gems"]]
        self.assertTrue(all(g["effects"][grade] for g in gems for grade in g["grades"]))

    def test_diff_of_a_build_with_itself_is_empty(self):
        spec = builds.preset_build(self.S4)["spec"]
        self.assertEqual(builds.spec_diff(spec, spec), {"sections": [], "rotation": None})

    def test_diff_lists_what_changed(self):
        before = builds.preset_build(self.S4)["spec"]
        after = json.loads(json.dumps(before))
        after["skills"][-1] = "lolora"
        after["equipment"][1]["sub_stats"][-1] = (
            "luck" if after["equipment"][1]["sub_stats"][-1] != "luck" else "crit"
        )
        rotation = after["rotation"] or builds.catalog(after["template"])["rotation"]["default"]
        after["rotation"] = {"steps": rotation["steps"][1:], "loop_from": max(0, rotation["loop_from"] - 1)}
        after["module_items"] = after["module_items"][:4]
        diff = builds.spec_diff(before, after)
        titles = [s["title"] for s in diff["sections"]]
        for title in ("装備", "スキル・イマジン", "ローテーション", "モジュール（効果ごとの合計）"):
            self.assertIn(title, titles)
        equipment = next(s for s in diff["sections"] if s["title"] == "装備")["items"]
        self.assertEqual(equipment[0]["note"], "ステータス3だけ（同じ装備のまま）")
        ops = [row["op"] for row in diff["rotation"]]
        self.assertEqual(ops.count("removed"), 1)
        self.assertNotIn("added", ops)

    def test_job_result_opens_with_its_starting_point(self):
        from optimizer.spec import save_spec
        start = builds.spec_from_json(builds.preset_build(self.S4)["spec"])
        best = start.with_(consumables=())
        with tempfile.TemporaryDirectory() as root:
            save_spec(Path(root) / "best.pkl", best)
            save_spec(Path(root) / "start.pkl", start)
            data = builds.job_build(Path(root) / "best.pkl", Path(root) / "start.pkl")
            self.assertIsNone(builds.job_build(Path(root) / "best.pkl")["diff"])
        self.assertEqual(builds.spec_from_json(data["spec"]), best)
        self.assertEqual(builds.spec_from_json(data["start"]), start)
        self.assertTrue(data["spec"]["module_items"])   # テンプレートの個体と合計が同じなので付く
        if start.consumables:
            self.assertEqual(data["diff"]["sections"][0]["title"], "料理・薬")

    def test_module_items_set_the_totals(self):
        from game_data.modules.module_item import module_totals
        from optimizer.spec import build_character, template
        spec = builds.preset_build(self.S4)["spec"]
        tpl = template(spec["template"])
        self.assertIsNone(builds.spec_from_json(spec).modules)   # テンプレートと同じ一式は None のまま
        self.assertEqual(dict(module_totals(tpl.module_items)), dict(tpl.modules))
        self.assertEqual(build_character(builds.spec_from_json(spec)).stat,
                         build_character(builds.spec_from_json({**spec, "module_items": None})).stat)
        changed = {**spec, "module_items": [[["crit_focus", 10], ["luck_focus", 10]]]}
        self.assertEqual(builds.spec_from_json(changed).modules, (("crit_focus", 10), ("luck_focus", 10)))
        result = builds.evaluate(changed)
        self.assertEqual(result["modules"]["links"], 20)
        self.assertEqual(result["modules"]["totals"][0]["level"], 3)
        for bad in ([[["kiwami_damage_amp", 5], ["crit_focus", 5]]],          # 極は金の1枠目だけ
                    [[["crit_focus", 11]]],                                  # 上限
                    [[["crit_focus", 1]]] * 6):                              # 6個
            with self.subTest(bad=bad):
                self.assertFalse(builds.evaluate({**spec, "module_items": bad})["ok"])
        catalog = builds.catalog(spec["template"])["modules"]
        self.assertEqual(len(catalog["cores"][0]["levels"]), 6)
        self.assertEqual([q["caps"] for q in catalog["qualities"]], [[10, 10, 5], [10, 10], [10]])

    def test_module_items_survive_loading_and_server_round_trips(self):
        # 個体を持たずに保存したビルド（modules=None＝テンプレートのまま）を開くと、テンプレートの個体が付く
        spec = builds.preset_build(self.S4)["spec"]
        bare = {k: v for k, v in spec.items() if k != "module_items"}
        with tempfile.TemporaryDirectory() as root:
            store = builds.BuildStore(root)
            saved = store.save("個体なし", bare, preset=self.S4)
            loaded = builds.saved_build(store, saved["id"])
        self.assertEqual(loaded["spec"]["module_items"], spec["module_items"])
        catalog = builds.catalog(spec["template"])["modules"]
        self.assertEqual(catalog["template_items"], spec["module_items"])
        # 心相投影・心相晶のレベルを替えても、編集中の個体は消えない
        mine = [[["crit_focus", 10], ["luck_focus", 10]]]
        edited = {**spec, "module_items": mine}
        self.assertEqual(builds.change_pattern(edited, "illusion_collapse")["module_items"], mine)
        self.assertEqual(builds.change_oath_level(edited, 30)["module_items"], mine)
        self.assertEqual(builds.change_pattern(bare, "illusion_collapse")["module_items"], spec["module_items"])

    def test_imprint_slots_are_kept_but_do_not_affect_the_build(self):
        # 映痕をどの因子に着けたかは画面だけの情報: 計算には使わず、保存とサーバーの往復で消えない
        spec = builds.preset_build(self.S4)["spec"]
        slots = {"twin_striker_s4_sixth_x6": [spec["imprints"][0], None]}
        placed = {**spec, "imprint_slots": slots}
        self.assertEqual(builds.spec_from_json(placed), builds.spec_from_json(spec))
        self.assertEqual(builds.change_pattern(placed, "illusion_collapse")["imprint_slots"], slots)
        self.assertEqual(builds.change_oath_level(placed, 30)["imprint_slots"], slots)
        self.assertEqual(builds.change_removed_nodes(placed, ["core"])["imprint_slots"], slots)
        self.assertNotIn("imprint_slots", builds.change_oath_level(spec, 30))
        with tempfile.TemporaryDirectory() as root:
            store = builds.BuildStore(root)
            saved = store.save("映痕の場所", placed, preset=self.S4)
            self.assertEqual(builds.saved_build(store, saved["id"])["spec"]["imprint_slots"], slots)

    def test_simulation_against_a_baseline(self):
        spec = builds.preset_build(self.S4)["spec"]
        same = builds.simulate(spec, runs=3, baseline=spec)
        self.assertEqual(same["baseline"]["gain"], 0.0)
        self.assertAlmostEqual(same["baseline"]["mean"], same["mean"])
        other = builds.simulate({**spec, "consumables": []}, runs=3, baseline=spec)
        expected = (other["mean"] - same["mean"]) / same["mean"]
        self.assertAlmostEqual(other["baseline"]["gain"], expected)

    def test_timeline_is_the_same_run_as_the_mean(self):
        from optimizer.spec import build_scenario
        spec = builds.preset_build(self.S4)["spec"]
        data = timeline.timeline(spec, seed=2)
        mean = build_scenario(builds.spec_from_json(spec)).mean(seeds=[2])
        self.assertEqual(data["total"], mean.total_damage)
        self.assertAlmostEqual(sum(data["damage"]["per_second"]), mean.total_damage, delta=1e-6 * mean.total_damage)
        pressed = [lane for lane in data["lanes"] if lane["pressed"]]
        self.assertTrue(pressed and all(lane["uses"] for lane in pressed))
        self.assertTrue(data["buffs"] and data["resources"])
        self.assertLessEqual(data["busy"], data["end"])
        json.dumps(data)

    def test_timeline_shows_skipped_presses_with_reasons(self):
        """待っても出ない「押す」を飛ばした時刻と理由が、レーンと一覧に出る。"""
        spec = builds.preset_build(self.S4)["spec"]
        data = timeline.timeline({**spec, "battle": {"start_frame_energy": 0}}, seed=0)
        self.assertTrue(data["skipped"])
        for entry in data["skipped"]:
            lane = next(lane for lane in data["lanes"] if lane["name"] == entry["name"])
            marks = [label for _, label in lane["skipped"] if label == entry["reason"]]
            self.assertEqual(len(marks), entry["count"])
        self.assertIn(timeline.SKIP_REASONS["cost"], [entry["reason"] for entry in data["skipped"]])
        json.dumps(data)

    FORMLESS = "s4_twin_striker_formless_320_3min"

    def test_timeline_shows_derived_presses_as_spans(self):
        """押して出す派生スキル（クリムゾンブロウ）も押した手のレーンに出て、1回ごとに発動の区間を持つ。"""
        spec = builds.preset_build(self.FORMLESS)["spec"]
        data = timeline.timeline(spec, seed=0)
        lanes = {lane["name"]: lane for lane in data["lanes"]}
        for name in ("crimson_blow", "crimson_blow_2"):
            lane = lanes[name]
            self.assertTrue(lane["pressed"])
            self.assertTrue(lane["uses"])
            self.assertEqual(len(lane["spans"]), len(lane["uses"]))
            for (a, b, kind), use in zip(sorted(lane["spans"]), lane["uses"]):
                self.assertAlmostEqual(a, use, places=3)
                self.assertGreater(b, a)
                self.assertEqual(kind, "cast")
        self.assertLessEqual(data["busy"], data["end"])

    def test_timeline_counts_every_pressed_activity_as_busy(self):
        """続きの段（ラースアクスの2〜4段目）も押した手で、「操作している時間」は全レーンの発動の区間の和集合。"""
        spec = builds.preset_build(self.FORMLESS)["spec"]
        data = timeline.timeline(spec, seed=0)
        lanes = {lane["name"]: lane for lane in data["lanes"]}
        for name in ("wrath_axe_2", "wrath_axe_3", "wrath_axe_4"):
            self.assertTrue(lanes[name]["pressed"])
        spans = sorted((a, b) for lane in data["lanes"] for a, b, _ in lane["spans"])
        covered, cur = 0.0, 0.0
        for a, b in spans:
            covered += max(0.0, b - max(a, cur))
            cur = max(cur, b)
        self.assertAlmostEqual(data["busy"], covered, places=6)

    def test_formless_preset_evaluates_and_simulates(self):
        spec = builds.preset_build(self.FORMLESS)["spec"]
        result = builds.evaluate(spec)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["ability_points"]["used"], result["ability_points"]["limit"])
        sim = builds.simulate(spec, runs=2)
        names = {s["name"] for s in sim["skills"]}
        self.assertTrue({"eruption", "oni_bi", "axe_spiral"} <= names)

    def test_start_state_choices_follow_the_job(self):
        """戦闘の条件の開始状態: 炎舞ゲージは炎舞だけ、双炎ランク（0〜6）は双炎型だけ（ビルド画面・最適化の条件）。"""
        def names(catalog):
            return {r["name"]: r for r in catalog["start_resources"]}
        formless = names(builds.catalog("s4_twin_striker_formless")["battle"])
        crimson = names(builds.catalog("s4_twin_striker_crimson")["battle"])
        self.assertEqual(formless["formless_rank"]["count"], 6)
        self.assertNotIn("crimson_gauge", formless)
        self.assertIn("crimson_gauge", crimson)
        self.assertNotIn("formless_rank", crimson)
        scopes = {s["job_id"]: names(s) for s in service.options()["scopes"]}
        self.assertIn("formless_rank", scopes["twin_striker_formless"])
        self.assertNotIn("formless_rank", scopes["twin_striker_crimson"])

    def test_formless_effects_are_offered_only_to_formless(self):
        formless = {e["name"] for e in builds.catalog("s4_twin_striker_formless")["rotation"]["effects"]}
        crimson = {e["name"] for e in builds.catalog("s4_twin_striker_crimson")["rotation"]["effects"]}
        self.assertTrue({"formless_combo", "formless_starfire", "blaze", "formless_ending_flame"} <= formless)
        self.assertNotIn("cross_rush", formless)
        self.assertFalse({"formless_combo", "blaze"} & crimson)
        spec = builds.preset_build(self.FORMLESS)["spec"]
        script = spec["rotation"] or builds.catalog(spec["template"])["rotation"]["default"]
        step = ["if", ["effect_stacks", "formless_combo", ">=", 3], ["press", "axe_spiral"]]
        result = builds.evaluate(dict(spec, rotation={"steps": [*script["steps"], step], "loop_from": script["loop_from"]}))
        self.assertTrue(result["ok"], result["error"])
        self.assertIn("双炎[連撃]", result["rotation"]["steps"][-1]["text"])

    def test_formless_effect_conditions_read_their_buffs(self):
        """双炎型の効果の条件が、そのバフが付いたときに真になる（オートアシストを、そのバフが付くまで入れておく）。"""
        from optimizer.spec import build_scenario
        from scenarios.formless_auto_assist import AUTO_SKILLS
        spec = builds.preset_build(self.FORMLESS)["spec"]

        def until(condition):
            steps = [["auto_assist", list(AUTO_SKILLS)], ["wait_until", condition], ["auto_assist", []]]
            gated = dict(spec, rotation={"steps": steps, "loop_from": len(steps)})
            return build_scenario(builds.spec_from_json(gated)).mean(seeds=[0]).total_damage

        never = until(["or"])   # 条件が成り立たない: 上限の30秒でオフにする
        for name in ("formless_combo", "blaze", "formless_ending_flame"):
            with self.subTest(effect=name):
                waited = until(["effect", name])
                self.assertGreater(waited, 0)
                self.assertNotEqual(waited, never)

    def test_formless_timeline_names_buffs_and_shows_the_rank(self):
        spec = builds.preset_build(self.FORMLESS)["spec"]
        data = timeline.timeline(spec, seed=0)
        labels = {b["label"] for b in data["buffs"]}
        self.assertTrue({"双炎[連撃]", "終焉の焔", "熾炎", "双炎ランク"} <= labels, labels)
        self.assertFalse([label for label in labels if "." in label])
        rank = next(r for r in data["resources"] if r["name"] == "formless_rank")
        self.assertEqual(rank["maximum"], 6)
        values = [v for _, v in rank["points"]]
        self.assertEqual(max(values), 6)
        times = [t for t, _ in rank["points"]]
        self.assertEqual(len(set(times)), len(times))   # 付け直しは1点にまとまる
        json.dumps(data)

    def test_inventory_keeps_only_readable_items(self):
        export = {"modules": [
            {"uuid": 1, "quality": 4, "attributes": [
                {"id": 2104, "value": 10}, {"id": 1409, "value": 3}, {"id": 1110, "value": 5}]},
            {"uuid": 2, "quality": 3, "attributes": [{"id": 9999, "value": 3}, {"id": 1110, "value": 5}]},
        ]}
        with tempfile.TemporaryDirectory() as root:
            store = InventoryStore(root)
            self.assertEqual(store.load()["count"], 0)
            saved = store.save(json.dumps(export))
            self.assertEqual((saved["count"], saved["skipped"]), (1, 1))
            self.assertEqual(saved["items"][0]["cores"][0], ["kiwami_damage_amp", 10])
            from game_data.modules.inventory import load_inventory
            self.assertEqual(len(load_inventory(store.path)), 1)   # module_values.py がそのまま読める
            with self.assertRaises(ValueError):
                store.save("{}")
            save_data = {"ModulesPackage": {"Items": {"5": {
                "Uuid": 5, "Quality": 3, "ModPartLevel": {"Levels": {"1110": 4, "1409": 9}},
                "ModNewAttr": {"ModParts": [1409, 1110]}}}}}
            saved = store.save(json.dumps(save_data))
            self.assertEqual(saved["items"][0]["cores"], [["crit_focus", 9], ["strength_boost", 4]])
            self.assertEqual(json.loads(store.path.read_text(encoding="utf-8"))["modules"],
                             {"5": [[1409, 9], [1110, 4]]})   # 最小構成で保存する
            store.delete()
            self.assertFalse(store.exists())

    def test_imagines_are_in_kana_order(self):
        import re
        from webapp.imagine_order import in_kana_order, reading
        choices = builds.catalog(builds.preset_build(self.S4)["spec"]["template"])["imagines"]["choices"]
        for choice in choices:   # 漢字の名前は READINGS に読みが要る
            with self.subTest(name=choice["display_name"]):
                self.assertRegex(reading(choice["display_name"]), re.compile("^[ぁ-んゔー]+$"))
        self.assertEqual(choices, in_kana_order(choices))
        names = ["ムークボス", "峠の牙", "ボイス", "オーガ", "アルーナ", "ホ", "オイ"]
        self.assertEqual([i["display_name"] for i in in_kana_order({"display_name": n} for n in names)],
                         ["アルーナ", "オイ", "オーガ", "峠の牙", "ホ", "ボイス", "ムークボス"])

    def test_module_values_job_keeps_its_own_copy_of_the_inventory(self):
        # 待ち行列にいる間に手持ちを消しても、始めたときの手持ちで回る
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            root = Path(root)
            app = App(JobManager(root / "jobs", command=fake_command("pass")), parallel=False,
                      store=builds.BuildStore(root / "builds"), inventory=InventoryStore(root / "modules"),
                      condition_store=conditions.ConditionStore(root / "conditions"))
            app.inventory.save(json.dumps({"modules": ["極ダメ10 会心2 筋力5"]}))
            with unittest.mock.patch.object(app, "_new_start_path", return_value=root / "start.pkl"):
                meta = app.start_module_values({
                    "spec": builds.preset_build(self.S4)["spec"], "runs": 16, "conditions": ["dummy"], "inventory": True})
            app.inventory.delete()
            copied = Path(meta["argv"][meta["argv"].index("--inventory") + 1])
            self.assertEqual(copied, root / "jobs" / meta["id"] / "inventory.json")
            self.assertEqual(len(json.loads(copied.read_text(encoding="utf-8"))["modules"]), 1)
            wait_finished(app.jobs, meta["id"])

    def test_module_values_arguments(self):
        argv = service.module_values_argv(
            {"preset": self.S4, "runs": 16, "conditions": ["dummy"], "adaptability": "0.3",
             "dummy_hp_wave": "0.4", "dummy_adaptability": "0"},
            "start.pkl", allies=("verdant_oracle",), inventory_file="inv.json",
        )
        self.assertEqual(argv[:5], [self.S4, "--start", "start.pkl", "--current", "@JOB/current.json"])
        for pair in (["--runs", "16"], ["--conditions", "dummy"], ["--adaptability", "0.3"],
                     ["--dummy-hp-wave", "0.4"], ["--dummy-adaptability", "0"],
                     ["--allies", "verdant_oracle"], ["--inventory", "inv.json"]):
            index = argv.index(pair[0])
            self.assertEqual(argv[index:index + 2], pair)
        for bad in ({"runs": 7}, {"conditions": ["nope"]}, {"adaptability": 2}, {"dummy_adaptability": 2}, {"dummy_hp_wave": 2}, {"preset": "nope"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                service.module_values_argv({"preset": self.S4, **bad}, "start.pkl")
        self.assertEqual(service.preset_for_template(builds.preset_build(self.S4)["spec"]["template"]) is not None, True)

    def test_imprint_values_arguments_and_record(self):
        argv = service.imprint_values_argv({"preset": self.S4, "runs": 16}, "start.pkl")
        self.assertEqual(argv, [self.S4, "--start", "start.pkl", "--runs", "16"])
        for bad in ({"runs": 7}, {"preset": "nope"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                service.imprint_values_argv({"preset": self.S4, **bad}, "start.pkl")
        from game_data.imprints.imprint import imprint_effect
        from optimizer.imprint_values import AddValue, ImprintValueTable, RemoveLoss, Swap, table_record
        from optimizer.module_values import Gain
        table = ImprintValueTable(
            base_imprints=("atk_up:0.02",), base_mean=1e6, runs=2,
            adds=(AddValue(imprint_effect("atk_up"), Gain(0.01, 0.001)), AddValue(imprint_effect("atk_up"), None)),
            removes=(RemoveLoss("atk_up:0.02", 1, Gain(-0.005, float("inf"))),),
            swaps=(Swap("atk_up:0.02", "atk_up:0.03", 0.004, Gain(0.003, 0.001)),),
        )
        record = json.loads(json.dumps(table_record(table), allow_nan=False))
        self.assertEqual(record["adds"][0]["gain"], {"value": 0.01, "se": 0.001})
        self.assertIsNone(record["adds"][1]["gain"])
        self.assertIsNone(record["removes"][0]["loss"]["se"])
        self.assertEqual(record["swaps"][0]["add"], "atk_up:0.03")

    def test_store_saves_and_loads(self):
        with tempfile.TemporaryDirectory() as root:
            store = builds.BuildStore(root)
            spec = builds.preset_build(self.S4)["spec"]
            saved = store.save("テスト", spec, preset=self.S4)
            self.assertEqual(store.load(saved["id"])["spec"], spec)
            self.assertEqual([b["name"] for b in store.list()], ["テスト"])
            again = store.save("改名", spec, preset=self.S4, build_id=saved["id"])
            self.assertEqual(again["id"], saved["id"])
            self.assertEqual(len(store.list()), 1)
            store.delete(saved["id"])
            self.assertEqual(store.list(), [])
            for bad in ("../x", "a/b", ""):
                with self.assertRaises(ValueError):
                    store.load(bad)


class ReadRetryingTest(unittest.TestCase):
    """`write_text_atomic` が置き換えている瞬間の読み込み（Windows では PermissionError）を試し直す。"""

    def test_retries_while_the_file_is_being_replaced(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "meta.json"
            path.write_text('{"id": "a"}', encoding="utf-8")
            calls = []
            original = Path.read_text

            def flaky(self, *args, **kwargs):
                calls.append(self)
                if len(calls) < 3:
                    raise PermissionError(13, "Permission denied")
                return original(self, *args, **kwargs)

            with unittest.mock.patch.object(Path, "read_text", flaky):
                self.assertEqual(paths.read_text_retrying(path, interval=0), '{"id": "a"}')
                self.assertEqual(len(calls), 3)
                calls.clear()
                with self.assertRaises(PermissionError):
                    paths.read_text_retrying(path, retries=2, interval=0)


if __name__ == "__main__":
    unittest.main()
