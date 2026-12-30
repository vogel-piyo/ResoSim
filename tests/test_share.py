"""共有の URL の符号（`webapp/share.py`）。どのビルドも元に戻ること・公開した辞書と形が変わらないこと。"""

import copy
import hashlib
import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401

from optimizer.presets import PRESETS
from webapp import builds, share

MEASURED_BUILDS = Path(__file__).resolve().parents[1] / "src" / "ResoSim" / "scenarios" / "measured_builds"
PRESET = "s4_twin_striker_crimson_320_3min"

# 公開した辞書のハッシュ（アビリティの並び・辞書）。変えると、その番号の URL を開けなくなる
FROZEN = {1: "a0ee485f49b030ae727353cd7e3a3fe69e177026348d2d58608073ad69467faf"}
# 番号ごとの、公開したときの符号と、戻した中身のハッシュ
OLD_CODES = {
    1: ("1=vZtRbsIwDIbvwnOH5sZtwp52D4SmjVWatK5MwB544AS7006zg8xOoSSN06YCTUJVCa2dGGO-_nKWs9-f7yR4Xs7u5wBzQuMSsxwLrRZg8jnk"
        "apWM1Y_nIrY7fHy-bZrDRM72hPBLA_JtKRsooGcdfMOPonXFHc8PGlOoW_-PLo4TdXFVjOjiQXOdoyyJpN2hxAmzMc5GItZfZDSXqj0rAs85yO"
        "AQc5Emy0dxmdfiKOZ0qQ1VIj53oNk5ClvNxil6IH6yHB8X4se-MQejMUUPvpF_Aagj7ofy5op196HaTxuXRTuTQeOfsCAhc1hmpYJY7auG_0kf"
        "lE6n7ksYwsTy2wjHwDsS3X7aDoB3cgR6yzUBjQcaK5QS1C5KUY8tpFFroZ2wvUgCyRKjdwa-DUqjWlSIAcM2CB4XaRZxyrAyKA0XEF_glR6NF0"
        "cKzgh4pxN2B44jiqyPrJ5J3vOy5p7cdVWLsCrM6db8GuCrOjJPPe_tZqYtPZq24ama169tu_NPGaMtP55S50xfZI5tvVAZqysO7p7nwD89u0Fu"
        "dvRBeEloG3vlmo6rCbTrwqmSGVZFmNXSZwitHkCnMOeAV-kDdut32ijfqb2z76WP9topRk-7emMrUqum0gHIhCEohzwDQ-cq07Q0KOkUM6Bxes"
        "M8ndPsQWeg2NqdrWkMplTwm3fKxOPqDw",
        "e41ffd7d9715c105e1e4e81a3d10905c094aa169e31036e4d15bc0968868cd39"),
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def all_specs():
    specs = {name: builds.preset_build(name)["spec"] for name in PRESETS}
    for path in sorted(MEASURED_BUILDS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        specs[path.stem] = data.get("spec", data)
    return specs


class ShareTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.specs = all_specs()

    def assertComesBack(self, spec):
        before = copy.deepcopy(spec)
        code = share.pack({"name": "名前", "preset": PRESET, "spec": spec})
        self.assertEqual(spec, before, "渡したビルドを書き換えない")
        self.assertEqual(digest(share.unpack(code)), digest({"name": "名前", "preset": PRESET, "spec": spec}))
        return code

    def test_every_build_comes_back(self):
        for name, spec in self.specs.items():
            with self.subTest(name):
                code = self.assertComesBack(spec)
                self.assertIsNotNone(share._slim_or_none(spec, share.DICTIONARIES[share.CURRENT].ABILITIES))
                self.assertLess(len(code), 950)

    def test_unusual_builds_come_back(self):
        spec = self.specs["s4_crimson_3min_350_raid"]
        first = next(iter(spec["imprint_slots"]))
        cases = {
            "新しいアビリティ": {"abilities": sorted([*spec["abilities"], "zz_new_node"])},
            "並びの違うアビリティ": {"abilities": spec["abilities"][::-1]},
            "アビリティなし": {"abilities": []},
            "知らない項目": {"future": {"a": [1, None, 1.5]}},
            "装備の知らない項目": {"equipment": [{**spec["equipment"][0], "future": 1}]},
            "装備の足りない項目": {"equipment": [{"slot": "head", "level": 320, "kind": "kyoku"}]},
            "空いている回路": {"imprint_slots": {**spec["imprint_slots"], first: [None, "atk_up:0.02", "無い映痕:1"]}},
            "着けていない因子の回路": {"imprint_slots": {"other": [spec["imprints"][0]]}},
            "個体と違う合計": {"modules": [["crit_focus", 20]]},
            "合計なし": {"modules": None},
            "個体なし": {"module_items": None},
            "一部の精錬": {"refinement": {"weapon": 30}},
            "整数と小数": {"extra_imprint_circuits": 0.0, "oath_level": 74.0},
            "省く形にできない": {"-": 1},
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.assertComesBack({**spec, **change})
        for key in spec:
            with self.subTest(missing=key):
                self.assertComesBack({k: v for k, v in spec.items() if k != key})

    def test_measurement_keeps_the_mean(self):
        measured = {"version": "0.11.0", "runs": 64, "mean": 245739182.12345678, "skills": {"a": 1.0}}
        record = share.unpack(share.pack({"name": "", "preset": None, "spec": self.specs[PRESET], "measured": measured}))
        self.assertEqual({**record["measured"], "mean": 0}, {**measured, "mean": 0, "skills": {}})
        self.assertLess(abs(record["measured"]["mean"] / measured["mean"] - 1), builds.SAME_VALUE / 10)
        self.assertEqual(builds.open_record(record)["measured"], record["measured"])

    def test_broken_codes(self):
        code = share.pack({"name": "x", "preset": PRESET, "spec": self.specs[PRESET]})
        for bad in (None, "", "1=", "=abc", code[:-20], code[:40], code.replace("1=", "1=!"), "1=" + "A" * 50,
                    "1=" + "A" * share.CODE_LIMIT):
            with self.subTest(str(bad)[:30]), self.assertRaises(ValueError):
                share.unpack(bad)
        with self.assertRaisesRegex(ValueError, "新しい版"):
            share.unpack("9999" + code[1:])

    def test_published_dictionaries_do_not_change(self):
        self.assertEqual({n: digest([t.ABILITIES, t.DICTIONARY]) for n, t in share.DICTIONARIES.items()}, FROZEN)
        self.assertEqual(set(OLD_CODES), set(share.DICTIONARIES))
        for number, (code, record) in OLD_CODES.items():
            with self.subTest(number):
                self.assertEqual(digest(share.unpack(code)), record)


if __name__ == "__main__":
    unittest.main()
