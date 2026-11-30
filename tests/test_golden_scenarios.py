"""ゴールデン値テスト：シナリオの出力が意図せず変わっていないかを照合する。

「値が正しいか」は検証しない。あくまで「前回と変わっていないか」を見るもの。
リファクタで壊していないことの確認に使う。

ゲームデータ（スキルの倍率、バフの値など）を**意図的に**変えた場合はここが落ちる。
その時は差分を確認したうえで GOLDEN の値を更新すること。現在値は下記で出力できる:

    python tests/dump_golden.py   # リポジトリのルートで

乱数を振らない expected_damage=True で固定している。seed 固定の乱択でも決定論的だが、
乱数の消費順が変わるだけで（挙動が正しくても）値が動いてしまい脆いため。
"""

import unittest

import _bootstrap  # noqa: F401  (sys.path 設定)

from scenarios import (
    twin_striker_crimson,
    twin_striker_crimson_320_gold,
    twin_striker_crimson_320_gold_genmu,
    twin_striker_crimson_320_purple,
    twin_striker_crimson_5dummies,
    twin_striker_crimson_oath,
)


GOLDEN = {
    "twin_striker_crimson": {
        "total_damage": 36704643.36720086,
        "attack_count": 520,
        "skill_damage": {
            "emerald_horn": 81479.89402385021,
            "muku_boss": 342231.19928673364,
            "blaze_axe": 216325.23051915562,
            "dream_arrow_rain": 2098539.3727475666,
            "burning_cross": 4187384.6562451376,
            "flame_spin": 11445603.771831917,
            "lava_impact": 715882.0580127701,
            "burning_rush": 12916798.972806368,
            "eruption": 2176272.4407187537,
            "flame_area": 128565.18332658889,
            "crimson_impact": 2395560.5876820465,
        },
    },
    "s4_twin_striker_crimson_oath": {
        "total_damage": 56969129.831719466,
        "attack_count": 553,
        "skill_damage": {
            "emerald_horn": 78015.19571828729,
            "blaze_axe": 310298.34982679994,
            "dream_arrow_rain": 3309200.3281739694,
            "muku_boss": 458468.5568554696,
            "burning_cross": 5725734.88463338,
            "flame_spin": 17049469.35483056,
            "lava_impact": 1084005.0298378775,
            "burning_rush": 19761857.55474753,
            "eruption": 3363990.9014414866,
            "flame_area": 194088.27763204742,
            "crimson_impact": 5634001.3980221925,
        },
    },
    "s4_twin_striker_crimson_320_purple": {
        "total_damage": 80114222.15471816,
        "attack_count": 1560,
        "skill_damage": {
            "lolora": 1321920.0923138633,
            "muku_boss": 1132702.4196190683,
            "blaze_axe": 2410360.2324089706,
            "flame_spin": 31487920.854530413,
            "burning_cross": 5350430.185141639,
            "burning_rush": 28885878.792622447,
            "eruption": 9503509.532119714,
            "blazing_swing": 21500.04596201544,
        },
    },
    "s4_twin_striker_crimson_5dummies": {
        "total_damage": 449407525.18679184,
        "attack_count": 2086,
        "skill_damage": {
            "heaven_sky": 2249867.648279679,
            "blaze_axe": 6078922.071457116,
            "burning_cross": 17336103.751219403,
            "igoleus": 5337263.185470751,
            "burning_rush": 133283092.22959019,
            "eruption": 61438341.7957909,
            "flame_spin": 223683934.50498307,
        },
    },
    "s4_twin_striker_crimson_320_gold": {
        "total_damage": 250159430.205429,
        "attack_count": 2405,
        "skill_damage": {
            "heaven_sky": 1266240.0443595254,
            "vortex_impact": 191680.63007817065,
            "blaze_axe": 3127685.842815936,
            "burning_cross": 8943084.1925691,
            "flame_spin": 141702171.02176586,
            "burning_rush": 63188651.97230041,
            "eruption": 29788643.669659846,
            "igoleus": 1935761.044811349,
            "blazing_swing": 15511.787070738792,
        },
    },
    "s4_twin_striker_crimson_320_gold_genmu": {
        "total_damage": 355363777.96454906,
        "attack_count": 2592,
        "skill_damage": {
            "blaze_axe": 3536007.8224690566,
            "heaven_sky": 1254523.1232431957,
            "igoleus": 2255122.6844554218,
            "burning_cross": 43362258.88111267,
            "burning_rush": 86477991.87024711,
            "eruption": 39182455.56462501,
            "flame_spin": 179295418.01839703,
        },
    },
}

# 浮動小数の比較は相対誤差で行う。ダメージは1e4〜1e6のオーダーなので、絶対値での
# assertAlmostEqual(places=...) は桁によって厳しすぎたり緩すぎたりする。
RELATIVE_TOLERANCE = 1e-9


class GoldenScenarioTest(unittest.TestCase):
    """記録済みの値と一致するか。落ちた場合は差分の原因を特定してから更新する。"""

    def _assert_golden(self, scenario):
        golden = GOLDEN[scenario.id]
        result = scenario.run(expected_damage=True).result

        # 攻撃回数から先に見る。ここがズレていればダメージ計算ではなく
        # ローテーション/リキャスト/チャージ/継続発動の側の変化。
        self.assertEqual(
            result.attack_count,
            golden["attack_count"],
            "攻撃回数が変わっている（ローテーションかリキャスト周りの変化）",
        )

        # どのスキルが当たったか。増減があればスキル別の内訳より先に分かるようにする。
        self.assertEqual(
            set(result.skill_damage),
            set(golden["skill_damage"]),
            "ダメージを出したスキルの顔ぶれが変わっている",
        )

        # スキル別。合計だけだと「どこが」変わったか分からないので個別に見る。
        for name, expected in golden["skill_damage"].items():
            with self.subTest(skill=name):
                self._assert_close(result.skill_damage[name], expected)

        self._assert_close(result.total_damage, golden["total_damage"])

    def _assert_close(self, actual, expected):
        self.assertAlmostEqual(
            actual, expected, delta=abs(expected) * RELATIVE_TOLERANCE,
            msg="値が変わっている（意図した変更なら python tests/dump_golden.py で更新）",
        )

    def test_twin_striker_crimson(self):
        self._assert_golden(twin_striker_crimson.SCENARIO)

    def test_s4_twin_striker_crimson_oath(self):
        self._assert_golden(twin_striker_crimson_oath.SCENARIO)

    def test_s4_twin_striker_crimson_320_purple(self):
        self._assert_golden(twin_striker_crimson_320_purple.SCENARIO)

    def test_s4_twin_striker_crimson_5dummies(self):
        self._assert_golden(twin_striker_crimson_5dummies.SCENARIO)

    def test_s4_twin_striker_crimson_320_gold(self):
        self._assert_golden(twin_striker_crimson_320_gold.SCENARIO)

    def test_s4_twin_striker_crimson_320_gold_genmu(self):
        self._assert_golden(twin_striker_crimson_320_gold_genmu.SCENARIO)

    def test_every_scenario_is_covered(self):
        """シナリオを足したらゴールデン値も足す（登録漏れを検出する）。"""
        from main import SCENARIOS

        self.assertEqual(
            set(SCENARIOS),
            set(GOLDEN),
            "main.py の SCENARIOS と GOLDEN の顔ぶれが一致していない",
        )


if __name__ == "__main__":
    unittest.main()
