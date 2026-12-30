"""Web 版（GitHub Pages）の受け口とサイトの組み立て。

ブラウザと同じ Pyodide・WASM での確かめは `node web/verify.mjs dist/web`（pages.yml）。ここは手元の Python だけで見る。
"""

import codecs
import contextlib
import dataclasses
import io
import json
import re
import struct
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.request
import zipfile
from pathlib import Path

import _bootstrap  # noqa: F401

from native_sim import export, runner
from optimizer.presets import PRESETS
from version import VERSION
from webapp import builds
from webapp.web_backend import WebBackend

ROOT = Path(__file__).resolve().parents[1]
PRESET = "s4_twin_striker_crimson_320_3min"


class WebBackendTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.backend = WebBackend(Path(self.tmp.name) / "a")

    def call(self, method, url, body=None, backend=None):
        text = None if body is None else json.dumps(body)
        return json.loads((backend or self.backend).handle(method, url, text))

    def test_same_answers_as_the_server(self):
        preset = self.call("GET", f"/api/build/preset?name={PRESET}")
        self.assertEqual((preset["status"], preset["files"]), (200, {}))
        self.assertEqual(preset["data"], json.loads(json.dumps(builds.preset_build(PRESET))))
        self.assertTrue(self.call("POST", "/api/build/evaluate", {"spec": preset["data"]["spec"]})["data"]["ok"])
        self.assertEqual(self.call("GET", "/api/jobs")["data"]["jobs"], [])

    def optimize_request(self, **extra):
        from webapp import service
        preset = next(p for p in service.options()["presets"] if p["name"] == PRESET)
        return {"scope": preset["scope"], **service.preset_condition(PRESET), "blocks": ["consumables"],
                "quick": True, "ranking": False, **extra}

    def test_optimize_jobs(self):
        """最適化: プリセットの出発点から回し → 結果とプールを残し → その結果を次の出発点にする。"""
        from optimizer import rotation_pool
        from webapp.web_backend import run_job

        self.assertEqual(self.call("POST", "/api/jobs", self.optimize_request())["status"], 400)
        started = self.call("POST", "/api/jobs", self.optimize_request(start_preset=PRESET, workers=3))
        self.assertEqual(started["status"], 201, started["data"])
        job, run = started["data"]["job"], started["data"]["run"]
        self.assertEqual(run["workers"], 3)
        self.assertNotIn("--workers", run["argv"])
        self.assertEqual(builds.spec_from_json(run["spec"]), PRESETS[PRESET].start)

        script = PRESETS[PRESET].start.rotation_script
        old, new = Path(self.tmp.name) / "old.json", Path(self.tmp.name) / "new.json"
        rotation_pool.save_pool(old, [script])
        rotation_pool.save_pool(new, [script, dataclasses.replace(script, steps=script.steps[:-1])])
        run["pools"] = {"p.json": old.read_text(encoding="utf-8")}
        with unittest.mock.patch.dict("os.environ", RESOSIM_DATA_DIR=f"{self.tmp.name}/data"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            done = json.loads(run_job(json.dumps(run), Path(self.tmp.name) / "job"))
        self.assertTrue(done["ok"], out.getvalue())
        self.assertEqual(done["pools"], {})   # 動作確認（--quick）はプールに書き足さない
        self.assertIn("最適化後:", done["report"])
        self.assertEqual(builds.spec_from_json(done["build"]["start"]), PRESETS[PRESET].start)

        url = f"/api/jobs/{job['id']}"
        record = {"job": {**job, "status": "succeeded", "has_result": True}, "log": "一二三",
                  "report": done["report"], "build": done["build"], "pools": {"p.json": new.read_text(encoding="utf-8")}}
        saved = self.call("POST", f"{url}/save", record)
        self.assertEqual(sorted(saved["files"]), [f"gui_jobs/{job['id']}.json", "rotation_pool/p.json"])
        self.assertEqual(json.loads(saved["files"]["rotation_pool/p.json"]), json.loads(new.read_text(encoding="utf-8")))
        self.assertEqual(self.call("POST", f"{url}/save", {**record, "pools": {"../p.json": "[]"}})["status"], 400)
        self.assertEqual(self.call("GET", f"{url}/report")["data"], done["report"])
        self.assertEqual(self.call("GET", f"{url}/build")["data"], done["build"])
        self.assertEqual(self.call("GET", f"{url}/log?offset=2")["data"]["text"], "三")
        self.assertEqual(self.call("GET", f"{url}/values")["status"], 404)
        self.assertEqual(self.call("POST", f"{url}/label", {"name": " a "})["data"]["name"], "a")
        self.assertEqual(self.call("POST", f"{url}/label", {"name": "a" * 101})["status"], 400)
        self.assertEqual(self.call("GET", url)["data"]["name"], "a")
        again = self.call("POST", "/api/jobs", self.optimize_request(start_job=job["id"]))
        self.assertEqual(again["data"]["run"]["spec"], done["build"]["spec"])
        self.assertEqual(self.call("POST", "/api/jobs", self.optimize_request(start_job="nope"))["status"], 400)

    def test_bad_requests(self):
        for url in ("/api/jobs", "/api/modules/values", "/api/imprints/values"):
            with self.subTest(url=url):
                self.assertEqual(self.call("POST", url, {})["status"], 400)
        self.assertEqual(self.call("GET", "/api/build/preset?name=nope")["status"], 400)
        self.assertEqual(self.call("POST", "/api/builds", [])["status"], 400)

    def test_saved_files_can_be_carried_to_another_session(self):
        spec = builds.preset_build(PRESET)["spec"]
        saved = self.call("POST", "/api/builds", {"name": "a", "spec": spec})
        self.assertEqual(list(saved["files"]), [f"gui_builds/{saved['data']['id']}.json"])
        other = WebBackend(Path(self.tmp.name) / "b")
        other.load_files(json.dumps(saved["files"]))
        self.assertEqual(self.call("GET", "/api/builds", backend=other)["data"]["builds"][0]["name"], "a")
        deleted = self.call("DELETE", f"/api/builds/{saved['data']['id']}", backend=other)
        self.assertEqual(list(deleted["files"].values()), [None])
        self.backend.load_files("{}")   # ほかのタブで消したものは消える
        self.assertEqual(self.call("GET", "/api/builds")["data"]["builds"], [])
        with self.assertRaises(ValueError):
            self.backend.load_files(json.dumps({"../x.json": "{}"}))

    def test_values_jobs(self):
        """価値表: 指定を組み立て → 別の Worker が回し → 結果を残して読む。中身は `imprint_values.py` と同じ。"""
        from game_data.imprints.imprint import parse_imprint
        from optimizer.imprint_values import AddValue, ImprintValueTable
        from optimizer.module_values import Gain
        from webapp.web_backend import run_job

        spec = builds.preset_build(PRESET)["spec"]
        started = self.call("POST", "/api/imprints/values", {"spec": spec, "preset": PRESET, "runs": 16, "label": "a"})
        self.assertEqual((started["status"], started["files"]), (201, {}))
        job, run = started["data"]["job"], started["data"]["run"]
        self.assertEqual(job["title"], "映痕の価値表（a）")

        def measure(evaluator, spec, **kwargs):
            self.assertEqual(spec.imprints, builds.spec_from_json(run["spec"]).imprints)
            effect = parse_imprint(spec.imprints[0]).effect
            return ImprintValueTable(spec.imprints, 1e6, 16, (AddValue(effect, Gain(0.01, 0.001)),), (), ())

        with unittest.mock.patch("optimizer.imprint_values.measure", measure), contextlib.redirect_stdout(io.StringIO()):
            done = json.loads(run_job(json.dumps(run), Path(self.tmp.name) / "job"))
        self.assertTrue(done["ok"])
        self.assertEqual(done["version"], VERSION)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            broken = json.loads(run_job(json.dumps({**run, "spec": {}}), Path(self.tmp.name) / "job2"))
        self.assertFalse(broken["ok"])
        self.assertTrue(out.getvalue())

        url = f"/api/jobs/{job['id']}"
        self.assertEqual(self.call("GET", url)["status"], 404)
        job = {**job, "status": "succeeded", "has_values": True}
        saved = self.call("POST", f"{url}/save", {"job": job, "values": done["values"], "log": "x"})
        self.assertEqual(list(saved["files"]), [f"gui_jobs/{job['id']}.json"])
        self.assertEqual(self.call("GET", "/api/jobs")["data"]["jobs"], [job])
        self.assertEqual(self.call("GET", f"{url}/values")["data"], done["values"])
        self.assertEqual(list(self.call("DELETE", url)["files"].values()), [None])

        self.backend.inventory.save(json.dumps({"modules": ["極ダメ10 会心2 筋力5"]}))
        modules = self.call("POST", "/api/modules/values", {"spec": spec, "preset": PRESET, "inventory": True})
        self.assertEqual(sorted(modules["data"]["run"]["files"]), ["current.json", "inventory.json"])

    def test_bundles_of_the_worker_pool(self):
        """計算を分ける Web Worker に渡すまとまりを、順番を保って `Evaluator.map` に戻す。"""
        import pickle
        from optimizer import evaluator
        from webapp.web_backend import run_bundle

        done, value = pickle.loads(run_bundle(pickle.dumps((divmod, [(7, 2), (9, 4)]))))
        self.assertEqual((done, value), (True, [(3, 1), (2, 1)]))
        done, value = pickle.loads(run_bundle(pickle.dumps((divmod, [(1, 0)]))))
        self.assertFalse(done)
        self.assertIn("ZeroDivisionError", value)
        self.addCleanup(evaluator.use_parallel, None)
        evaluator.use_parallel(lambda fn, arguments: [("分けた", fn(*args)) for args in arguments])
        self.assertEqual(evaluator.Evaluator(workers=2).map(abs, [(-1,), (2,)]), [("分けた", 1), ("分けた", 2)])
        self.assertEqual(evaluator.Evaluator(workers=1).map(abs, [(-1,), (2,)]), [1, 2])

    def test_saved_build_tells_when_the_calculation_changed(self):
        """保存・書き出しは計算の記録を持ち、同じ計算なら same、値が変われば changed、組めなくなれば failed。"""
        spec = builds.preset_build(PRESET)["spec"]
        saved = self.call("POST", "/api/builds", {"name": "a", "spec": spec})["data"]
        record = self.call("GET", f"/api/builds/{saved['id']}")["data"]

        def check(measured, target=record["spec"]):
            return self.call("POST", "/api/build/check", {"spec": target, "measured": measured})["data"]

        measured = record["measured"]
        self.assertEqual(self.call("POST", "/api/build/measure", {"spec": spec})["data"]["measured"], measured)
        simulated = self.call("POST", "/api/build/simulate", {"spec": spec, "runs": measured["runs"]})["data"]
        self.assertEqual(simulated["mean"], measured["mean"])
        self.assertEqual(check(measured)["status"], "same")
        self.assertEqual(check({**measured, "version": "0.0.1", "skills": {}})["status"], "same")   # 版だけの違い

        name = max(measured["skills"], key=measured["skills"].get)
        old = {**measured, "version": "0.0.1", "mean": measured["mean"] * 0.8,
               "skills": {**measured["skills"], name: measured["skills"][name] / 2}}
        changed = check(old)
        self.assertEqual((changed["status"], changed["before"]["version"]), ("changed", "0.0.1"))
        self.assertAlmostEqual(changed["gain"], 0.25)
        self.assertEqual([row["after"] for row in changed["skills"]], [measured["skills"][name]])
        failed = check(old, {**spec, "skills": ["nope"]})
        self.assertEqual(failed["status"], "failed")
        self.assertIn("nope", failed["error"])

        # 記録の無い・形の違うもの（以前の保存・手で直したファイル）
        for bad in (None, 3, {}, {**measured, "runs": 10 ** 9}, {**measured, "mean": "x"}, {**measured, "skills": {"a": None}}):
            with self.subTest(bad=str(bad)[:40]):
                self.assertEqual(check(bad)["status"], "unrecorded")
                opened = self.call("POST", "/api/build/open", {"spec": spec, "measured": bad})
                self.assertIsNone(opened["data"]["measured"])
        self.assertEqual(self.call("POST", "/api/build/open", {"spec": spec, "measured": old})["data"]["measured"], old)

        # 記録だけを今の版の値にする（ビルド・名前・保存した時刻はそのまま）
        path = self.backend.root / "gui_builds" / f"{saved['id']}.json"
        stored = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**stored, "measured": old}), encoding="utf-8")
        updated = self.call("POST", f"/api/builds/{saved['id']}/measured")
        self.assertEqual(list(updated["files"]), [f"gui_builds/{saved['id']}.json"])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), stored)

        # 組めないビルドも、記録なしで保存できる
        broken = self.call("POST", "/api/builds", {"name": "b", "spec": {**spec, "skills": ["nope"]}})
        self.assertEqual(broken["status"], 201)
        self.assertNotIn("measured", broken["data"])

    def test_share_code_opens_the_same_build(self):
        spec = builds.preset_build(PRESET)["spec"]
        code = self.call("POST", "/api/build/share", {"name": "x", "preset": PRESET, "spec": spec})["data"]["code"]
        record = self.call("POST", "/api/build/unshare", {"code": code})["data"]
        self.assertEqual(record, json.loads(json.dumps({"name": "x", "preset": PRESET, "spec": spec})))
        self.assertEqual(self.call("POST", "/api/build/unshare", {"code": code[:-9]})["status"], 400)

    def test_open_checks_the_build(self):
        spec = builds.preset_build(PRESET)["spec"]
        opened = self.call("POST", "/api/build/open", {"name": "x", "preset": PRESET, "condition": "cond:1", "spec": spec})
        self.assertEqual(opened["status"], 200)
        self.assertEqual({k: opened["data"][k] for k in ("name", "preset")}, {"name": "x", "preset": PRESET})
        self.assertNotIn("condition", opened["data"])
        self.assertEqual(builds.spec_from_json(opened["data"]["spec"]), builds.spec_from_json(spec))
        self.assertIsNone(self.call("POST", "/api/build/open", {"preset": "nope", "spec": spec})["data"]["preset"])
        for bad in ({}, {"spec": 1}, {"spec": {}}, {"spec": {**spec, "template": "nope"}}, {"spec": {**spec, "equipment": 3}}):
            with self.subTest(bad=str(bad)[:40]):
                self.assertEqual(self.call("POST", "/api/build/open", bad)["status"], 400)


class NativeBackendTest(unittest.TestCase):
    """`runner.use_backend`（WASM の呼び口）の約束。"""

    def setUp(self):
        self.addCleanup(runner.use_backend, None)

    def test_codes(self):
        spec = PRESETS[PRESET].start
        calls = []

        def run(build, seeds, options):
            calls.append((json.loads(seeds), json.loads(options)))
            return 0, json.dumps({"runs": [{"total": 1.5}, {"total": 2.5}]})

        runner.use_backend(run)
        self.assertEqual(runner.run_seeds_native(spec, range(2)), [1.5, 2.5])
        self.assertEqual(len(runner.run_detail_native(spec, range(2), detail=True)), 2)
        self.assertEqual(calls[0][0], [0, 1])
        self.assertTrue(calls[1][1]["detail"])
        runner.use_backend(lambda *args: (1, "知らないクラス"))
        self.assertIsNone(runner.run_seeds_native(spec, [0]))
        self.assertEqual(runner.last_unsupported, "知らないクラス")
        runner.use_backend(lambda *args: (2, "panic"))
        with self.assertRaises(runner.NativeError):
            runner.run_seeds_native(spec, [0])

    def test_annotation_functions_are_not_behaviour(self):
        """Python 3.14 が注釈のあるクラスに付ける関数で、振る舞いのクラスが変わらない。"""
        class Base:
            def on_hit(self):
                pass

        class Numbers(Base):
            __annotate_func__ = lambda format: {}   # noqa: E731

        self.assertIs(export.behaviour_class(Numbers), Base)


class BuildWebTest(unittest.TestCase):

    def test_assemble(self):
        with unittest.mock.patch.object(sys, "path", [str(ROOT), *sys.path]):
            import build_web
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "web"
            build_web.assemble(output, b"wasm", {name: b"x" for name in build_web.PYODIDE_FILES}, "RUST-TEXT")
            index = (output / "index.html").read_text(encoding="utf-8")
            # 文字コードを付けない配信でも、ブラウザが日本語を読み違えない
            self.assertTrue((output / "LICENSES.txt").read_bytes().startswith(codecs.BOM_UTF8))
            licenses = (output / "LICENSES.txt").read_text(encoding="utf-8-sig")
            for name, _, _, file in build_web.PYODIDE_LICENSES:
                self.assertIn(name, licenses)
                self.assertIn((ROOT / "web" / "licenses" / file).read_text(encoding="utf-8").strip("\n"), licenses)
            self.assertIn("RUST-TEXT", licenses)
            self.assertIn('data-web="1"', index)
            self.assertLess(index.index("backend.js?v="), index.index("app.js?v="))
            self.assertNotIn('="/', index)   # サブパス（/ResoSim/）に置くので絶対パスで参照しない
            # URL を貼ったときのカード: 画像は公開する場所の絶対 URL で、書いた大きさの PNG が置かれる
            meta = dict(re.findall(r'<meta (?:name|property)="([^"]+)" content="([^"]*)">', index))
            self.assertEqual(meta["twitter:card"], "summary_large_image")
            self.assertTrue(meta["og:image"].startswith(f"{build_web.SITE_URL}card.png?v="))
            image = (output / "card.png").read_bytes()
            self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", image[16:24]), (int(meta["og:image:width"]), int(meta["og:image:height"])))
            for key in ("description", "og:title", "og:description", "og:url"):
                self.assertTrue(meta[key], key)
            names = zipfile.ZipFile(io.BytesIO((output / "app.zip").read_bytes())).namelist()
            self.assertIn("webapp/web_backend.py", names)
            self.assertFalse([n for n in names if n.startswith("webapp/static") or "__pycache__" in n])
            self.assertTrue((output / f"pyodide-{build_web.PYODIDE_VERSION}" / "pyodide.mjs").is_file())

    def test_licenses_belong_to_the_pyodide_version(self):
        """Pyodide の版だけを上げて、入っているもののライセンス文を見直し忘れない。置いた文はすべて使う。"""
        import build_web
        with unittest.mock.patch.object(build_web, "PYODIDE_VERSION", "0.0.0"), self.assertRaises(SystemExit):
            build_web.licenses("")
        files = {path.name for path in (ROOT / "web" / "licenses").iterdir()}
        self.assertEqual(files, {file for *_, file in build_web.PYODIDE_LICENSES})

    def test_local_server_ignores_the_file_types_of_the_os(self):
        # Windows のレジストリが .mjs を text/plain にしていると、ブラウザは Web Worker を始めない
        import build_web
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch("mimetypes.guess_type", return_value=("text/plain", None)):
            for name in ("worker.mjs", "resosim.wasm"):
                (Path(tmp) / name).write_bytes(b"x")
            with build_web.make_server(tmp, 0) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                for name, kind in (("worker.mjs", "text/javascript"), ("resosim.wasm", "application/wasm")):
                    url = f"http://127.0.0.1:{server.server_address[1]}/{name}?v=1"
                    with urllib.request.urlopen(url) as response:
                        self.assertEqual(response.headers["Content-Type"], kind)
                server.shutdown()


if __name__ == "__main__":
    unittest.main()
