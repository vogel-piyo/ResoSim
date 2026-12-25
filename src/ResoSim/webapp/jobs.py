"""最適化などの長いジョブを別プロセスで回し、ログと結果をフォルダに書く。

1つのジョブは `results/gui_jobs/<id>/` に:

- `meta.json` … 指定・引数・状態（queued/running/succeeded/failed/cancelled/interrupted）・時刻・
  名前とメモ（`set_label`。後から付ける）
- `log.txt` … 標準出力と標準エラー（`optimize.py` のログそのまま）
- `report.txt` … 結果のレポート（`--out`）
- `best.pkl` … 最適解（`--save`。次のジョブの出発点・`gem_plan.py --spec` に使える）
- `values.json` … モジュール・映痕の価値表のジョブ（`module_values.py`/`imprint_values.py --json`）の結果
- `start.pkl` … 出発点（`--save-start`。最適化を始めた時点で書く。画面が結果との差を出すのに使う）

ジョブは `python gui.py --job optimize <optimize.py の引数>` として起動する（exe にまとめたときは
`ResoSim.exe --job optimize ...`）。`subprocess` で `optimize.py` を直接呼ばないのは、exe の中には
python も `optimize.py` も無いため。別プロセスにしてあるのは、最適化が全コアを使う
`ProcessPoolExecutor` を作るのと、中止のときにワーカーごとまとめて止められるようにするため
（POSIX はプロセスグループ、Windows は `taskkill /T`）。

同時に走らせるのは1つだけ（最適化は1つで全コアを使う）。実行中に始めたジョブは**待ち行列**に入り
（状態 `queued`）、前のジョブが終わると古いものから順に始まる。待っているジョブは中止（実行しない）・削除できる。
サーバーを閉じても待ち行列は残り、次にサーバーを起動したときに続きから始まる（実行中だったものは中断扱い）。
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from version import VERSION
from webapp.paths import is_frozen, read_text_retrying, write_text_atomic


ENTRY = Path(__file__).resolve().parents[1] / "gui.py"
RUNNING = "running"
QUEUED = "queued"
NAME_LIMIT = 100
MEMO_LIMIT = 2000
# ジョブの種類ごとの出力の引数（`@JOB/<名前>` はジョブのフォルダのファイル）
OUTPUTS = {
    "optimize": ("--out", "@JOB/report.txt", "--save", "@JOB/best.pkl", "--save-start", "@JOB/start.pkl"),
    "module_values": ("--out", "@JOB/report.txt", "--json", "@JOB/values.json"),
    "imprint_values": ("--out", "@JOB/report.txt", "--json", "@JOB/values.json"),
}
FLAG_FILES = {
    "has_report": "report.txt", "has_result": "best.pkl", "has_start": "start.pkl", "has_values": "values.json",
}
FILES = ("report.txt", "best.pkl", "start.pkl", "log.txt", "values.json", "current.json")
FINISHED = ("succeeded", "failed", "cancelled", "interrupted")


def job_command(kind, argv):
    """ジョブを起動するコマンド。ソースからなら `python -u gui.py --job ...`、exe なら exe 自身。"""
    if is_frozen():
        return [sys.executable, "--job", kind, *argv]
    return [sys.executable, "-u", str(ENTRY), "--job", kind, *argv]


def working_dir():
    return Path(sys.executable).resolve().parent if is_frozen() else ENTRY.parent


class JobError(Exception):
    """画面に出すエラー（`status` は HTTP の状態コード）。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def job_labels(name=None, memo=None):
    """ジョブに付ける名前とメモを確かめ、書き込む分だけの辞書にする（None は変えない）。"""
    labels = {}
    for key, value, limit in (("name", name, NAME_LIMIT), ("memo", memo, MEMO_LIMIT)):
        if value is None:
            continue
        if not isinstance(value, str):
            raise JobError("名前とメモは文字列にしてください")
        value = value.strip()
        if len(value) > limit:
            raise JobError(f"{'名前' if key == 'name' else 'メモ'}は{limit}文字までです")
        labels[key] = value
    return labels


class JobManager:

    def __init__(self, root, command=job_command):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.command = command
        self._lock = threading.Lock()
        self._processes = {}   # id → Popen
        self._cancelled = set()
        self._closing = False   # サーバーを閉じるところ（待ち行列を進めない）
        self._last_created = 0.0   # 作った時刻を必ず増やす（Windows では time.time() が続けて同じ値を返す）
        # 前回のサーバーが走らせたまま終わったジョブは、もう見張れないので中断扱いにする
        for meta in self._all_meta():
            if meta["status"] == RUNNING:
                meta["status"] = "interrupted"
                meta["finished"] = meta.get("finished") or time.time()
                self._write_meta(meta)
        # 待ち行列は前のサーバーから引き継いで続ける
        with self._lock:
            self._start_next()

    # ---- 読み出し -------------------------------------------------------
    def _dir(self, job_id):
        if not job_id or "/" in job_id or "\\" in job_id or job_id.startswith("."):
            raise JobError("ジョブの id が正しくありません", 404)
        path = self.root / job_id
        if not (path / "meta.json").is_file():
            raise JobError(f"ジョブが見つかりません: {job_id}", 404)
        return path

    def _all_meta(self):
        items = []
        for path in self.root.iterdir():
            meta_file = path / "meta.json"
            if meta_file.is_file():
                try:
                    items.append(json.loads(read_text_retrying(meta_file)))
                except (OSError, ValueError):
                    continue
        return items

    def _write_meta(self, meta):
        path = self.root / meta["id"] / "meta.json"
        write_text_atomic(path, json.dumps(meta, ensure_ascii=False, indent=2))

    @staticmethod
    def _flags(meta, path):
        meta.setdefault("kind", "optimize")
        for key, name in FLAG_FILES.items():
            meta[key] = (path / name).is_file()
        return meta

    def get(self, job_id):
        path = self._dir(job_id)
        return self._flags(json.loads(read_text_retrying(path / "meta.json")), path)

    def list(self):
        items = sorted(self._all_meta(), key=lambda m: m["created"], reverse=True)
        for meta in items:
            self._flags(meta, self.root / meta["id"])
        return items

    def running(self):
        with self._lock:
            return next(iter(self._processes), None)

    def queued(self):
        """待ち行列のジョブの id（始まる順）。"""
        items = [m for m in self._all_meta() if m["status"] == QUEUED]
        return [m["id"] for m in sorted(items, key=lambda m: m["created"])]

    def read_log(self, job_id, offset=0):
        """`offset` バイト目からのログ。行の途中（文字の途中）で切らないよう、最後の改行までを返す。"""
        path = self._dir(job_id) / "log.txt"
        if not path.is_file():
            return "", offset
        with open(path, "rb") as handle:
            handle.seek(max(0, int(offset)))
            data = handle.read()
        finished = self.get(job_id)["status"] not in (RUNNING, QUEUED)
        if not finished:
            cut = data.rfind(b"\n") + 1
            data = data[:cut]
        return data.decode("utf-8", errors="replace"), offset + len(data)

    def file(self, job_id, name):
        if name not in FILES:
            raise JobError("そのファイルは読めません", 404)
        path = self._dir(job_id) / name
        if not path.is_file():
            raise JobError(f"{name} はまだありません", 404)
        return path

    # ---- 起動・中止 -----------------------------------------------------
    def start(self, kind, argv, request, title, outputs=True, files=None):
        """ジョブを作って meta を返す。ほかのジョブが実行中（か待ち行列がある）なら待ち行列に入れる。

        `outputs` なら種類ごとの出力（`OUTPUTS`）の引数を足す。`files`（ファイル名 → 中身の文字列）は
        ジョブのフォルダに書いておく。引数の `@JOB/<名前>` はそのフォルダのファイルのパスに置き換わる。
        """
        with self._lock:
            job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
            path = self.root / job_id
            path.mkdir(parents=True)
            for name, content in (files or {}).items():
                (path / name).write_text(content, encoding="utf-8")
            full = [
                str(path / a[len("@JOB/"):]) if isinstance(a, str) and a.startswith("@JOB/") else a
                for a in argv
            ]
            if outputs:
                full += [
                    a if not a.startswith("@JOB/") else str(path / a[len("@JOB/"):])
                    for a in OUTPUTS.get(kind, ())
                ]
            created = max(time.time(), self._last_created + 1e-6)
            self._last_created = created
            meta = {
                "id": job_id, "kind": kind, "title": title, "request": request,
                "argv": full, "status": QUEUED, "created": created, "started": None,
                "finished": None, "returncode": None, "pid": None,
            }
            self._write_meta(meta)
            if not self._processes:
                self._start_next()
            return self.get(job_id)

    def _start_next(self):
        """待ち行列の先頭を始める（`_lock` を持って呼ぶ）。起動できなかったものは失敗にして次へ。"""
        while not self._processes:
            ids = self.queued()
            if not ids:
                return
            meta = self.get(ids[0])
            for key in FLAG_FILES:
                meta.pop(key, None)
            try:
                self._launch(meta)
            except JobError:
                continue

    def _launch(self, meta):
        job_id = meta["id"]
        path = self.root / job_id
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        options = {}
        if os.name == "nt":
            options["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        else:
            options["start_new_session"] = True
        log = open(path / "log.txt", "wb")
        try:
            process = subprocess.Popen(
                self.command(meta["kind"], meta["argv"]), cwd=working_dir(), env=env,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **options,
            )
        except OSError as error:
            log.close()
            meta.update(status="failed", finished=time.time())
            self._write_meta(meta)
            raise JobError(f"ジョブを起動できませんでした: {error}", 500) from None
        # 待ち行列は次の版に引き継がれることがあるので、版は始めたときのものを残す
        meta.update(status=RUNNING, pid=process.pid, started=time.time(), version=VERSION)
        self._write_meta(meta)
        self._processes[job_id] = process
        threading.Thread(target=self._watch, args=(job_id, process, log), daemon=True).start()

    def _watch(self, job_id, process, log):
        code = process.wait()
        log.close()
        with self._lock:
            self._processes.pop(job_id, None)
            meta = self.get(job_id)
            if job_id in self._cancelled:
                meta["status"] = "cancelled"
            else:
                meta["status"] = "succeeded" if code == 0 else "failed"
            meta["returncode"] = code
            meta["finished"] = time.time()
            for key in FLAG_FILES:
                meta.pop(key, None)
            self._write_meta(meta)
            if not self._closing:
                self._start_next()

    def set_label(self, job_id, name=None, memo=None):
        """ジョブの名前とメモ（何の結果かを見分けるためのもの。計算には使わない）を書き、meta を返す。"""
        self._dir(job_id)
        with self._lock:
            meta = self.get(job_id)
            for key in FLAG_FILES:
                meta.pop(key, None)
            meta.update(job_labels(name, memo))
            self._write_meta(meta)
            return self.get(job_id)

    def cancel(self, job_id):
        """実行中のジョブを止める。待ち行列のジョブは実行せずに中止にする。"""
        with self._lock:
            process = self._processes.get(job_id)
            if process is None:
                meta = self.get(job_id)
                if meta["status"] != QUEUED:
                    raise JobError("このジョブは実行中でも待ち行列でもありません", 409)
                for key in FLAG_FILES:
                    meta.pop(key, None)
                meta.update(status="cancelled", finished=time.time())
                self._write_meta(meta)
                return
            self._cancelled.add(job_id)
        _terminate_tree(process)

    def delete(self, job_id):
        path = self._dir(job_id)
        with self._lock:
            if job_id in self._processes:
                raise JobError("実行中のジョブは削除できません。先に中止してください", 409)
            # 待ち行列のジョブもここで消す（ロックの中なので、消している途中に始まることはない）
            for item in path.iterdir():
                item.unlink()
            path.rmdir()

    def shutdown(self):
        """サーバーを閉じるときに実行中のジョブを止める（待ち行列はそのまま残す）。"""
        with self._lock:
            self._closing = True
            items = list(self._processes.items())
            self._cancelled.update(job_id for job_id, _ in items)
        for _, process in items:
            _terminate_tree(process)


def _terminate_tree(process):
    """ジョブのプロセスと、それが作ったワーカーをまとめて止める。"""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
