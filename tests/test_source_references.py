"""コードが読んでいるクラス・モジュールの属性が実在すること（構文木で確かめる）。

`SomeAbility.SOME_CONSTANT` の綴りや参照先の間違いは、その行が動くビルドを組むまで表に出ない。
モジュールの名前から辿れる `クラス.属性`・`モジュール.属性` を全部解決して、動かさずに見つける。
インスタンスの属性（`self.x`・変数）は見ない。
"""

import ast
import importlib
import inspect
import os
import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

import game_data

ROOT = os.path.dirname(list(game_data.__path__)[0])
PACKAGES = ("game_data", "engine", "model", "optimizer", "scenarios")


def module_files():
    for package in PACKAGES:
        for directory, _, files in os.walk(os.path.join(ROOT, package)):
            for name in sorted(files):
                if name.endswith(".py"):
                    path = os.path.join(directory, name)
                    yield os.path.relpath(path, ROOT)[:-3].replace(os.sep, "."), path


def missing_references(tree, namespace):
    """`tree` の `名前.属性...` のうち、クラス・モジュールに無い属性を読んでいるもの（行, 文）。"""
    # 関数の引数・代入で同じ名前を使っているものは、モジュールの名前とは限らないので見ない
    rebound = {n.arg for n in ast.walk(tree) if isinstance(n, ast.arg)} | {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)
    }
    missing = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        root, names = node, []
        while isinstance(root, ast.Attribute):
            names.append(root.attr)
            root = root.value
        if not isinstance(root, ast.Name) or root.id in rebound or root.id not in namespace:
            continue
        value = namespace[root.id]
        for name in reversed(names):
            if not (inspect.isclass(value) or inspect.ismodule(value)):
                break
            if not hasattr(value, name):
                missing.append((node.lineno, ast.unparse(node)))
                break
            value = getattr(value, name)
    return missing


class SourceReferenceTest(unittest.TestCase):
    def test_the_check_finds_a_missing_constant(self):
        class Owner:
            PRESENT = 1

        tree = ast.parse("Owner.PRESENT\nOwner.ABSENT")
        self.assertEqual(missing_references(tree, {"Owner": Owner}), [(2, "Owner.ABSENT")])

    def test_class_and_module_attributes_exist(self):
        modules = list(module_files())
        self.assertTrue(modules)
        for name, path in modules:
            with self.subTest(module=name):
                with open(path, encoding="utf-8-sig") as f:
                    tree = ast.parse(f.read())
                self.assertEqual(missing_references(tree, vars(importlib.import_module(name))), [])


if __name__ == "__main__":
    unittest.main()
