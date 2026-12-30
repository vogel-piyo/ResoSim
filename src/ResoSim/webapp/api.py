"""画面の API のうち、ジョブを使わないものと、ジョブの組み立て（HTTP に依存しない）。

exe・ソースの GUI（`server.py`。HTTP で受ける）と Web 版（`web_backend.py`。ブラウザの中の Pyodide で受ける）が
同じ `handle` を呼ぶ。API の一覧は `server.py` の docstring。
"""

import json
import threading

from webapp import builds, service, share
from webapp.paths import read_text_retrying


OK = 200
CREATED = 201


class Core:
    """保存したビルド・条件・手持ちのモジュールと、一度だけ作る選択肢。"""

    def __init__(self, store, condition_store, inventory):
        self.builds = store
        self.conditions = condition_store
        self.inventory = inventory
        self._options = None
        self._options_lock = threading.Lock()
        self._catalogs = {}

    def pool(self):
        """シミュレーションを seed で分けて回すプール（無ければ None＝1つで回す）。"""
        return None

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


def handle(core, method, parts, query, body):
    """`/api/` の後ろを `/` で分けた `parts` を処理し、`(状態コード, データ)` を返す。ここに無い API なら None。

    `query` は `parse_qs` の形、`body()` はリクエストの本文（辞書）を返す関数。画面に出すエラーは ValueError。
    """
    if parts == ["options"] and method == "GET":
        return OK, core.options()
    if parts == ["rotation_pools"] and method == "GET":
        from optimizer.rotation_pool import pool_names
        return OK, {"pools": pool_names()}
    group = {"build": _build, "builds": _builds, "conditions": _conditions, "modules": _modules}.get(
        parts[0] if parts else None)
    return group(core, method, parts[1:], query, body) if group else None


def _build(core, method, parts, query, body):
    def arg(name):
        value = (query.get(name) or [None])[0]
        if not value:
            raise ValueError(f"{name} を指定してください")
        return value

    if method == "GET":
        if parts == ["preset"]:
            return OK, builds.preset_build(arg("name"))
        if parts == ["catalog"]:
            return OK, core.catalog(arg("template"))
        return None
    if method != "POST" or len(parts) != 1:
        return None
    name = parts[0]
    if name == "evaluate":
        return OK, builds.evaluate(body().get("spec"))
    if name == "open":
        return OK, builds.open_record(body())
    if name == "share":
        return OK, {"code": share.pack(body())}
    if name == "unshare":
        return OK, share.unpack(body().get("code"))
    if name == "simulate":
        data = body()
        return OK, builds.simulate(
            data.get("spec"), data.get("runs", 32), core.pool(), baseline=data.get("baseline"),
        )
    if name == "measure":
        return OK, {"measured": builds.measure_build(body().get("spec"))}
    if name == "check":
        data = body()
        return OK, builds.check_measurement(data.get("spec"), data.get("measured"))
    if name == "fit":
        data = body()
        return OK, builds.fit_base_stat(data.get("spec"), data.get("key"), data.get("target"))
    if name == "timeline":
        from webapp.timeline import timeline
        data = body()
        return OK, timeline(data.get("spec"), data.get("seed") or 0)
    if name == "diff":
        data = body()
        return OK, builds.spec_diff(data.get("before"), data.get("after"))
    if name == "pattern":
        data = body()
        return OK, {"spec": builds.change_pattern(data.get("spec"), data.get("pattern"))}
    if name == "oath_level":
        data = body()
        return OK, {"spec": builds.change_oath_level(data.get("spec"), data.get("level"))}
    if name == "removed_nodes":
        data = body()
        return OK, {"spec": builds.change_removed_nodes(data.get("spec"), data.get("removed"))}
    return None


def _builds(core, method, parts, query, body):
    if not parts:
        if method == "GET":
            return OK, {"builds": core.builds.list()}
        if method == "POST":
            data = body()
            return CREATED, core.builds.save(
                data.get("name"), data.get("spec"), data.get("preset"), data.get("id"),
                condition=data.get("condition"), measured=builds.measure_build(data.get("spec")),
            )
    if len(parts) == 2 and parts[1] == "measured" and method == "POST":
        return OK, {"measured": core.builds.update_measured(parts[0])}
    if len(parts) == 1:
        if method == "GET":
            return OK, {"id": parts[0], **builds.saved_build(core.builds, parts[0])}
        if method == "DELETE":
            core.builds.delete(parts[0])
            return OK, {"deleted": parts[0]}
    return None


def _conditions(core, method, parts, query, body):
    if not parts:
        if method == "GET":
            return OK, {"conditions": core.conditions.list()}
        if method == "POST":
            data = body()
            return CREATED, core.conditions.save(data.get("name"), data.get("condition"), data.get("id"))
    if len(parts) == 1:
        if method == "GET":
            return OK, {"id": parts[0], **core.conditions.load(parts[0])}
        if method == "DELETE":
            core.conditions.delete(parts[0])
            return OK, {"deleted": parts[0]}
    return None


def _modules(core, method, parts, query, body):
    if parts == ["inventory"]:
        if method == "GET":
            return OK, core.inventory.load()
        if method == "POST":
            return OK, core.inventory.save(body().get("text") or "")
        if method == "DELETE":
            core.inventory.delete()
            return OK, {"deleted": True}
    if parts == ["conditions"] and method == "GET":
        return OK, {"conditions": service.module_conditions(), "runs": list(service.MODULE_RUN_CHOICES)}
    return None


# ---- 最適化のジョブ ----------------------------------------------------------

def optimize_job(body, start_file, start_template):
    """最適化のジョブの指定（`JobManager.start` の引数の辞書）。

    `start_file` は `body` の出発点（`start_job`・`start_build`・`start_spec`・`start_preset` のどれか）を保存した
    ファイルの場所（`@JOB/<名前>` ならジョブのフォルダのファイル）、`start_template` はそのテンプレート。
    """
    argv = service.optimize_argv(body, start_file=start_file, start_template=start_template)
    title = service.scope_info(body.get("scope"))["label"]
    if body.get("condition_label"):
        # 保存した最適化の条件で回したときは、その名前を先に出す
        title = f"{body['condition_label']}：{title}"
    if body.get("start_job"):
        title += f"（{body['start_job']} の結果から）"
    elif body.get("start_build") or body.get("start_spec") is not None:
        title += f"（{body.get('start_label') or '編集したビルド'}から）"
    else:
        title += f"（プリセット {body['start_preset']} の出発点から）"
    request = {k: v for k, v in body.items() if k != "start_spec"}
    return {"kind": "optimize", "argv": argv, "request": request, "title": title}


# ---- 価値表のジョブ ----------------------------------------------------------
# どちらもジョブの指定（`JobManager.start` の引数の辞書）を返す。`start_file(画面のビルド)` は `--start` に渡す
# 出発点のファイルの場所を返す関数。引数の `@JOB/<名前>` はジョブのフォルダのファイルで、`files` はそこに置く中身。

def module_values_job(core, body, start_file):
    """モジュールの価値表（と手持ちからの選定）。本文は `{"spec", "preset"?, "runs", "label"?, ...}`。"""
    spec = body.get("spec")
    try:
        parsed = builds.spec_from_json(spec)
        items = builds.module_items_from_json(spec.get("module_items") or [])
    except AttributeError as error:
        raise ValueError(str(error)) from None
    if not items:
        raise ValueError("モジュールを個体で入力してから回してください（今の一式との比較に使います）")
    preset = body.get("preset") or service.preset_for_template(parsed.template)
    files = {"current.json": json.dumps(builds.module_items_to_json(items), ensure_ascii=False)}
    inventory = None
    if body.get("inventory"):
        if not core.inventory.exists():
            raise ValueError("手持ちのモジュールがまだ読み込まれていません")
        # 待ち行列にいる間に手持ちを読み込み直しても変わらないよう、今の手持ちをジョブに写す
        files["inventory.json"] = read_text_retrying(core.inventory.path)
        inventory = "@JOB/inventory.json"
    argv = service.module_values_argv({**body, "preset": preset}, start_file(spec), parsed.allies, inventory)
    title = f"モジュールの価値表（{body.get('label') or preset}）" + ("・手持ちから選ぶ" if inventory else "")
    return _values_job("module_values", argv, body, preset, title, files)


def imprint_values_job(core, body, start_file):
    """映痕の価値表。本文は `{"spec", "preset"?, "runs", "label"?}`。"""
    spec = body.get("spec")
    try:
        parsed = builds.spec_from_json(spec)
    except AttributeError as error:
        raise ValueError(str(error)) from None
    if not parsed.imprints:
        raise ValueError("映痕を着けていないビルドです（S4 の心相儀で映痕を着けてから回してください）")
    preset = body.get("preset") or service.preset_for_template(parsed.template)
    argv = service.imprint_values_argv({**body, "preset": preset}, start_file(spec))
    title = f"映痕の価値表（{body.get('label') or preset}）"
    return _values_job("imprint_values", argv, body, preset, title, None)


def _values_job(kind, argv, body, preset, title, files):
    request = {k: v for k, v in body.items() if k != "spec"}
    request["preset"] = preset
    return {"kind": kind, "argv": argv, "request": request, "title": title, "files": files}
