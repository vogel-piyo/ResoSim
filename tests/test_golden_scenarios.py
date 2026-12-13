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
    twin_striker_crimson_320_final_strike,
    twin_striker_crimson_320_gold,
    twin_striker_crimson_320_gold_genmu,
    twin_striker_crimson_320_purple,
    twin_striker_crimson_5dummies,
    twin_striker_crimson_oath,
)


GOLDEN = {
    "twin_striker_crimson": {
        "total_damage": 38831847.40353724,
        "attack_count": 520,
        "skill_damage": {
            "emerald_horn": 81479.89402385021,
            "muku_boss": 339446.10508810356,
            "blaze_axe": 223644.3878575419,
            "dream_arrow_rain": 3007184.9560801494,
            "burning_cross": 4408051.412394074,
            "flame_spin": 11625298.024366096,
            "lava_impact": 719878.6619517073,
            "burning_rush": 13465577.4311488,
            "eruption": 2225605.4101730487,
            "flame_area": 130844.29291421574,
            "crimson_impact": 2604836.827539729,
        },
    },
    "s4_twin_striker_crimson_oath": {
        "total_damage": 61372123.24944504,
        "attack_count": 561,
        "skill_damage": {
            "emerald_horn": 78015.19571828729,
            "blaze_axe": 318890.420753763,
            "muku_boss": 459650.8395769384,
            "dream_arrow_rain": 4691467.83210055,
            "burning_cross": 6522263.450598321,
            "flame_spin": 17626018.83018047,
            "lava_impact": 1100798.1790989991,
            "burning_rush": 20680562.591570117,
            "eruption": 3458004.746219366,
            "flame_area": 197925.99482250327,
            "crimson_impact": 6238525.168805622,
        },
    },
    "s4_twin_striker_crimson_320_purple": {
        "total_damage": 80835703.85280111,
        "attack_count": 1560,
        "skill_damage": {
            "lolora": 1321920.0923138633,
            "muku_boss": 1132702.4196190683,
            "blaze_axe": 2411639.889572453,
            "flame_spin": 31487296.87892576,
            "burning_cross": 5378595.25880411,
            "burning_rush": 29562047.992323592,
            "eruption": 9520001.27528038,
            "blazing_swing": 21500.04596201544,
        },
    },
    "s4_twin_striker_crimson_5dummies": {
        "total_damage": 451408430.89964896,
        "attack_count": 2086,
        "skill_damage": {
            "heaven_sky": 2249867.648279679,
            "blaze_axe": 6078922.071457116,
            "burning_cross": 17664108.717621796,
            "igoleus": 5337263.185470751,
            "burning_rush": 134615107.76467526,
            "eruption": 61439773.98206117,
            "flame_spin": 224023387.53008267,
        },
    },
    "s4_twin_striker_crimson_320_final_strike": {
        "total_damage": 254071375.40855485,
        "attack_count": 2454,
        "skill_damage": {
            "heaven_sky": 1099501.1288542189,
            "blaze_axe": 2646106.323201128,
            "dream_arrow_rain": 26211497.56437804,
            "burning_cross": 8440189.570716714,
            "flame_spin": 125594511.42852081,
            "burning_rush": 61424379.03298208,
            "eruption": 23317966.06708204,
            "igoleus": 1677393.5708323312,
            "final_strike": 3659830.7219902435,
        },
    },
    "s4_twin_striker_crimson_320_gold": {
        "total_damage": 251780009.16196433,
        "attack_count": 2405,
        "skill_damage": {
            "heaven_sky": 1266240.0443595254,
            "vortex_impact": 191680.63007817065,
            "blaze_axe": 3127685.842815936,
            "burning_cross": 9254286.706971917,
            "flame_spin": 141878326.4036438,
            "burning_rush": 64273508.49980797,
            "eruption": 29837008.20240681,
            "igoleus": 1935761.044811349,
            "blazing_swing": 15511.787070738792,
        },
    },
    "s4_twin_striker_crimson_320_gold_genmu": {
        "total_damage": 358626119.08294326,
        "attack_count": 2592,
        "skill_damage": {
            "blaze_axe": 3536007.8224690566,
            "heaven_sky": 1254523.1232431957,
            "igoleus": 2255122.6844554218,
            "burning_cross": 44943375.16285725,
            "burning_rush": 88019368.50500388,
            "eruption": 39219530.23746331,
            "flame_spin": 179398191.54745206,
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

    def test_s4_twin_striker_crimson_320_final_strike(self):
        self._assert_golden(twin_striker_crimson_320_final_strike.SCENARIO)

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
