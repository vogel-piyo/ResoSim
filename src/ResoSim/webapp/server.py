"""ローカルの Web サーバー（標準ライブラリの `http.server`）。

画面（`static/`）と JSON の API を返す。`127.0.0.1` にだけ開き、ほかのサイトから勝手に
ジョブを起動されないよう、書き込みの API は独自ヘッダー `X-ResoSim: 1` を必須にしている
（独自ヘッダー付きのリクエストはブラウザが他サイトからは送らせない）。Host ヘッダーも
localhost/127.0.0.1 だけを受け付ける（DNS リバインディング対策）。

| メソッド | パス | 内容 |
|---|---|---|
| GET | `/api/options` | 画面の選択肢（`service.options`） |
| GET | `/api/jobs` | ジョブの一覧 |
| POST | `/api/jobs` | 最適化を始める（本文は画面の指定。`start_job` で前の結果から） |
| GET | `/api/jobs/<id>` | ジョブの状態 |
| GET | `/api/jobs/<id>/log?offset=N` | ログの続き |
| GET | `/api/jobs/<id>/report` | レポート（テキスト） |
| GET | `/api/jobs/<id>/download/<file>` | `best.pkl`・`report.txt`・`log.txt` のダウンロード |
| GET | `/api/jobs/<id>/build` | 最適解（と出発点・その差）を画面のビルドにしたもの（`builds.job_build`） |
| POST | `/api/jobs/<id>/label` | 名前とメモを付ける（`{"name"?, "memo"?}`） |
| POST | `/api/jobs/<id>/cancel` | 中止 |
| DELETE | `/api/jobs/<id>` | 削除 |
| GET | `/api/rotation_pools` | ローテーションのプールの名前と本数（`rotation_pool.pool_names`） |
| GET | `/api/build/preset?name=` | プリセットの出発点のビルド（`builds.preset_build`） |
| GET | `/api/build/catalog?template=` | ビルド編集の選択肢と配置（`builds.catalog`） |
| POST | `/api/build/evaluate` | 組めるかとステータス（本文はビルド） |
| POST | `/api/build/simulate` | 平均ダメージとスキル別の内訳（`{"spec": ビルド, "runs": 本数, "baseline"?: 比べるビルド}`） |
| POST | `/api/build/fit` | 表示値（最大HP など）から基礎値を逆算したビルド（`{"spec", "key", "target"}`） |
| POST | `/api/build/timeline` | 1本のシミュレーションの経過（`{"spec", "seed"}`。`timeline.timeline`） |
| POST | `/api/build/diff` | 2つのビルドの違い（`{"before", "after"}`。`builds.spec_diff`） |
| POST | `/api/build/pattern` | 心相投影を替えたビルド（`{"spec": ビルド, "pattern": id}`） |
| POST | `/api/build/oath_level` | 心相晶のレベルを替えたビルド（`{"spec": ビルド, "level": 1〜100 か null}`） |
| POST | `/api/build/removed_nodes` | 心相儀の外すノードを替えたビルド（`{"spec": ビルド, "removed": ["core", "refinement"] の一部}`） |
| GET/POST/DELETE | `/api/modules/inventory` | 手持ちのモジュール（POST の本文は `{"text": 書き出しの JSON}`） |
| GET | `/api/modules/conditions` | 価値表の状況と本数の選択肢 |
| POST | `/api/modules/values` | モジュールの価値表のジョブを始める（`{"spec", "preset"?, "runs", "conditions", "inventory", ...}`） |
| POST | `/api/imprints/values` | 映痕の価値表のジョブを始める（`{"spec", "preset"?, "runs"}`） |
| GET | `/api/jobs/<id>/values` | 価値表のジョブ（モジュール・映痕）の結果（`values.json`） |
| GET/POST | `/api/builds` | 保存したビルドの一覧／保存（`{"name", "spec", "preset", "condition"?, "id"?}`） |
| GET/DELETE | `/api/builds/<id>` | 読み込み／削除 |
| GET/POST | `/api/conditions` | 保存した最適化の条件の一覧／保存（`{"name", "condition", "id"?}`。`conditions.ConditionStore`） |
| GET/DELETE | `/api/conditions/<id>` | 読み込み／削除 |

最適化は `start_spec`（画面で編集中のビルド）か `start_build`（保存したビルドの id）を出発点にできる。
"""

import json
import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from webapp import builds, conditions, service
from webapp.modules import InventoryStore
from webapp.timeline import timeline
from webapp.jobs import JobError, JobManager
from webapp.paths import data_dir, jobs_dir, read_text_retrying, static_dir


ALLOWED_HOSTS = ("127.0.0.1", "localhost")
WRITE_HEADER = "X-ResoSim"


def _ignore_interrupt():
    """プールのワーカーは Ctrl+C を無視する（同じコンソールにいるので Ctrl+C が届き、先に死ぬと
    サーバーを止めるときにプールが `OSError: handle is closed` を出す。止めるのはサーバーの側）。"""
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)


class App:
    """サーバーが共有する状態（ジョブの管理と、一度だけ作る選択肢）。"""

    def __init__(self, jobs=None, store=None, parallel=True, inventory=None, condition_store=None):
        self.jobs = jobs or JobManager(jobs_dir())
        self.builds = store or builds.BuildStore(data_dir() / "gui_builds")
        self.conditions = condition_store or conditions.ConditionStore(data_dir() / "gui_conditions")
        self.inventory = inventory or InventoryStore(data_dir() / "gui_modules")
        self._options = None
        self._options_lock = threading.Lock()
        self._catalogs = {}
        self._parallel = parallel
        self._pool = None
        self._pool_lock = threading.Lock()

    def pool(self):
        """シミュレーションを seed で分けて回すプロセスプール（最初に使うときに作る）。"""
        if not self._parallel:
            return None
        with self._pool_lock:
            if self._pool is None:
                import multiprocessing
                from concurrent.futures import ProcessPoolExecutor

                self._pool = ProcessPoolExecutor(
                    mp_context=multiprocessing.get_context("spawn"), initializer=_ignore_interrupt,
                )
            return self._pool

    def close(self):
        self.jobs.shutdown()
        if self._pool is not None:
            self._pool.shutdown(cancel_futures=True)

    def catalog(self, name):
        with self._options_lock:
            if name not in self._catalogs:
                self._catalogs[name] = builds.catalog(name)
            return self._catalogs[name]

    def options(self):
        with self._options_lock:
            if self._options is None:
                self._options = service.options()
            return self._options

    def _new_start_path(self):
        import uuid
        folder = data_dir() / "gui_starts"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{uuid.uuid4().hex}.pkl"

    def _start_file(self, spec):
        """画面のビルドを `--start` が読む pickle にする。"""
        path = self._new_start_path()
        try:
            self.builds.write_pickle(spec, path)
        except ValueError as error:
            raise JobError(str(error)) from None
        return path

    def start_module_values(self, body):
        """モジュールの価値表（と手持ちからの選定）をジョブで回す。本文は `{"spec", "preset"?, "runs", ...}`。"""
        spec = body.get("spec")
        try:
            parsed = builds.spec_from_json(spec)
            items = builds.module_items_from_json(spec.get("module_items") or [])
        except (ValueError, AttributeError) as error:
            raise JobError(str(error)) from None
        if not items:
            raise JobError("モジュールを個体で入力してから回してください（今の一式との比較に使います）")
        preset = body.get("preset") or service.preset_for_template(parsed.template)
        files = {"current.json": json.dumps(builds.module_items_to_json(items), ensure_ascii=False)}
        inventory = None
        if body.get("inventory"):
            if not self.inventory.exists():
                raise JobError("手持ちのモジュールがまだ読み込まれていません")
            # 待ち行列にいる間に手持ちを読み込み直しても変わらないよう、今の手持ちをジョブに写す
            files["inventory.json"] = read_text_retrying(self.inventory.path)
            inventory = "@JOB/inventory.json"
        try:
            argv = service.module_values_argv(
                {**body, "preset": preset}, self._start_file(spec), parsed.allies, inventory,
            )
        except ValueError as error:
            raise JobError(str(error)) from None
        title = f"モジュールの価値表（{body.get('label') or preset}）" + ("・手持ちから選ぶ" if inventory else "")
        request = {k: v for k, v in body.items() if k != "spec"}
        request["preset"] = preset
        return self.jobs.start("module_values", argv, request, title, files=files)

    def start_imprint_values(self, body):
        """映痕の価値表をジョブで回す。本文は `{"spec", "preset"?, "runs", "label"?}`。"""
        spec = body.get("spec")
        try:
            parsed = builds.spec_from_json(spec)
        except (ValueError, AttributeError) as error:
            raise JobError(str(error)) from None
        if not parsed.imprints:
            raise JobError("映痕を着けていないビルドです（S4 の心相儀で映痕を着けてから回してください）")
        preset = body.get("preset") or service.preset_for_template(parsed.template)
        try:
            argv = service.imprint_values_argv({**body, "preset": preset}, self._start_file(spec))
        except ValueError as error:
            raise JobError(str(error)) from None
        title = f"映痕の価値表（{body.get('label') or preset}）"
        request = {k: v for k, v in body.items() if k != "spec"}
        request["preset"] = preset
        return self.jobs.start("imprint_values", argv, request, title)

    def start_optimize(self, body):
        """最適化のジョブを始める。出発点は `start_job`（前の結果）・`start_build`（保存したビルド）・
        `start_spec`（画面のビルド）・`start_preset`（プリセットの出発点）のどれか。条件は `scope` と値（プリセットを見ない）。"""
        from optimizer.spec import load_spec, save_spec

        start_job = body.get("start_job")
        start_spec = body.get("start_spec")
        start_preset = body.get("start_preset")
        if body.get("start_build"):
            start_spec = self.builds.load(body["start_build"])["spec"]
        try:
            if start_job:
                start_file = self.jobs.file(start_job, "best.pkl")
            elif start_spec is not None:
                # 画面のビルドを `optimize.py --start` が読む pickle にしてから渡す
                start_file = self._start_file(start_spec)
            elif start_preset:
                from optimizer.presets import PRESETS
                if start_preset not in PRESETS:
                    raise JobError(f"プリセットが不明です: {start_preset}")
                start_file = self._new_start_path()
                save_spec(start_file, PRESETS[start_preset].start)
            else:
                raise JobError("出発点のビルドを選んでください")
            start_template = load_spec(start_file).template
            argv = service.optimize_argv(body, start_file=start_file, start_template=start_template)
        except (ValueError, OSError) as error:
            raise JobError(str(error)) from None
        try:
            title = service.scope_info(body.get("scope"))["label"]
        except ValueError:
            title = "最適化"
        if body.get("condition_label"):
            # 保存した最適化の条件で回したときは、その名前を先に出す
            title = f"{body['condition_label']}：{title}"
        if start_job:
            title += f"（{start_job} の結果から）"
        elif start_spec is not None:
            title += f"（{body.get('start_label') or '編集したビルド'}から）"
        else:
            title += f"（プリセット {start_preset} の出発点から）"
        request = {k: v for k, v in body.items() if k != "start_spec"}
        return self.jobs.start("optimize", argv, request, title)


def make_handler(app):

    class Handler(BaseHTTPRequestHandler):
        server_version = "ResoSim"

        def log_message(self, format, *args):   # 端末をアクセスログで埋めない
            pass

        # ---- 応答 ------------------------------------------------------
        def _send(self, status, body, content_type, headers=()):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in headers:
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data, status=HTTPStatus.OK):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _error(self, status, message):
            self._json({"error": message}, status)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError:
                raise JobError("リクエストの本文が JSON ではありません") from None
            if not isinstance(data, dict):
                raise JobError("リクエストの本文はオブジェクトにしてください")
            return data

        def _host_ok(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ALLOWED_HOSTS

        # ---- 振り分け --------------------------------------------------
        def _dispatch(self, method):
            if not self._host_ok():
                return self._error(HTTPStatus.FORBIDDEN, "localhost からだけ使えます")
            if method in ("POST", "DELETE") and self.headers.get(WRITE_HEADER) != "1":
                return self._error(HTTPStatus.FORBIDDEN, f"{WRITE_HEADER} ヘッダーが必要です")
            url = urlparse(self.path)
            parts = [p for p in url.path.split("/") if p]
            try:
                if not parts or parts[0] != "api":
                    if method != "GET":
                        return self._error(HTTPStatus.METHOD_NOT_ALLOWED, "GET だけです")
                    return self._static(parts)
                return self._api(method, parts[1:], parse_qs(url.query))
            except JobError as error:
                return self._error(error.status, str(error))
            except Exception as error:   # 画面に原因を出す（ローカル専用なので詳細を隠さない）
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(error).__name__}: {error}")

        def _static(self, parts):
            root = static_dir().resolve()
            path = (root / "/".join(parts or ["index.html"])).resolve()
            if root not in path.parents or not path.is_file():
                return self._error(HTTPStatus.NOT_FOUND, "見つかりません")
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type.endswith("javascript"):
                content_type += "; charset=utf-8"
            self._send(HTTPStatus.OK, path.read_bytes(), content_type)

        def _build_api(self, method, parts, query):
            def arg(name):
                value = (query.get(name) or [None])[0]
                if not value:
                    raise JobError(f"{name} を指定してください")
                return value

            try:
                if parts == ["preset"] and method == "GET":
                    return self._json(builds.preset_build(arg("name")))
                if parts == ["catalog"] and method == "GET":
                    return self._json(app.catalog(arg("template")))
                if parts == ["evaluate"] and method == "POST":
                    return self._json(builds.evaluate(self._body().get("spec")))
                if parts == ["simulate"] and method == "POST":
                    body = self._body()
                    return self._json(builds.simulate(
                        body.get("spec"), body.get("runs", 32), app.pool(), baseline=body.get("baseline"),
                    ))
                if parts == ["fit"] and method == "POST":
                    body = self._body()
                    return self._json(builds.fit_base_stat(body.get("spec"), body.get("key"), body.get("target")))
                if parts == ["timeline"] and method == "POST":
                    body = self._body()
                    return self._json(timeline(body.get("spec"), body.get("seed") or 0))
                if parts == ["diff"] and method == "POST":
                    body = self._body()
                    return self._json(builds.spec_diff(body.get("before"), body.get("after")))
                if parts == ["pattern"] and method == "POST":
                    body = self._body()
                    return self._json({"spec": builds.change_pattern(body.get("spec"), body.get("pattern"))})
                if parts == ["oath_level"] and method == "POST":
                    body = self._body()
                    return self._json({"spec": builds.change_oath_level(body.get("spec"), body.get("level"))})
                if parts == ["removed_nodes"] and method == "POST":
                    body = self._body()
                    return self._json({"spec": builds.change_removed_nodes(body.get("spec"), body.get("removed"))})
            except ValueError as error:
                raise JobError(str(error)) from None
            return self._error(HTTPStatus.NOT_FOUND, "API が見つかりません")

        def _builds_api(self, method, parts):
            try:
                if not parts:
                    if method == "GET":
                        return self._json({"builds": app.builds.list()})
                    if method == "POST":
                        body = self._body()
                        saved = app.builds.save(
                            body.get("name"), body.get("spec"), body.get("preset"), body.get("id"),
                            condition=body.get("condition"),
                        )
                        return self._json(saved, HTTPStatus.CREATED)
                if len(parts) == 1:
                    if method == "GET":
                        return self._json({"id": parts[0], **builds.saved_build(app.builds, parts[0])})
                    if method == "DELETE":
                        app.builds.delete(parts[0])
                        return self._json({"deleted": parts[0]})
            except ValueError as error:
                raise JobError(str(error)) from None
            return self._error(HTTPStatus.NOT_FOUND, "API が見つかりません")

        def _conditions_api(self, method, parts):
            try:
                if not parts:
                    if method == "GET":
                        return self._json({"conditions": app.conditions.list()})
                    if method == "POST":
                        body = self._body()
                        saved = app.conditions.save(body.get("name"), body.get("condition"), body.get("id"))
                        return self._json(saved, HTTPStatus.CREATED)
                if len(parts) == 1:
                    if method == "GET":
                        return self._json({"id": parts[0], **app.conditions.load(parts[0])})
                    if method == "DELETE":
                        app.conditions.delete(parts[0])
                        return self._json({"deleted": parts[0]})
            except ValueError as error:
                raise JobError(str(error)) from None
            return self._error(HTTPStatus.NOT_FOUND, "API が見つかりません")

        def _modules_api(self, method, parts):
            try:
                if parts == ["inventory"]:
                    if method == "GET":
                        return self._json(app.inventory.load())
                    if method == "POST":
                        return self._json(app.inventory.save(self._body().get("text") or ""))
                    if method == "DELETE":
                        app.inventory.delete()
                        return self._json({"deleted": True})
                if parts == ["conditions"] and method == "GET":
                    return self._json({"conditions": service.module_conditions(),
                                       "runs": list(service.MODULE_RUN_CHOICES)})
                if parts == ["values"] and method == "POST":
                    return self._json(app.start_module_values(self._body()), HTTPStatus.CREATED)
            except ValueError as error:
                raise JobError(str(error)) from None
            return self._error(HTTPStatus.NOT_FOUND, "API が見つかりません")

        def _imprints_api(self, method, parts):
            if parts == ["values"] and method == "POST":
                return self._json(app.start_imprint_values(self._body()), HTTPStatus.CREATED)
            return self._error(HTTPStatus.NOT_FOUND, "API が見つかりません")

        def _api(self, method, parts, query):
            jobs = app.jobs
            if parts[:1] == ["imprints"]:
                return self._imprints_api(method, parts[1:])
            if parts[:1] == ["modules"]:
                return self._modules_api(method, parts[1:])
            if parts[:1] == ["build"]:
                return self._build_api(method, parts[1:], query)
            if parts[:1] == ["builds"]:
                return self._builds_api(method, parts[1:])
            if parts[:1] == ["conditions"]:
                return self._conditions_api(method, parts[1:])
            if parts == ["options"] and method == "GET":
                return self._json(app.options())
            if parts == ["rotation_pools"] and method == "GET":
                from optimizer.rotation_pool import pool_names
                return self._json({"pools": pool_names()})
            if parts == ["jobs"]:
                if method == "GET":
                    return self._json({"jobs": jobs.list(), "running": jobs.running(), "queued": jobs.queued()})
                if method == "POST":
                    return self._json(app.start_optimize(self._body()), HTTPStatus.CREATED)
            if len(parts) >= 2 and parts[0] == "jobs":
                job_id, rest = parts[1], parts[2:]
                if not rest:
                    if method == "GET":
                        return self._json(jobs.get(job_id))
                    if method == "DELETE":
                        jobs.delete(job_id)
                        return self._json({"deleted": job_id})
                if rest == ["log"] and method == "GET":
                    offset = int((query.get("offset") or ["0"])[0])
                    text, offset = jobs.read_log(job_id, offset)
                    return self._json({"text": text, "offset": offset, "status": jobs.get(job_id)["status"]})
                if rest == ["report"] and method == "GET":
                    text = jobs.file(job_id, "report.txt").read_text(encoding="utf-8")
                    return self._send(HTTPStatus.OK, text.encode("utf-8"), "text/plain; charset=utf-8")
                if len(rest) == 2 and rest[0] == "download" and method == "GET":
                    path = jobs.file(job_id, rest[1])
                    return self._send(
                        HTTPStatus.OK, path.read_bytes(), "application/octet-stream",
                        headers=[("Content-Disposition", f'attachment; filename="{job_id}-{rest[1]}"')],
                    )
                if rest == ["values"] and method == "GET":
                    text = jobs.file(job_id, "values.json").read_text(encoding="utf-8")
                    return self._send(HTTPStatus.OK, text.encode("utf-8"), "application/json; charset=utf-8")
                if rest == ["build"] and method == "GET":
                    best = jobs.file(job_id, "best.pkl")
                    try:
                        start = jobs.file(job_id, "start.pkl")
                    except JobError:
                        start = None
                    return self._json({"id": job_id, **builds.job_build(best, start)})
                if rest == ["label"] and method == "POST":
                    body = self._body()
                    return self._json(jobs.set_label(job_id, body.get("name"), body.get("memo")))
                if rest == ["cancel"] and method == "POST":
                    jobs.cancel(job_id)
                    return self._json({"cancelled": job_id})
            return self._error(HTTPStatus.NOT_FOUND, "API が見つかりません")

        def do_GET(self):
            self._dispatch("GET")

        def do_HEAD(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_DELETE(self):
            self._dispatch("DELETE")

    return Handler


def make_server(port=8000, app=None):
    """`127.0.0.1:port` のサーバーを作る（`port=0` なら空いているポート）。"""
    app = app or App()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    server.daemon_threads = True
    server.app = app
    return server
