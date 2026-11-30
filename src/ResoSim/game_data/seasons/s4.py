"""シーズン4「溯光祈願」（日本版 2026-11-19〜）。先行版（大陸版・グローバル版・台湾版）の情報による。

S3 との違い（いま入っているもの）:
- 上位ステータスの変換率: 会心/ファスト/幸運/器用の分母 50000 → 200000、万能 28000 → 112000（どれもちょうど4倍）。
  台湾版のステータス画面の2組・10項目と、表示の切り捨て（0.01%未満）まで一致した。基礎値は S3 と同じ
- 敏捷→ファストの係数 0.8 → 2.3、属性強度→属性ボーナス・増強強度→増強% の分母 11000 → 18000、
  敵の祈願防御力 2142（祈願防御係数）。スタレゾふぁん！「ダメージ計算式」 https://blueprotocol-fan.com/bpsr-damage-formula/
- 祈り強度（`CharacterStat.season_strength` と `Target.season_strength` の差。DamageCalculator）。S3 の強度は無効
- 装備のシリーズのセット効果（幻夢/虚蝕）は S4 でも働く（過去シーズンのレイド装備。S4 の新しいセットは未実装）
- 祈願心相晶の8投影（`factor_patterns/`）・幻影因子（`factors/`。ツインストライカーと共通防御）・
  映痕（`imprints/`）
- S4 で増えたイマジン14種（`imagines/new_s4.py`）
- アビリティの固定値は S3 から変わっていない（台湾版で確認）

まだ入っていないもの: S1〜S3 のイマジンの固定値の引き上げ、Lv320 の武器。モジュールは S3 の一覧をそのまま使う。
"""

from game_data.factor_patterns.registry import FACTOR_PATTERN_REGISTRY
from game_data.factors.registry import FACTOR_REGISTRY
from game_data.imagines.registry import IMAGINE_REGISTRY
from game_data.modules.registry import MODULE_REGISTRY
from game_data.seasons.season import Season
from game_data.stat_conversion import StatConversion


SEASON_4 = Season(
    id="s4",
    name="シーズン4（光跡の祈願）",
    stat_conversion=StatConversion(
        crit_denominator=200_000,
        fast_denominator=200_000,
        luck_denominator=200_000,
        mastery_denominator=200_000,
        versatility_denominator=112_000,
        element_denominator=18_000,
        amp_denominator=18_000,
        agility_to_fast=2.3,
    ),
    season_defense=2142,
    factors=FACTOR_REGISTRY,
    factor_patterns=FACTOR_PATTERN_REGISTRY,
    imagines=IMAGINE_REGISTRY,
    modules=MODULE_REGISTRY,
    uses_season_strength=True,
    # 日本版のアップデート予告: ラッシュとフレイムスピンの複数対象の減衰を範囲攻撃と同じに
    target_tags=(("burning_rush", "area"), ("flame_spin", "area")),
    # 同じ予告の「フレイムスピンが複数同時に発動したとき、ダメージが正常に発生しない問題を修正」（仮の読み）
    flame_spin_overlap_drops=False,
    # ただし同時に存在できるのは3つまでで、4つ目の発動は何も出ない（S4炎舞3分320金の実測）
    flame_spin_max_active=3,
    flame_spin_lifetime=3.37,
    # イマジンのアクティブのバフは押してから0.54秒後に付く
    imagine_buff_delay=0.54,
)
