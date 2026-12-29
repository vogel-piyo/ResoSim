"""ResoSim の GUI（ローカルの Web アプリ）。

    cd src/ResoSim
    python gui.py                 # サーバーを起動してブラウザで開く（http://127.0.0.1:8000）
    python gui.py --port 8123     # ポートを指定（0 なら空いているポート）
    python gui.py --no-browser    # ブラウザを開かない
    python gui.py --window        # pywebview のウィンドウで開く（pip install pywebview。無ければブラウザ）

中身は `webapp/`（`server.py`＝HTTP、`service.py`＝選択肢と引数、`jobs.py`＝別プロセスのジョブ）。
GUI の起動部分以外は標準ライブラリだけで動く。pywebview はウィンドウで表示したいときだけ使う。

`--job <種類> <引数...>` はジョブのプロセスの入口（`webapp/jobs.py` が起動する。人が使うものではない）。
exe にまとめたときも同じ exe がこの形でジョブを起動するので、`subprocess` で `optimize.py` を呼ばない。

exe（`python build_exe.py` で作る `dist/ResoSim/ResoSim.exe`）は引数なしで起動すると、pywebview の
ウィンドウで開く（閉じるとサーバーもジョブの見張りも止まる）。`--browser` でブラウザで開く。
"""

import multiprocessing
import sys
from pathlib import Path

# `python src/ResoSim/gui.py` のようにどこから起動しても、ルート相対の import が通るようにする
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _restore_stdio():
    """ジョブのプロセスの標準出力・標準エラーを、ログのファイルへ UTF-8 で書けるようにする。

    コンソールの無い exe では `sys.stdout`/`sys.stderr` が None になりうるので、起動時につながれた
    ハンドルを開き直す（開けなければ None のまま。`print` は None なら何もしない）。
    """
    for name, fd in (("stdout", 1), ("stderr", 2)):
        stream = getattr(sys, name)
        if stream is None:
            try:
                setattr(sys, name, open(fd, "w", encoding="utf-8", buffering=1, closefd=False))
            except OSError:
                pass
        elif hasattr(stream, "reconfigure"):
            # ログは UTF-8 で読む。exe は環境変数 PYTHONIOENCODING を見ず cp932 で書こうとする
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def run_job(kind, argv):
    _restore_stdio()
    try:
        return _run_job(kind, argv)
    except SystemExit:
        raise
    except BaseException:
        # コンソールの無い exe は未処理の例外をダイアログで出して止まるので、ログに書いて終わる
        import traceback
        traceback.print_exc()
        return 1


def _run_job(kind, argv):
    if kind == "optimize":
        import optimize
        return optimize.main(argv)
    if kind == "imprint_values":
        import imprint_values
        return imprint_values.main(argv)
    if kind == "module_values":
        import module_values
        return module_values.main(argv)
    print(f"Unknown job: {kind}", file=sys.stderr)
    return 2


def _running_instance(port):
    """`port` で動いている ResoSim の GUI のバージョン。動いていなければ None、バージョンが分からなければ ""。"""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1) as response:
            if b"ResoSim" not in response.read(4096):
                return None
    except (OSError, ValueError):
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/options", timeout=30) as response:
            return str(json.load(response).get("version") or "")
    except (OSError, ValueError):
        return ""


OTHER_VERSION_MESSAGE = (
    "別の版の ResoSim（{running}）が動いています。この ResoSim は v{version} です。\n\n"
    "同じポートでは1つしか動かせないので、このまま開くと {running} の画面になります。"
    "動いている ResoSim のウィンドウを閉じる（見つからなければタスクマネージャーで ResoSim.exe を終了する）か、"
    "ブラウザで開いていたなら、それを起動したコンソールで止めてから、開き直してください。"
)


WINDOW_FAILED_MESSAGE = (
    "ResoSim のウィンドウを開けなかったので、ブラウザで開きました。\n"
    "このメッセージを閉じると ResoSim は止まります（使い終わるまで閉じないでください）。\n\n"
    "ダウンロードした zip を展開すると、Windows がファイルをブロックすることがあり、"
    "そのときウィンドウを開けません。直すには、zip を右クリック →「プロパティ」→「許可する」に"
    "チェックしてから展開し直すか、展開したフォルダで PowerShell を開いて\n"
    "Get-ChildItem -Recurse | Unblock-File\n"
    "を実行してください。\n\n"
    "エラー: {error}"
)


CLOSE_UNSAVED_MESSAGE = "編集中のビルドに、保存していない変更があります。閉じると変更は消えます。"
CLOSE_RUNNING_MESSAGE = (
    "計算（最適化・価値表）を実行中です。閉じると中止され、続きからは再開できません。"
    "待ち行列のものは残り、次に起動したときに始まります。"
)
CLOSE_CHOICE_MESSAGE = "このまま閉じるなら「OK」、画面に戻るなら「キャンセル」を押してください。"


def close_message(unsaved, running):
    """閉じるときに確かめる文。確かめることが無ければ None。"""
    reasons = [text for needed, text in ((running, CLOSE_RUNNING_MESSAGE), (unsaved, CLOSE_UNSAVED_MESSAGE)) if needed]
    return "\n\n".join([*reasons, CLOSE_CHOICE_MESSAGE]) if reasons else None


class WindowApi:
    """ウィンドウの中の画面（`static/build.js`）が `window.pywebview.api` として呼ぶもの。"""

    def __init__(self, job_running=None):
        # `_` で始まるものは画面に公開されない
        self._window = None
        self._unsaved = False
        self._job_running = job_running or (lambda: False)

    def set_unsaved(self, unsaved):
        """保存していない変更があるか。あれば閉じるときに確かめる（`_on_closing`）。

        閉じるところで画面に尋ねると、画面を動かしているスレッドを待って止まるので、変わるたびに知らせてもらう。
        """
        self._unsaved = bool(unsaved)

    def _on_closing(self):
        """閉じる直前に pywebview が呼ぶ。この後 `confirm_close` が真なら、pywebview が文を出して確かめる。"""
        message = close_message(self._unsaved, self._job_running())
        self._window.confirm_close = message is not None
        if message is not None:
            self._window.localization["global.quitConfirmation"] = message


def _open_window(url, job_running=None):
    """pywebview のウィンドウで開き、閉じるまで待つ。開けなければ False（pywebview が無い・Windows がブロックした）。

    `job_running()` は、閉じると中止になるジョブがあるか（閉じるときに確かめる）。
    """
    try:
        import webview
    except ImportError:
        print("pywebview が無いのでブラウザで開きます（pip install pywebview）", flush=True)
        return False
    # pywebview は既定でダウンロード（best.pkl・report.txt のリンク）を黙って止める。許すと保存のダイアログが出る
    webview.settings["ALLOW_DOWNLOADS"] = True
    # GitHub へのリンク（target="_blank"）はウィンドウの中ではなく、いつものブラウザで開く
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    # ウィンドウはメインスレッドで動かす。閉じたらサーバーとジョブも止める
    try:
        window_api = WindowApi(job_running)
        window = webview.create_window("ResoSim", url, width=1280, height=860, js_api=window_api)
        window_api._window = window
        window.events.closing += window_api._on_closing
        webview.start()
    except Exception as error:   # noqa: BLE001  .NET の DLL を読めない（ダウンロードしたファイルのブロック）など
        _open_window.error = f"{type(error).__name__}: {error}"
        print(f"ウィンドウを開けないのでブラウザで開きます: {_open_window.error}", flush=True)
        return False
    return True


_open_window.error = None


def _show_message(text):
    """Windows のメッセージボックスを出し、閉じるまで待つ（コンソールの無い exe で止める手段になる）。"""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, "ResoSim", 0x40)   # MB_ICONINFORMATION


def main(argv):
    args = list(argv)
    if args[:1] == ["--job"]:
        return run_job(args[1], args[2:])

    def option(name, default=None):
        if name in args:
            index = args.index(name)
            value = args[index + 1]
            del args[index:index + 2]
            return value
        return default

    from paths import is_frozen

    port = int(option("--port", "8000"))
    browser = "--no-browser" not in args
    # exe はコンソールが無いので、既定はウィンドウ（閉じれば止まる）
    window = "--window" in args or (is_frozen() and browser and "--browser" not in args)

    running = _running_instance(port) if port else None
    if running is not None:
        # もう起動している（同じ results/ を2つのサーバーで見張ると、走っているジョブを中断扱いにしてしまう）
        url = f"http://127.0.0.1:{port}/"
        from version import VERSION
        if running != VERSION:
            # 別の版（古い版を閉じ忘れた）なら開かずに知らせる。開くと古い版の画面になる
            message = OTHER_VERSION_MESSAGE.format(running=f"v{running}" if running else "版の分からないもの", version=VERSION)
            print(message, file=sys.stderr, flush=True)
            if is_frozen() and sys.platform == "win32":
                _show_message(message)
            return 1
        print(f"ResoSim GUI はもう起動しています: {url}", flush=True)
        # 閉じてもジョブは止まらない（サーバーは別のプロセス）ので、実行中かは確かめない
        if not (window and _open_window(url)) and browser:
            import webbrowser
            webbrowser.open(url)
        return 0

    import threading
    from webapp.server import make_server

    try:
        server = make_server(port)
    except OSError:
        # 別のアプリがポートを使っている
        server = make_server(0)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"ResoSim GUI: {url}  （止めるには Ctrl+C）", flush=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if window and _open_window(url, lambda: server.app.jobs.running() is not None):
            return 0
        if browser:
            import webbrowser
            webbrowser.open(url)
        if window and is_frozen() and sys.platform == "win32":
            # exe はコンソールが無く Ctrl+C で止められないので、メッセージボックスを閉じたら止める
            _show_message(WINDOW_FAILED_MESSAGE.format(error=_open_window.error or "pywebview がありません"))
            return 0
        # Windows では待ち時間なしの join は Ctrl+C で起きないので、短く区切って待つ
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        print("止めています…", flush=True)
    finally:
        server.app.close()
        server.shutdown()
    return 0


if __name__ == "__main__":
    # exe（PyInstaller）で ProcessPoolExecutor のワーカーが GUI をもう一度起動しないように
    multiprocessing.freeze_support()
    sys.exit(main(sys.argv[1:]))
