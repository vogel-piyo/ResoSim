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
    twin_striker_formless,
    twin_striker_formless_320,
    twin_striker_formless_320_sixth_x3,
    twin_striker_formless_320_x1,
    twin_striker_formless_320_x2_lv65,
)


GOLDEN = {
    "twin_striker_crimson": {
        "total_damage": 38819952.22500709,
        "attack_count": 520,
        "skill_damage": {
            "emerald_horn": 81479.89402385021,
            "muku_boss": 327829.75701786636,
            "blaze_axe": 223644.3878575419,
            "dream_arrow_rain": 3007184.9560801494,
            "burning_cross": 4408051.412394074,
            "flame_spin": 11625298.024366096,
            "lava_impact": 719878.6619517073,
            "burning_rush": 13465577.4311488,
            "eruption": 2225548.941341163,
            "flame_area": 130844.29291421574,
            "crimson_impact": 2604614.4659117036,
        },
    },
    "s4_twin_striker_crimson_oath": {
        "total_damage": 61351208.84175948,
        "attack_count": 561,
        "skill_damage": {
            "emerald_horn": 78015.19571828729,
            "blaze_axe": 318890.420753763,
            "muku_boss": 443151.37503222807,
            "dream_arrow_rain": 4691467.83210055,
            "burning_cross": 6521394.290388287,
            "flame_spin": 17626014.596452188,
            "lava_impact": 1100798.1790989991,
            "burning_rush": 20678607.85822352,
            "eruption": 3458004.746219366,
            "flame_area": 197925.99482250327,
            "crimson_impact": 6236938.352949683,
        },
    },
    "s4_twin_striker_formless": {
        "total_damage": 78497723.26299313,
        "attack_count": 757,
        "skill_damage": {
            "twin_rush": 1519647.2050646506,
            "eruption": 40745863.4826491,
            "wandering_traveler": 126729.51038114229,
            "heaven_sky": 178874.93868865215,
            "vortex_impact": 227677.76306824305,
            "axe_spiral": 5553511.883161304,
            "oni_bi": 12954235.54024021,
            "wrath_axe": 1999339.7815166013,
            "wrath_axe_2": 2172135.6984870853,
            "wrath_axe_3": 2113213.559733856,
            "wrath_axe_4": 2422721.2909465767,
            "crimson_blow": 686846.8221471424,
            "crimson_blow_2": 1061587.3543009341,
            "spiral_blow": 1635954.3854190677,
            "blazing_swing": 2576513.870489253,
            "hellfire_meteor": 1317489.4910178035,
            "flare_burst": 1205379.6856813962,
            "energy_reflux": 1.0,
        },
    },
    "s4_twin_striker_crimson_320_purple": {
        "total_damage": 80757195.80528025,
        "attack_count": 1560,
        "skill_damage": {
            "lolora": 1200062.7296790064,
            "muku_boss": 1038567.021025073,
            "blaze_axe": 2411639.889572453,
            "flame_spin": 31602776.534252807,
            "burning_cross": 5378589.472271493,
            "burning_rush": 29583684.890091952,
            "eruption": 9520375.222425593,
            "blazing_swing": 21500.04596201544,
        },
    },
    "s4_twin_striker_crimson_5dummies": {
        "total_damage": 453559996.2409789,
        "attack_count": 2093,
        "skill_damage": {
            "heaven_sky": 2201133.23009202,
            "blaze_axe": 6082111.6184164025,
            "burning_cross": 17723957.313525125,
            "igoleus": 5003798.295285463,
            "burning_rush": 135589212.3053317,
            "eruption": 61763301.239221565,
            "flame_spin": 225196482.23910722,
        },
    },
    "s4_twin_striker_crimson_320_final_strike": {
        "total_damage": 254185966.99132475,
        "attack_count": 2455,
        "skill_damage": {
            "heaven_sky": 1043326.912860452,
            "blaze_axe": 2644874.91163786,
            "dream_arrow_rain": 26187919.6357829,
            "burning_cross": 8417719.928655526,
            "flame_spin": 125719778.21645351,
            "burning_rush": 61444119.328014135,
            "eruption": 23492295.085684616,
            "igoleus": 1576102.2502480887,
            "final_strike": 3659830.7219902435,
        },
    },
    "s4_twin_striker_crimson_320_gold": {
        "total_damage": 251682545.2792146,
        "attack_count": 2405,
        "skill_damage": {
            "heaven_sky": 1178452.1371597333,
            "vortex_impact": 191680.63007817065,
            "blaze_axe": 3125624.9315788546,
            "burning_cross": 9258357.86940007,
            "flame_spin": 141870691.92354724,
            "burning_rush": 64309539.30695036,
            "eruption": 29944278.074389275,
            "igoleus": 1788408.6190418813,
            "blazing_swing": 15511.787070738792,
        },
    },
    "s4_twin_striker_crimson_320_gold_genmu": {
        "total_damage": 358590450.8415071,
        "attack_count": 2598,
        "skill_damage": {
            "blaze_axe": 3530233.04876823,
            "heaven_sky": 1159973.5642001422,
            "igoleus": 2053955.5855470793,
            "burning_cross": 44957612.61044511,
            "burning_rush": 87747495.52984677,
            "eruption": 39242785.807893395,
            "flame_spin": 179898394.6948082,
        },
    },
    "s4_twin_striker_formless_320": {
        "total_damage": 120560273.74739565,
        "attack_count": 2189,
        "skill_damage": {
            "spiral_blow": 3453500.564612633,
            "eruption": 38798210.25614119,
            "twin_rush": 3511148.2033662763,
            "crimson_blow": 1634732.233402695,
            "crimson_blow_2": 3236670.63586359,
            "muku_scout": 799145.4959668127,
            "hellfire_meteor": 6505986.245484969,
            "wrath_axe": 3766388.1760769454,
            "blackland_fox": 544877.8540428546,
            "axe_spiral": 24921024.622514952,
            "oni_bi": 20043971.684008736,
            "blazing_swing": 381093.6066456823,
            "wrath_axe_2": 4101790.391341144,
            "wrath_axe_3": 4066602.359160808,
            "wrath_axe_4": 4795131.4187664315,
        },
    },
    "s4_twin_striker_formless_320_x1": {
        "total_damage": 111721230.10048413,
        "attack_count": 1545,
        "skill_damage": {
            "wrath_axe": 5152180.750099774,
            "eruption": 49744596.61171654,
            "wrath_axe_2": 5934638.498911206,
            "wrath_axe_3": 5830550.395405612,
            "wrath_axe_4": 6962900.524003847,
            "twin_rush": 3493645.6562028504,
            "spiral_blow": 4071507.688307315,
            "muku_scout": 807828.4118942004,
            "blackland_fox": 541424.4439449782,
            "axe_spiral": 8785410.620752824,
            "crimson_blow": 1815856.1572808647,
            "crimson_blow_2": 3560913.5327630555,
            "hellfire_meteor": 6658180.076230802,
            "oni_bi": 8361596.732970099,
        },
    },
    "s4_twin_striker_formless_320_x2_lv65": {
        "total_damage": 114849405.06006236,
        "attack_count": 2090,
        "skill_damage": {
            "spiral_blow": 3893656.2328257887,
            "eruption": 36917084.921692066,
            "twin_rush": 3561517.5306498655,
            "axe_spiral": 24392114.59391396,
            "blazing_swing": 121130.74765571208,
            "hellfire_meteor": 6112587.7051577335,
            "wrath_axe": 3408331.2468059943,
            "wrath_axe_2": 3921351.693193578,
            "wrath_axe_3": 3860968.0886615803,
            "wrath_axe_4": 4559563.608503316,
            "muku_scout": 800189.9739863612,
            "blackland_fox": 566491.9151347355,
            "crimson_blow": 1597922.7453444905,
            "crimson_blow_2": 2835324.558939473,
            "oni_bi": 18301169.497597422,
        },
    },
    "s4_twin_striker_formless_320_sixth_x3": {
        "total_damage": 117855723.68257469,
        "attack_count": 2361,
        "skill_damage": {
            "spiral_blow": 3290710.396237772,
            "eruption": 27459047.76846559,
            "twin_rush": 3985476.853024792,
            "hellfire_meteor": 11819881.196576739,
            "wrath_axe": 3639676.394309528,
            "wrath_axe_2": 4208267.683894551,
            "axe_spiral": 25418474.28567859,
            "wrath_axe_3": 3987464.2678643465,
            "crimson_blow": 2482012.633483976,
            "wrath_axe_4": 4748775.832053007,
            "crimson_blow_2": 4622422.165390507,
            "oni_bi": 20895341.67892884,
            "muku_scout": 774462.8485800701,
            "blackland_fox": 523709.67808676336,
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

    def test_s4_twin_striker_formless(self):
        self._assert_golden(twin_striker_formless.SCENARIO)

    def test_s4_twin_striker_formless_320(self):
        self._assert_golden(twin_striker_formless_320.SCENARIO)

    def test_s4_twin_striker_formless_320_x1(self):
        self._assert_golden(twin_striker_formless_320_x1.SCENARIO)

    def test_s4_twin_striker_formless_320_x2_lv65(self):
        self._assert_golden(twin_striker_formless_320_x2_lv65.SCENARIO)

    def test_s4_twin_striker_formless_320_sixth_x3(self):
        self._assert_golden(twin_striker_formless_320_sixth_x3.SCENARIO)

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
