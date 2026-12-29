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
    twin_striker_crimson_350_raid,
    twin_striker_crimson_350_raid_2,
    twin_striker_crimson_5dummies,
    twin_striker_crimson_oath,
    twin_striker_formless,
    twin_striker_formless_320,
    twin_striker_formless_320_sixth_x3,
    twin_striker_formless_320_x1,
    twin_striker_formless_320_x2_lv65,
    twin_striker_formless_auto_eruption_luck,
    twin_striker_formless_auto_eruption_luck_5dummies,
    twin_striker_formless_auto_flare_burst_luck,
    twin_striker_formless_auto_flare_burst_luck_5dummies,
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
        "total_damage": 71571552.79297912,
        "attack_count": 700,
        "skill_damage": {
            "hellfire_meteor": 1400082.0877745177,
            "eruption": 35365167.72233183,
            "wrath_axe": 1826142.4190346408,
            "wrath_axe_2": 2035479.7845339424,
            "wrath_axe_3": 2045758.330619036,
            "wrath_axe_4": 2279971.809494976,
            "wandering_traveler": 160756.2470036429,
            "heaven_sky": 226139.08049385552,
            "vortex_impact": 410051.7171563087,
            "crimson_blow": 980000.6589596394,
            "crimson_blow_2": 1485370.605196165,
            "twin_rush": 1770673.035281723,
            "oni_bi": 11424217.531745259,
            "spiral_blow": 2449278.890332147,
            "axe_spiral": 4579084.624553478,
            "flare_burst": 998443.3913433787,
            "blazing_swing": 2134934.8571244963,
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
        "total_damage": 452851216.8265676,
        "attack_count": 2092,
        "skill_damage": {
            "heaven_sky": 2187930.914361836,
            "blaze_axe": 6093297.202493178,
            "burning_cross": 17163100.53636445,
            "igoleus": 4898499.208945077,
            "burning_rush": 135894770.4549041,
            "eruption": 62128379.72481969,
            "flame_spin": 224485238.7846803,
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
        "total_damage": 251348974.01080316,
        "attack_count": 2400,
        "skill_damage": {
            "heaven_sky": 1195407.2934124907,
            "vortex_impact": 193058.55261902887,
            "blaze_axe": 3134266.480232222,
            "burning_cross": 9304967.373171572,
            "flame_spin": 141336722.64035127,
            "burning_rush": 64309308.263256066,
            "eruption": 30035816.520557575,
            "igoleus": 1823915.1001335217,
            "blazing_swing": 15511.787070738792,
        },
    },
    "s4_twin_striker_crimson_320_gold_genmu": {
        "total_damage": 361964466.3713404,
        "attack_count": 2586,
        "skill_damage": {
            "blaze_axe": 3629463.5692381286,
            "heaven_sky": 1194451.1311106312,
            "igoleus": 2082365.7127783622,
            "burning_cross": 45360350.98520471,
            "burning_rush": 88973024.70220253,
            "eruption": 40157715.143840216,
            "flame_spin": 180567095.1269644,
        },
    },
    "s4_twin_striker_crimson_350_raid": {
        "total_damage": 442335412.3860485,
        "attack_count": 2626,
        "skill_damage": {
            "heaven_sky": 1426930.583258991,
            "blaze_axe": 4258771.046468015,
            "burning_cross": 14937856.512800936,
            "flame_spin": 250938083.50213087,
            "igoleus": 2444723.790791222,
            "burning_rush": 118747711.99476579,
            "eruption": 49538611.06820652,
            "blazing_swing": 42723.88762450543,
        },
    },
    "s4_twin_striker_crimson_350_raid_2": {
        "total_damage": 481289150.37937844,
        "attack_count": 2610,
        "skill_damage": {
            "heaven_sky": 1576453.689906979,
            "blaze_axe": 5681762.7723921435,
            "burning_cross": 16410212.641505731,
            "flame_spin": 274584077.0405812,
            "blazing_swing": 90481.07419057922,
            "burning_rush": 127992971.74174477,
            "eruption": 52290904.00261565,
            "igoleus": 2662287.4164389474,
        },
    },
    "s4_twin_striker_formless_320": {
        "total_damage": 120320244.38001801,
        "attack_count": 2192,
        "skill_damage": {
            "spiral_blow": 3473295.708545541,
            "eruption": 38387127.71589361,
            "twin_rush": 3527902.338401257,
            "crimson_blow": 1641174.1653112795,
            "crimson_blow_2": 3243176.9190635667,
            "muku_scout": 820930.3801559359,
            "hellfire_meteor": 6505986.245484969,
            "wrath_axe": 3780212.1467410326,
            "oni_bi": 20012916.394227766,
            "blackland_fox": 546863.5208475618,
            "axe_spiral": 24970655.696596567,
            "blazing_swing": 414648.9009647419,
            "wrath_axe_2": 4115147.785155654,
            "wrath_axe_3": 4079841.9907838013,
            "wrath_axe_4": 4800364.471844335,
        },
    },
    "s4_twin_striker_formless_320_x1": {
        "total_damage": 111623350.8152644,
        "attack_count": 1550,
        "skill_damage": {
            "wrath_axe": 5176388.507188179,
            "eruption": 49414599.72235739,
            "wrath_axe_2": 5948543.4751961,
            "wrath_axe_3": 5844164.52539965,
            "wrath_axe_4": 6976498.636701184,
            "twin_rush": 3514088.1987553546,
            "spiral_blow": 4095138.9866300705,
            "muku_scout": 829630.0927613837,
            "blackland_fox": 543462.4104337845,
            "axe_spiral": 8830734.823750341,
            "crimson_blow": 1823104.8756083543,
            "crimson_blow_2": 3568185.674028734,
            "hellfire_meteor": 6665012.617385769,
            "oni_bi": 8393798.269067569,
        },
    },
    "s4_twin_striker_formless_320_x2_lv65": {
        "total_damage": 114757944.8642191,
        "attack_count": 2099,
        "skill_damage": {
            "spiral_blow": 3909161.1298949393,
            "eruption": 36576830.98606913,
            "twin_rush": 3574402.398318938,
            "axe_spiral": 24588481.218358446,
            "blazing_swing": 134981.83729320206,
            "hellfire_meteor": 6109663.919600888,
            "wrath_axe": 3415739.4033915573,
            "wrath_axe_2": 3927649.945509224,
            "wrath_axe_3": 3838860.622528044,
            "wrath_axe_4": 4564908.724601605,
            "muku_scout": 824525.0723498509,
            "blackland_fox": 568677.3987291516,
            "crimson_blow": 1624998.8654589527,
            "crimson_blow_2": 2835754.760453781,
            "oni_bi": 18263308.581661183,
        },
    },
    "s4_twin_striker_formless_320_sixth_x3": {
        "total_damage": 118820466.20788153,
        "attack_count": 2381,
        "skill_damage": {
            "spiral_blow": 3309756.204892301,
            "eruption": 27696520.789045025,
            "twin_rush": 4010523.838456827,
            "hellfire_meteor": 11817169.605009707,
            "wrath_axe": 3652917.2287182985,
            "wrath_axe_2": 4221769.229393404,
            "axe_spiral": 25972622.09832913,
            "wrath_axe_3": 4000321.084753155,
            "crimson_blow": 2491955.4200816727,
            "wrath_axe_4": 4693235.195503267,
            "oni_bi": 21000090.353634752,
            "crimson_blow_2": 4631891.9941853825,
            "muku_scout": 795974.6073478112,
            "blackland_fox": 525718.5585304232,
        },
    },
    "s4_twin_striker_formless_auto_flare_burst_luck": {
        "total_damage": 405949338.17007357,
        "attack_count": 5386,
        "skill_damage": {
            "twin_rush": 9430382.964231165,
            "eruption": 163353793.84667224,
            "spiral_blow": 12275944.815901069,
            "heaven_sky": 1503547.2331568883,
            "blackland_fox": 834711.6575683366,
            "crimson_blow": 5965904.344661292,
            "crimson_blow_2": 10741584.712907858,
            "oni_bi": 83504694.73044361,
            "wrath_axe": 10033515.467960062,
            "wrath_axe_2": 11292567.443243632,
            "wrath_axe_3": 11250546.659265108,
            "wrath_axe_4": 13281092.829648443,
            "vortex_impact": 2524683.992480939,
            "blazing_swing": 2323864.9494630494,
            "axe_spiral": 49994778.72704285,
            "flare_burst": 17637723.795434393,
        },
    },
    "s4_twin_striker_formless_auto_flare_burst_luck_5dummies": {
        "total_damage": 1054275772.2082087,
        "attack_count": 5386,
        "skill_damage": {
            "twin_rush": 21164332.931271985,
            "eruption": 603803249.3376108,
            "spiral_blow": 33751094.89536386,
            "heaven_sky": 3878211.9841618054,
            "blackland_fox": 3090340.8580714352,
            "crimson_blow": 15756138.494264299,
            "crimson_blow_2": 10129686.194755869,
            "oni_bi": 78683313.08247064,
            "wrath_axe": 15812931.840183672,
            "wrath_axe_2": 29264421.783073895,
            "wrath_axe_3": 24745498.201797266,
            "wrath_axe_4": 33976457.37618375,
            "vortex_impact": 6810200.317699827,
            "blazing_swing": 6171004.466552626,
            "axe_spiral": 132259633.14340967,
            "flare_burst": 34979257.301325984,
        },
    },
    "s4_twin_striker_formless_auto_eruption_luck": {
        "total_damage": 390885715.9092359,
        "attack_count": 5386,
        "skill_damage": {
            "twin_rush": 9431080.639974158,
            "eruption": 173167693.1778835,
            "spiral_blow": 12277154.345198257,
            "heaven_sky": 1509681.0514104576,
            "blackland_fox": 834715.4789650966,
            "crimson_blow": 5965981.698746326,
            "crimson_blow_2": 10741797.696367951,
            "oni_bi": 63424757.24646188,
            "wrath_axe": 10033515.467960062,
            "wrath_axe_2": 11292567.443243632,
            "wrath_axe_3": 11250546.659265108,
            "wrath_axe_4": 13281092.829648443,
            "vortex_impact": 2524683.992480939,
            "blazing_swing": 2323864.9494630494,
            "axe_spiral": 49994778.72704285,
            "flare_burst": 12831804.50512528,
        },
    },
    "s4_twin_striker_formless_auto_eruption_luck_5dummies": {
        "total_damage": 1067416014.5336157,
        "attack_count": 5386,
        "skill_damage": {
            "twin_rush": 21167271.69778263,
            "eruption": 640369809.9537324,
            "spiral_blow": 33752052.26766098,
            "heaven_sky": 3889043.7404105235,
            "blackland_fox": 3090340.8580714352,
            "crimson_blow": 15756138.494264299,
            "crimson_blow_2": 10129686.194755869,
            "oni_bi": 59766753.74614536,
            "wrath_axe": 15812931.840183672,
            "wrath_axe_2": 29264421.783073895,
            "wrath_axe_3": 24745498.201797266,
            "wrath_axe_4": 33978037.668881856,
            "vortex_impact": 6810200.317699827,
            "blazing_swing": 6171004.466552626,
            "axe_spiral": 132259633.14340967,
            "flare_burst": 30453190.159184523,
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

    def test_s4_twin_striker_crimson_350_raid(self):
        self._assert_golden(twin_striker_crimson_350_raid.SCENARIO)

    def test_s4_twin_striker_crimson_350_raid_2(self):
        self._assert_golden(twin_striker_crimson_350_raid_2.SCENARIO)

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

    def test_s4_twin_striker_formless_auto_flare_burst_luck(self):
        self._assert_golden(twin_striker_formless_auto_flare_burst_luck.SCENARIO)

    def test_s4_twin_striker_formless_auto_flare_burst_luck_5dummies(self):
        self._assert_golden(twin_striker_formless_auto_flare_burst_luck_5dummies.SCENARIO)

    def test_s4_twin_striker_formless_auto_eruption_luck(self):
        self._assert_golden(twin_striker_formless_auto_eruption_luck.SCENARIO)

    def test_s4_twin_striker_formless_auto_eruption_luck_5dummies(self):
        self._assert_golden(twin_striker_formless_auto_eruption_luck_5dummies.SCENARIO)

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
