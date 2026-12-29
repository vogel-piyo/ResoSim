"""ローテーションの条件で名前で指せる「効果」（アビリティ・心相晶などが付けるバフ）。

`("active", スキル)`・`("buff", スキル, ...)` はそのスキル自身のバフ（`スキルの型.Buff`）しか見ないので、
クロスを使うと付くクロスラッシュのような、アビリティなどが付ける効果はここに名前を付けて条件から読む
（`scenarios/rotation_conditions.py` の `effect`・`effect_remaining`・`effect_stacks`）。

| 名前 | 効果 | 出どころ |
|---|---|---|
| `cross_rush` | クロスラッシュ（ラッシュのダメージ+50%） | アビリティ「クロスラッシュ」。クロスの1ヒット目で付く |
| `lifesteal` | HP吸収 | バーニングクロスの命中で付く（12秒） |
| `flame_area` | 炎舞エリア | ラーヴァ・クリムゾンが張る |
| `raging_flame_edge` | 怒炎狂鋭・一（スタック） | アビリティ |
| `starfire` | 星火（スタック） | アビリティ |
| `ending_flame` | 終焉の焔 | アビリティ |
| `formless_combo` | 双炎[連撃]（スタック） | 双炎型のアビリティ |
| `formless_starfire` | 星火（スタック） | 双炎型のアビリティ |
| `blaze` | 熾炎（火属性ボーナス+10%） | 双炎型のアビリティ「クリムゾンブロウ」。クリムゾンブロウで付く |
| `formless_ending_flame` | 終焉の焔 | 双炎型のアビリティ |
| `arrow_rain_lingering` / `arrow_rain_gale` / `arrow_rain_specialist` | 余韻・疾風矢影・特化の矢（召喚後6秒） | 祈願心相晶「夢幻アローレイン」 |

`jobs` はその効果が付きうるジョブの id の頭（None ならどのジョブでも）。GUI はビルドのジョブに合うものだけを
選択肢に出す。付かないビルドで書いても組めて、条件は常に「付いていない」になる。

**テンプレートの候補（手法 `standard` など）に入れているのはクロスラッシュの残りだけ**（炎舞の `CROSS_RUSH_ENDING`・`RUSH_UNTIL_CROSS_RUSH_ENDS`。
クロスのチャージ・イグニッションの残りと組み合わせて、ラッシュの止めどころに使う）。ほかは GUI・JSON で組むためのもので、S4 の1分間の最適解2つに
クロスラッシュ・炎舞エリア・HP吸収・夢幻アローレインのバフ・怒炎狂鋭の条件を各手順に付けた手・その条件まで待つ手（計 924/308 件）を
足しても、良かった手はどれも「その手順を消す」「開幕に待つ」と同じ結果で、条件ごとの伸びは無かった。
"""

from dataclasses import dataclass

from game_data.abilities.twin_striker_crimson import (
    CrossRushBuff, EndingFlameBuff, RagingFlameEdge1Stack, StarfireStack,
)
from game_data.abilities.twin_striker_formless import (
    CrimsonBlowDerive, EndingFlame as FormlessEndingFlame, FormlessCombo, Starfire as FormlessStarfire,
)
from game_data.factor_patterns.dream_arrow_rain import GaleBuff, LingeringBuff, SpecialistBuff
from game_data.skills.twin_striker_crimson import FlameAreaZone, LifestealBuff


@dataclass(frozen=True)
class Effect:
    label: str
    buff_type: object         # バフの型（型のタプルでもよい。`isinstance` に渡す）
    jobs: tuple = None        # ジョブの id の頭（None ならどのジョブでも）
    stacks: bool = False      # スタックする効果か（GUI が「スタック数」を出すか）
    # この効果を付けるアビリティのノードの id。最適化の手法 `compose` が、選んでいるビルドで条件の部品にする
    # （None なら部品にしない。`optimizer/condition_compose.py`）
    ability: str = None

    def available_for(self, job_id):
        return self.jobs is None or any(job_id.startswith(prefix) for prefix in self.jobs)


_CRIMSON = ("twin_striker_crimson",)
_FORMLESS = ("twin_striker_formless",)

EFFECTS = {
    "cross_rush": Effect("クロスラッシュ", CrossRushBuff, _CRIMSON, ability="crimson_cross_rush"),
    "lifesteal": Effect("HP吸収（クロス）", LifestealBuff, _CRIMSON),
    "flame_area": Effect("炎舞エリア", FlameAreaZone, _CRIMSON),
    "raging_flame_edge": Effect("怒炎狂鋭・一", RagingFlameEdge1Stack, _CRIMSON, stacks=True),
    "starfire": Effect("星火", StarfireStack, _CRIMSON, stacks=True),
    "ending_flame": Effect("終焉の焔", EndingFlameBuff, _CRIMSON),
    "formless_combo": Effect("双炎[連撃]", FormlessCombo.Stack, _FORMLESS, stacks=True),
    "formless_starfire": Effect("星火", FormlessStarfire.Stack, _FORMLESS, stacks=True),
    "blaze": Effect("熾炎", CrimsonBlowDerive.Blaze, _FORMLESS),
    "formless_ending_flame": Effect("終焉の焔", FormlessEndingFlame.Buff, _FORMLESS),
    "arrow_rain_lingering": Effect("余韻（夢幻アローレイン）", LingeringBuff),
    "arrow_rain_gale": Effect("疾風矢影（夢幻アローレイン）", GaleBuff),
    "arrow_rain_specialist": Effect("特化の矢（夢幻アローレイン）", SpecialistBuff),
}


def effect(name):
    try:
        return EFFECTS[name]
    except KeyError:
        raise ValueError(f"未知の効果: {name!r}（{', '.join(EFFECTS)}）") from None
