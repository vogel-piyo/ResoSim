"""シーズン4の祈願心相晶（心相投影）の一覧。

「心相儀なし」（`NO_PSYCHOSCOPE`）は S4 の規則だけを試すときの空のパターン。
"""

from game_data.factor_patterns.factor_pattern import FactorPattern
from game_data.factor_patterns.battle_will import BATTLE_WILL
from game_data.factor_patterns.dream_arrow_rain import DREAM_ARROW_RAIN
from game_data.factor_patterns.element_symphony import ELEMENT_SYMPHONY
from game_data.factor_patterns.illusion_collapse import ILLUSION_COLLAPSE
from game_data.factor_patterns.imagine_manifest import IMAGINE_MANIFEST
from game_data.factor_patterns.inspiring_hymn import INSPIRING_HYMN
from game_data.factor_patterns.merit_marks import MERIT_MARKS
from game_data.factor_patterns.stacking_burst import STACKING_BURST


NO_PSYCHOSCOPE = FactorPattern(id="none", display_name="心相儀なし", branches=())


FACTOR_PATTERN_REGISTRY = (
    ILLUSION_COLLAPSE,
    BATTLE_WILL,
    INSPIRING_HYMN,
    IMAGINE_MANIFEST,
    STACKING_BURST,
    ELEMENT_SYMPHONY,
    DREAM_ARROW_RAIN,
    MERIT_MARKS,
    NO_PSYCHOSCOPE,
)
