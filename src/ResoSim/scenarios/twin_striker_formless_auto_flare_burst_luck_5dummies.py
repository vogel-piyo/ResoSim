"""S4 の双炎型・6分間・かかし5体の実測（オートアシスト。フレアバースト［幸運］）のビルド。

ビルド・ローテーション・開始状態は1体の測定（`twin_striker_formless_auto_flare_burst_luck`）と同じで、対象だけが5体のかかし。
この測定から、幸運の一撃は当たった敵のすべてに減衰せずに入ること、鬼火とクリムゾンブロウ2段目は主対象だけに当たること、
ラースアクスの段ごとの当たる数、フレアバースト［幸運］の上乗せが主対象にだけ乗ることを決めた。
"""

from dataclasses import replace

from scenarios import twin_striker_formless_auto_flare_burst_luck as single
from scenarios.targets import FIVE_DUMMIES

SCENARIO = replace(
    single.SCENARIO,
    id="s4_twin_striker_formless_auto_flare_burst_luck_5dummies",
    display_name="Twin Striker (Formless, S4・6分間・かかし5体の実測・オートアシスト・フレアバースト［幸運］)",
    target=FIVE_DUMMIES,
)
