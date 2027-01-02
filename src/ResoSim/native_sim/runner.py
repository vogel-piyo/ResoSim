"""Rust の戦闘（`native/` の `resosim_native.dll`）を ctypes で呼ぶ。

`run_seeds_native(spec, seeds)` は `optimizer.evaluator.run_seeds` と同じ値（seed ごとの合計ダメージ）を返す。
Rust が振る舞いを知らない内容（まだ写していないイマジン・味方のバフなど）を含むビルドは None を返すので、
呼び出し側は Python で回す。DLL が無い・`RESOSIM_NATIVE=0` のときも None。

DLL の場所: 環境変数 `RESOSIM_NATIVE_DLL`、無ければリポジトリの `native/target/release/`、exe のときは exe の隣か
PyInstaller の展開先（`_internal/`。`build_exe.py` が DLL を入れる）。

**古い DLL は使わない**: DLL はビルドしたときの `native/src` の中身のハッシュを持つ（`native/build.rs`・
`resosim_source_hash`）。リポジトリの DLL（`native/target/release/`）を読むときは手元のソースのハッシュ（`source_hash`）と
比べ、違えば（ソースを更新してビルドし直していない）読まずに Python で回し、理由を `stale_reason` に残して警告する。
Python とずれた振る舞いで評価が回るのを防ぐため。exe は DLL を同時にビルドするので比べない。

**Web 版**（Pyodide）では DLL を読めないので、同じ Rust を WASM にしたものを呼ぶ関数を `use_backend` で渡す。
"""

import ctypes
import json
import os
import sys
from functools import lru_cache

from native_sim.export import export_spec

_HERE = os.path.dirname(os.path.abspath(__file__))
_NAMES = ("resosim_native.dll", "libresosim_native.so", "libresosim_native.dylib")


def _candidates():
    env = os.environ.get("RESOSIM_NATIVE_DLL")
    if env:
        yield env
    roots = [os.path.join(_HERE, "..", "..", "..", "native", "target", "release")]
    if getattr(sys, "frozen", False):
        roots.insert(0, os.path.dirname(sys.executable))
        if getattr(sys, "_MEIPASS", None):
            roots.insert(0, sys._MEIPASS)
    for root in roots:
        for name in _NAMES:
            yield os.path.join(root, name)


_SOURCE_DIR = os.path.join(_HERE, "..", "..", "..", "native", "src")
_REPO_RELEASE = os.path.normcase(os.path.abspath(os.path.join(_HERE, "..", "..", "..", "native", "target", "release")))

# 古い DLL を読まなかった理由（無ければ None）
stale_reason = None


def source_hash(root=_SOURCE_DIR):
    """`native/src` の中身のハッシュ（`native/build.rs` と同じ計算）。ソースが無ければ None。"""
    if not os.path.isdir(root):
        return None
    files = []
    for directory, _, names in os.walk(root):
        for name in names:
            path = os.path.join(directory, name)
            files.append((os.path.relpath(path, root).replace(os.sep, "/"), path))
    value = 0xcbf29ce484222325
    for name, path in sorted(files):
        with open(path, "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        for chunk in (name.encode("utf-8"), b"\0", data, b"\0"):
            for byte in chunk:
                value = ((value ^ byte) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def _stale(lib, path):
    """リポジトリの DLL が手元のソースからビルドしたものでなければ、その理由。"""
    if getattr(sys, "frozen", False):
        return None
    if os.path.normcase(os.path.dirname(os.path.abspath(path))) != _REPO_RELEASE:
        return None   # 環境変数で渡した DLL は比べない
    expected = source_hash()
    if expected is None:
        return None
    try:
        getter = lib.resosim_source_hash
    except AttributeError:
        return "DLL がソースのハッシュを持たない（古い DLL）"
    getter.restype = ctypes.c_char_p
    built = getter().decode("ascii")
    if built != expected:
        return f"DLL のソース {built} と手元のソース {expected} が違う"
    return None


# DLL の代わりに戦闘を回す関数（`use_backend`）
_backend = None


def use_backend(run):
    """DLL の代わりに `run(ビルドの JSON, seed の並びの JSON, 指定の JSON) -> (戻り値, 文字列)` で回す（None で戻す）。

    戻り値は `resosim_run_ex` と同じ（0 成功で文字列は結果の JSON、1 未対応、2 内部エラーで文字列はメッセージ）。
    """
    global _backend
    _backend = run


def library():
    """Rust の戦闘（`use_backend` で渡したものか、読み込んだ DLL。無ければ None）。"""
    return _backend or _load_library()


@lru_cache(maxsize=1)
def _load_library():
    """読み込んだ DLL（無ければ None。古い DLL も None）。"""
    global stale_reason
    if os.environ.get("RESOSIM_NATIVE", "1") == "0":
        return None
    for path in _candidates():
        if os.path.exists(path):
            lib = ctypes.CDLL(os.path.abspath(path))
            reason = _stale(lib, path)
            if reason is not None:
                stale_reason = f"{reason}。native/ で cargo build --release をやり直すまで Python で回します（遅い）"
                print(f"[ResoSim] Rust の戦闘を使いません: {stale_reason}", file=sys.stderr)
                return None
            lib.resosim_run.restype = ctypes.c_int
            lib.resosim_run.argtypes = (
                ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_double), ctypes.c_char_p, ctypes.c_size_t,
            )
            lib.resosim_run_ex.restype = ctypes.c_int
            lib.resosim_run_ex.argtypes = (
                ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t,
                ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_size_t),
                ctypes.c_char_p, ctypes.c_size_t,
            )
            lib.resosim_free.restype = None
            lib.resosim_free.argtypes = (ctypes.c_void_p, ctypes.c_size_t)
            return lib
    return None


class NativeError(RuntimeError):
    """Rust の側で起きた内部エラー（未対応ではない）。"""


# 最後に未対応だった理由（確かめる用）
last_unsupported = None


@lru_cache(maxsize=256)
def _exported(spec):
    return export_spec(spec).encode("utf-8")


def _run_backend(data, seeds, options):
    """`use_backend` の関数で回す（`run_json_ex` と同じ結果）。"""
    global last_unsupported
    code, text = _backend(data.decode("utf-8"), json.dumps(list(seeds)), json.dumps(options))
    if code == 1:
        last_unsupported = text
        return None
    if code != 0:
        raise NativeError(text)
    return json.loads(text)["runs"]


def run_json(data, seeds):
    """書き出した JSON（bytes）を seed ごとに回す。未対応なら None。"""
    global last_unsupported
    if _backend is not None:
        runs = _run_backend(data, seeds, {})
        return None if runs is None else [run["total"] for run in runs]
    lib = library()
    if lib is None:
        return None
    seeds = list(seeds)
    n = len(seeds)
    seed_array = (ctypes.c_uint64 * n)(*seeds)
    out = (ctypes.c_double * n)()
    err = ctypes.create_string_buffer(4096)
    code = lib.resosim_run(data, len(data), seed_array, n, out, err, len(err))
    if code == 1:
        last_unsupported = err.value.decode("utf-8", "replace")
        return None
    if code != 0:
        raise NativeError(err.value.decode("utf-8", "replace"))
    return list(out)


def run_json_ex(data, seeds, *, detail=False, probe=False, shadow=False, expected=False):
    """書き出した JSON（bytes）を seed ごとに回し、seed ごとの結果（辞書）の並びを返す。未対応なら None。

    辞書は `total`（合計）・`attacks`（攻撃の回数）と、`detail` なら `skills`（`[名前, ダメージ, 回数, 幸運の一撃の回数, ダメージのうち幸運の一撃の分]` の並び。
    最初に記録した順）、`probe` なら `probed`（使用が受理された押す/即押しの手の番号）、`shadow` なら
    `shadow_base`・`shadow`（影の評価の本来の合計と、影ごとの合計）。`expected` なら期待値の1本道
    （`Simulator(expected_damage=True)`。出来事も確率を積む）で回す。
    """
    global last_unsupported
    options = {"detail": detail, "probe": probe, "shadow": shadow, "expected": expected}
    if _backend is not None:
        return _run_backend(data, seeds, options)
    lib = library()
    if lib is None:
        return None
    seeds = list(seeds)
    n = len(seeds)
    seed_array = (ctypes.c_uint64 * n)(*seeds)
    options = json.dumps(options).encode("utf-8")
    out = ctypes.c_void_p()
    out_len = ctypes.c_size_t()
    err = ctypes.create_string_buffer(4096)
    code = lib.resosim_run_ex(data, len(data), seed_array, n, options, len(options),
                              ctypes.byref(out), ctypes.byref(out_len), err, len(err))
    if code == 1:
        last_unsupported = err.value.decode("utf-8", "replace")
        return None
    if code != 0:
        raise NativeError(err.value.decode("utf-8", "replace"))
    try:
        text = ctypes.string_at(out.value, out_len.value).decode("utf-8")
    finally:
        lib.resosim_free(out, out_len.value)
    return json.loads(text)["runs"]


def run_detail_native(spec, seeds, *, detail=False, probe=False):
    """`run_json_ex` を `BuildSpec` で。未対応・DLL なしなら None。"""
    if library() is None:
        return None
    return run_json_ex(_exported(spec), seeds, detail=detail, probe=probe)


def run_shadow_native(spec, seeds, deltas):
    """影の評価（`stat_weights.run_shadow`）を Rust で。`(本来の合計, {フィールド: 影の合計})`。未対応なら None。"""
    if library() is None:
        return None
    from native_sim.export import export_spec

    deltas = tuple(deltas)
    runs = run_json_ex(export_spec(spec, deltas).encode("utf-8"), seeds, shadow=True)
    if runs is None:
        return None
    base_total = 0.0
    shadow_totals = {name: 0.0 for name, _ in deltas}
    for run in runs:
        base_total += run["shadow_base"]
        for (name, _), value in zip(deltas, run["shadow"]):
            shadow_totals[name] += value
    return base_total, shadow_totals


def expected_total_native(spec, character=None):
    """期待値の1本道の合計（`module_values.expected_total`）を Rust で。未対応・DLL なしなら None。

    `character` を渡すと `spec` から組む代わりにそれを書き出す（一部の効果を抜いたキャラクター）。
    1本道は乱数に依らないので seed は 0 で回す。
    """
    if library() is None:
        return None
    from native_sim.export import export_spec

    data = _exported(spec) if character is None else export_spec(spec, character=character).encode("utf-8")
    runs = run_json_ex(data, [0], expected=True)
    return None if runs is None else runs[0]["total"]


def run_seeds_native(spec, seeds):
    """`run_seeds(spec, seeds)` を Rust で回す。未対応・DLL なしなら None。"""
    if library() is None:
        return None
    return run_json(_exported(spec), seeds)
