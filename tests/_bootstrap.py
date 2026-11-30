"""テストから src/ResoSim を import できるようにする。

本体の import は `from engine...`/`from game_data...` のようにルート相対で書かれており、
`src/ResoSim` が sys.path の起点である前提。各テストファイルの先頭でこれを import する。
"""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "ResoSim"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
