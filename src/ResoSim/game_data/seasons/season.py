"""シーズン（ゲームのシーズンごとに変わる規則とコンテンツの束）。

エンジンはシーズンを知らない。シーズンで変わるもの——変換式の分母・敵の防御力・
因子と潜在心相晶（心相儀）・イマジン・モジュールの一覧——を
ここに束ね、`Job.season` から引く。型（Icicle/Frostbeam）を独立した `Job` にしたのと
同じく、シーズンが違えば別の `Job` を定義する（共有部分はコードで再利用する）。

コンテンツはシーズン間で `name` を揃える（ローテーションの文字列を共有するため）。
名前の一意性はシーズンの中でだけ求める。
"""

from dataclasses import dataclass, field

from game_data.stat_conversion import StatConversion


@dataclass(frozen=True)
class Season:
    id: str

    name: str

    # 生ステータス → 率の変換（分母）
    stat_conversion: StatConversion = field(default_factory=StatConversion)

    # 敵の基礎防御力（DamageCalculator._defense_multiplier）
    defense_physical: float = 2786
    defense_magic: float = 565

    # 名前で引く一覧（`CharacterBuilder.equip_factor`・最適化の候補）
    factors: tuple = ()
    factor_patterns: tuple = ()
    imagines: tuple = ()
    modules: tuple = ()

    # 敵の祈願防御力（S4 の祈願防御係数 1 − D ÷ (D + 分母)）。None なら掛けない（S3）
    season_defense: float | None = None
    season_defense_denominator: float = 5000

    # シーズン強度（CharacterStat.season_strength）をダメージ計算に使うか。S4 の祈り強度は使う。
    # S3 の滅妄強度はモデルに入れていない（装備から値は入るが、使わないので最適化も測らない）
    uses_season_strength: bool = False

    # スキルの複数対象のタグ（`Skill.target_tag`）をシーズンで差し替える（スキル名, タグ）の並び。
    # S4 はバーニングラッシュとフレイムスピンを範囲攻撃と同じ減衰にした（日本版のアップデート予告）
    target_tags: tuple = ()

    # 重なって発動したフレイムスピンの、先の発動の最中に来るヒットを落とすか（S3 の実測の挙動）。
    # S4 の予告「フレイムスピンが複数同時に発動したとき、ダメージが正常に発生しない問題を修正」で落とさなくなるとした（仮）
    flame_spin_overlap_drops: bool = True

    # 同時に存在できるフレイムスピンの数（0 なら上限なし）と、1つが残る秒（発動から）。上限に達しているときの発動は
    # 何も出ない（`FlameSpin.attacks_for`）。S4 は3つ・3.37秒（S4炎舞3分320金の実測: 108回の発動のうち、それより前の
    # 3.32〜3.42秒以内に3つ（落ちたものは数えない）があった10回だけヒットが無く、ヒット数が実測の582とちょうど合う）
    flame_spin_max_active: int = 0
    flame_spin_lifetime: float = 0.0

    # イマジンを押してからアクティブのバフが付くまでの秒（`Imagine.on_use`）。S3 は押した時点（0）。
    # S4 は0.54秒（S4炎舞3分320紫のムークボス。S4炎舞3分5体のヘヴンスカイ・イゴレウスのバフが、記録の付いた時刻から
    # ちょうど20秒で消える＝押した時点から付けると0.54秒早く消えていた）
    imagine_buff_delay: float = 0.0

    def target_tag(self, skill):
        """そのスキルの複数対象のタグ（シーズンの差し替えがあればそちら）。"""
        name = getattr(skill, "name", None)
        for skill_name, tag in self.target_tags:
            if skill_name == name:
                return tag
        return getattr(skill, "target_tag", "single")

    def factor_pattern(self, pattern_id):
        for pattern in self.factor_patterns:
            if pattern.id == pattern_id:
                return pattern
        names = ", ".join(p.id for p in self.factor_patterns)
        raise ValueError(
            f"unknown factor pattern in {self.id}: {pattern_id!r}（有効な名前: {names}）"
        )

    def factor(self, name):
        for factor in self.factors:
            if factor.name == name:
                return factor
        raise ValueError(f"unknown factor in {self.id}: {name!r}")
