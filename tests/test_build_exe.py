"""exe を作り直すときの入れ替え（`build_exe.install`）のテスト。PyInstaller は使わない。"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_exe", ROOT / "build_exe.py")
build_exe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_exe)


def _write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def _read(root):
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}


class InstallTest(unittest.TestCase):
    OLD = {"ResoSim.exe": "古い", "_internal/a.dll": "古い", "_internal/gone.dll": "古い", "results/gui_builds/x.json": "ビルド"}
    NEW = {"ResoSim.exe": "新しい", "_internal/a.dll": "新しい"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.built, self.target = Path(tmp.name, "built"), Path(tmp.name, "dist", "ResoSim")
        _write(self.built, self.NEW)

    def test_replaces_the_program_and_keeps_the_results(self):
        _write(self.target, self.OLD)
        build_exe.install(self.built, self.target)
        self.assertEqual(_read(self.target), {**self.NEW, "results/gui_builds/x.json": "ビルド"})

    def test_first_build(self):
        build_exe.install(self.built, self.target)
        self.assertEqual(_read(self.target), self.NEW)

    def test_failure_restores_the_old_program(self):
        _write(self.target, self.OLD)
        move = build_exe.shutil.move

        def fail_on_exe(source, place):
            if Path(source).name == "ResoSim.exe":
                raise PermissionError("使用中")
            return move(source, place)

        with unittest.mock.patch.object(build_exe.shutil, "move", fail_on_exe), self.assertRaises(PermissionError):
            build_exe.install(self.built, self.target)
        self.assertEqual(_read(self.target), self.OLD)

    @unittest.skipUnless(sys.platform == "win32", "使用中のファイルに書き込めないのは Windows だけ")
    def test_running_program_is_left_alone(self):
        _write(self.target, self.OLD)
        program = self.target / "_internal" / "running.exe"
        shutil.copy(Path(os.environ["SystemRoot"], "System32", "PING.EXE"), program)
        before = sorted(p.relative_to(self.target) for p in self.target.rglob("*"))
        process = subprocess.Popen([program, "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
        try:
            with self.assertRaises(PermissionError):
                build_exe.install(self.built, self.target)
            self.assertEqual(sorted(p.relative_to(self.target) for p in self.target.rglob("*")), before)
            self.assertEqual((self.target / "ResoSim.exe").read_text(encoding="utf-8"), "古い")
        finally:
            process.kill()
            process.wait()
        build_exe.install(self.built, self.target)
        self.assertEqual(_read(self.target), {**self.NEW, "results/gui_builds/x.json": "ビルド"})


if __name__ == "__main__":
    unittest.main()
