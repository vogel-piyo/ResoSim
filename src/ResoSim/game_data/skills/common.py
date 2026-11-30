"""ジョブに依存しないスキル。

イマジン（共鳴スキル）は `game_data/imagines/` にある。ここでは以前からの import 先
（`from game_data.skills.common import MukuBoss` など）を保つために名前を出し直している。
"""

from game_data.imagines.gold import MukuBoss
from game_data.imagines.imagine import add_adaptive_atk_up
from game_data.imagines.purple import EmeraldHorn, MukuScout

__all__ = ["EmeraldHorn", "MukuBoss", "MukuScout", "add_adaptive_atk_up"]
