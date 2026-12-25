"""Web 版（GitHub Pages）の受け口。ブラウザの Web Worker の Pyodide の中で動き、`api.handle` に渡す。

サーバーも別プロセスも無い。最適化と価値表のジョブは、ここでは指定を組み立てて（`_optimize`・`_values`）返すだけで、画面の側（`web/backend.js`）が
2つめの Web Worker を作り、その中の Python が `run_job` で回す（ブラウザが対応していれば、さらに複数の Web Worker に
分ける＝`_use_pool`）。終わった結果は `gui_jobs/<id>.json` に1つにまとめて残す。
保存したビルド・手持ちのモジュール・ジョブの結果・ローテーションのプールは、
exe と同じファイルを Pyodide のメモリ上のフォルダ（`paths.data_dir()`）に書き、変わったファイルだけを `files` で返す。
それをブラウザ（IndexedDB）に残し、読む前に `load_files` で戻すのは Worker の側（`web/worker.mjs`）。
"""

import json
import pickle
import re
import time
import traceback
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from webapp import api, builds, conditions
from webapp.jobs import OUTPUTS, JobError, job_labels
from webapp.modules import InventoryStore
from webapp.paths import data_dir

# ローテーションのプールの置き場（`optimizer/rotation_pool.pool_dir`）。`worker.mjs` もこの名前で探す
POOL_FOLDER = "rotation_pool"


class WebBackend(api.Core):

    def __init__(self, root=None):
        self.root = root or data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        super().__init__(
            builds.BuildStore(self.root / "gui_builds"),
            conditions.ConditionStore(self.root / "gui_conditions"),
            InventoryStore(self.root / "gui_modules"),
        )

    def _files(self):
        return {
            path.relative_to(self.root).as_posix(): path.read_text(encoding="utf-8")
            for path in self.root.rglob("*.json")
        }

    def load_files(self, text):
        """ブラウザに残してあるファイル（`{場所: 中身}` の JSON）と同じ中身にする（ほかのタブで変えた分も入る）。"""
        files = json.loads(text)
        for name in self._files():
            if name not in files:
                (self.root / name).unlink()
        for name, content in files.items():
            path = (self.root / name).resolve()
            if self.root.resolve() not in path.parents:
                raise ValueError(f"場所が正しくありません: {name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def handle(self, method, url, body=None):
        """`{"status", "data", "files"}` の JSON を返す。`files` は変わったファイル（消したものは null）。"""
        before = self._files()
        status, data = self._dispatch(method, url, body)
        after = self._files()
        changed = {name: text for name, text in after.items() if before.get(name) != text}
        changed.update({name: None for name in before if name not in after})
        return json.dumps({"status": status, "data": data, "files": changed}, ensure_ascii=False)

    def _dispatch(self, method, url, body):
        split = urlsplit(url)
        parts = [p for p in split.path.split("/") if p][1:]
        try:
            query = parse_qs(split.query)
            result = self._jobs(method, parts, query, body)
            if result is None:
                result = api.handle(self, method, parts, query, lambda: _object(body))
        except (ValueError, JobError) as error:
            return 400, {"error": str(error)}
        except Exception as error:   # 画面に原因を出す（サーバーと同じ）
            return 500, {"error": f"{type(error).__name__}: {error}"}
        return result or (404, {"error": "API が見つかりません"})

    # ---- ジョブ --------------------------------------------------
    def _jobs(self, method, parts, query, body):
        if method == "POST" and parts == ["jobs"]:
            return api.CREATED, self._optimize(_object(body))
        if method == "POST" and parts == ["modules", "values"]:
            return api.CREATED, self._values(api.module_values_job, _object(body))
        if method == "POST" and parts == ["imprints", "values"]:
            return api.CREATED, self._values(api.imprint_values_job, _object(body))
        if parts[:1] != ["jobs"]:
            return None
        if len(parts) == 1 and method == "GET":
            jobs = [json.loads(p.read_text(encoding="utf-8"))["job"] for p in self._job_root().glob("*.json")]
            jobs.sort(key=lambda job: job["created"], reverse=True)
            return api.OK, {"jobs": jobs, "running": None, "queued": []}
        if len(parts) < 2:
            return None
        path = self._job_root() / f"{parts[1]}.json"
        if method == "POST" and parts[2:] == ["save"]:
            record = _object(body)
            self._merge_pools(record.pop("pools", None) or {})
            self._write(path, record)
            return api.CREATED, {"saved": parts[1]}
        if not path.is_file():
            return 404, {"error": "ジョブの結果が見つかりません"}
        if method == "DELETE" and len(parts) == 2:
            path.unlink()
            return api.OK, {"deleted": parts[1]}
        record = json.loads(path.read_text(encoding="utf-8"))
        if method == "POST" and parts[2:] == ["label"]:
            data = _object(body)
            record["job"].update(job_labels(data.get("name"), data.get("memo")))
            self._write(path, record)
            return api.OK, record["job"]
        if method != "GET":
            return None
        if len(parts) == 2:
            return api.OK, record["job"]
        if parts[2:] in (["values"], ["report"], ["build"]):
            result = record.get(parts[2])
            return (api.OK, result) if result is not None else (404, {"error": "この結果にはありません"})
        if parts[2:] == ["log"]:
            offset = int((query.get("offset") or ["0"])[0])
            return api.OK, {"text": record["log"][offset:], "offset": len(record["log"]), "status": record["job"]["status"]}
        return None

    def _job_root(self):
        return self.root / "gui_jobs"

    @staticmethod
    def _write(path, record):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    def _merge_pools(self, pools):
        """最適化で書き足されたローテーションのプール（`{ファイル名: 中身}`）を、今残してあるものに足す。"""
        from optimizer.rotation_pool import POOL_NAME, decode_pool, save_pool

        for name, text in pools.items():
            if not re.fullmatch(POOL_NAME + r"\.json", name):
                raise ValueError(f"プールの名前が正しくありません: {name}")
            save_pool(self.root / POOL_FOLDER / name, decode_pool(text))

    def _optimize(self, body):
        """最適化のジョブ。出発点の選び方は `App.start_optimize`（`server.py`）と同じ。"""
        spec = body.get("start_spec")
        if body.get("start_build"):
            spec = self.builds.load(body["start_build"])["spec"]
        if body.get("start_job"):
            path = self._job_root() / f"{body['start_job']}.json"
            build = json.loads(path.read_text(encoding="utf-8")).get("build") if path.is_file() else None
            if not build:
                raise ValueError("出発点にする最適化の結果が見つかりません")
            spec = build["spec"]
        elif spec is None:
            if not body.get("start_preset"):
                raise ValueError("出発点のビルドを選んでください")
            spec = builds.preset_build(body["start_preset"])["spec"]
        template = builds.spec_from_json(spec).template
        return self._job(api.optimize_job(body, "@JOB/input.pkl", template), spec, "input.pkl")

    def _values(self, prepare, body):
        return self._job(prepare(self, body, lambda spec: "@JOB/start.pkl"), body["spec"], "start.pkl")

    def _job(self, job, spec, start_file):
        """画面に見せるジョブ（`job`）と、`run_job` に渡す指定（`run`）。出発点（`start_file`）は回す側が書く。"""
        argv = [*job["argv"], *OUTPUTS[job["kind"]]]
        workers = None
        if "--workers" in argv:   # 並列の数は画面の側（`backend.js`）が決める
            index = argv.index("--workers")
            workers = int(argv[index + 1])
            del argv[index:index + 2]
        meta = {
            "id": time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6], "kind": job["kind"], "title": job["title"],
            "request": job["request"], "created": time.time(), "started": None, "finished": None,
            "has_values": False, "has_report": False, "has_result": False,
        }
        run = {"kind": job["kind"], "argv": argv, "files": job.get("files") or {}, "spec": spec,
               "start_file": start_file, "workers": workers}
        return {"job": meta, "run": run}


def _object(body):
    data = json.loads(body) if body else {}
    if not isinstance(data, dict):
        raise ValueError("リクエストの本文はオブジェクトにしてください")
    return data


# 並列の1回の受け渡しにまとめる仕事の数は、1つの Worker がこの回数で受け取り終わる程度にする
BUNDLES_PER_WORKER = 4


def _use_pool(pool):
    """計算を分ける Web Worker の集まり（`worker.mjs` の `Pool`）で `Evaluator.map` を回すようにし、並列の数を返す。

    Python は同期で書いてあるので、結果を待つ間 Python を止めておく仕組み（JSPI）が要る。無いブラウザでは
    1つの Worker のまま回す（結果は同じで、遅いだけ）。
    """
    from optimizer import evaluator

    evaluator.use_parallel(None)
    if pool is None:
        return 1
    from pyodide.ffi import can_run_sync, run_sync, to_js
    if not can_run_sync():
        return 1

    def run_all(fn, arguments):
        # 続きの仕事は同じビルドのことが多いので、続けて同じ Worker に渡す（ビルドの書き出しを使い回せる）
        size = max(1, -(-len(arguments) // (pool.size * BUNDLES_PER_WORKER)))
        bundles = [pickle.dumps((fn, arguments[i:i + size])) for i in range(0, len(arguments), size)]
        replies = run_sync(pool.run(to_js(bundles)))
        results = []
        for reply in replies:
            done, value = pickle.loads(reply.to_bytes())
            if not done:
                raise RuntimeError(value)
            results += value
        return results

    evaluator.use_parallel(run_all)
    return pool.size


def run_bundle(data):
    """`_use_pool` の仕事のまとまりを回す（計算を分ける側の Web Worker が呼ぶ）。返すのは pickle の (成功したか, 結果か例外の文)。"""
    try:
        fn, arguments = pickle.loads(data.to_bytes() if hasattr(data, "to_bytes") else data)
        return pickle.dumps((True, [fn(*args) for args in arguments]))
    except Exception:
        return pickle.dumps((False, traceback.format_exc()))


def run_job(text, folder="/tmp/job", pool=None):
    """`WebBackend._job` の `run` の JSON を回し、結果の JSON を返す（ログは標準出力）。ジョブ用の Web Worker が呼ぶ。

    結果は `{"ok", "version", "values", "report", "build", "pools"}`。`version` は計算した版、`build` は最適化の結果と出発点（`builds.job_build`）、`pools` は
    書き足されたローテーションのプール（`run["pools"]` が始めるときの中身。どちらも `{ファイル名: 中身}`）。
    """
    import imprint_values
    import module_values
    import optimize
    from optimizer.rotation_pool import pool_dir
    from optimizer.spec import save_spec
    from version import VERSION

    run = json.loads(text)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    pools = run.get("pools") or {}
    try:
        if pools:
            pool_dir().mkdir(parents=True, exist_ok=True)
        for name, content in pools.items():
            (pool_dir() / name).write_text(content, encoding="utf-8")
        save_spec(folder / run["start_file"], builds.spec_from_json(run["spec"]))
        for name, content in run["files"].items():
            (folder / name).write_text(content, encoding="utf-8")
        main = {
            "module_values": module_values.main, "imprint_values": imprint_values.main, "optimize": optimize.main,
        }[run["kind"]]
        workers = _use_pool(pool)
        print(f"並列 {workers}")
        argv = [str(folder / a[len("@JOB/"):]) if a.startswith("@JOB/") else a for a in run["argv"]]
        code = main([*argv, "--workers", str(workers)])
    except SystemExit as stop:
        code = stop.code
        if isinstance(code, str):
            print(code)
    except Exception:
        print(traceback.format_exc())
        code = 1
    result = {"ok": not code, "version": VERSION, "values": None, "report": None, "build": None, "pools": {}}
    if not code:
        result["report"] = (folder / "report.txt").read_text(encoding="utf-8")
        if run["kind"] == "optimize":
            result["build"] = builds.job_build(folder / "best.pkl", folder / "start.pkl")
            written = {path.name: path.read_text(encoding="utf-8") for path in pool_dir().glob("*.json")}
            result["pools"] = {name: content for name, content in written.items() if pools.get(name) != content}
        else:
            result["values"] = json.loads((folder / "values.json").read_text(encoding="utf-8"))
    return json.dumps(result, ensure_ascii=False)
