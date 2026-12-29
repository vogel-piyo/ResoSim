"""S4 の双炎型・6分間の実測（オートアシスト。フレアバースト［幸運］）のビルド。

ビルドは `measured_builds/s4_formless_6min_auto_flare_burst_luck.json`（心相晶 ステータスハーモニー Lv65・第六感X1/X4・特異点X2・武器は蒼海140・
イマジンはヘヴンスカイ＋ブラックランドフォックス）。スキルのランクは ツインラッシュ G0・ラースアクス G0・アクススパイラル G3・
バーニングギア G6（測定のログの段とも同じ）。もう1つの測定（`twin_striker_formless_auto_eruption_luck`）との違いは、アビリティが
フレアバースト［幸運］であることだけ。

ローテーションはゲームのオートアシスト（`formless_auto_assist`。全スキル有効）で、押した時刻の列ではない。
押す回数も計算の規則で決まるので、リキャストとオートアシストの確かめになる。対象は測定用のかかし。
この測定から、ラースアクスのリキャストが4段目を押した時点から始まることを決めた。
"""

from pathlib import Path

from scenarios import twin_striker_formless_320 as measured
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

BUILD_JSON = Path(__file__).resolve().parent / "measured_builds" / "s4_formless_6min_auto_flare_burst_luck.json"


def build_character():
    return measured.build_character(BUILD_JSON)


def setup(simulator):
    measured.setup(simulator, BUILD_JSON, 0)


def rotation():
    from optimizer.spec import build_rotation
    return build_rotation(measured._spec(BUILD_JSON))


SCENARIO = Scenario(
    id="s4_twin_striker_formless_auto_flare_burst_luck",
    display_name="Twin Striker (Formless, S4・6分間の実測・オートアシスト・フレアバースト［幸運］)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=360,
    target=MEASURED_TARGET,
)
