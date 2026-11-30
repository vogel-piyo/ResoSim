"""S4 の炎舞・極320（金）＋幻夢2部位・3分間の実測（2026-12-07）のビルドを、ビルドのローテーションのまま回すもの。

ビルドは測定時のビルド（`measured_builds/s4_crimson_3min_320_gold_genmu.json`。GUI のビルドの `spec` の形）をそのまま読む。
S4炎舞3分320金（`twin_striker_crimson_320_gold.py`）とのおもな違い:

- 武器が蒼海140（S2。武器改造は型で決まる 会心+6%・ファスト+6%・会心ダメージ+15%・物理増強+4%）
- 頭・脚がレイド装備の幻夢270（S3。2部位で、バーニングクロスの最終ダメージが対象の失ったHPに比例して最大+300%）
- 心相晶ステータスハーモニー Lv60・分岐の選び方・精錬（胴27・腕輪左28）・基礎値の耐久力
- ローテーションはギアとイグニッションを周回で使う形で、開始状態は炎舞ゲージ0・霊火100%（戦闘の条件。ゲーム内でも最初の熱き戦意は26.5秒）

**ローテーションは実測で押した順と時刻ではなく、ビルドのローテーション**（測定はそれをなるべく再現したもので、実際とは違う）。
押した時刻の列（`twin_striker_crimson_320_gold.PRESSES` の形）はまだ作っていない。

**対象は測定用のかかし1体**（ビルドの戦闘の条件 `dummy`。満タンから始まり、最初の約1.6秒で10%の無敵のラインまで減る——実測でも
最初のヒットからの HP の減りの合計が 1,597,528＝最大HPの90%）。実測のかかしは攻撃してくるかかし（Elite Guardian Dummy）だが、
この測定では誰も被弾していない。イゴレウスの範囲攻撃は近くにいたもう1体のかかし（Elite Enemy Training Dummy）にも4回当たっている
（1.48M。計算は1体だけ）。

**この測定はバフの付いた時刻の記録がダメージの記録より約0.98秒早い**（アクスのHP吸収のバフ（Frenzied Slash Life Steal）27回が
命中の0.93〜1.08秒前）。
"""

from pathlib import Path

BUILD_JSON = (
    Path(__file__).resolve().parent / "measured_builds" / "s4_crimson_3min_320_gold_genmu.json"
)


def _spec():
    import json
    from webapp.builds import spec_from_json
    with open(BUILD_JSON, encoding="utf-8") as handle:
        return spec_from_json(json.load(handle))


def _scenario():
    from dataclasses import replace
    from optimizer.spec import build_scenario
    return replace(
        build_scenario(_spec()),
        id="s4_twin_striker_crimson_320_gold_genmu",
        display_name="Twin Striker (Crimson, S4・極320 金＋幻夢2部位・3分間の実測のビルド)",
    )


SCENARIO = _scenario()
