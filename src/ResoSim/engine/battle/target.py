"""攻撃する対象（敵）のHPと体数。

「対象のHPが〜のとき」「対象の失ったHPに応じて」という効果のために、対象のHPだけを
持つ最小のモデル。与えたダメージで減り、`invulnerable_ratio` まで減ると無敵になって
それ以上は減らない（測定用の対象がそうなっている）。無敵になってもダメージの記録
（`SimulationResult`）は続く——DPS を測る用途なので、HP の減り方だけを止める。

対象は**任意**。`Simulator(target=None)`（既定）なら `BattleState.target` も None で、
対象のHPを見る効果は従来どおり「条件が常に最大で成立している」ものとして振る舞う
（`game_data/battle_helpers.py` の `target_state` 参照）。既存のシナリオはそのまま動く。

**複数体**（`Target.count`、1〜5）: 同じ定義（最大HP・初期HP）の敵が `count` 体いて、
攻撃は生きている敵のうちスキルの届く範囲（`Skill.max_targets`。None なら全員）に当たる。
ダメージはタグで変わる（`spread`）: 単体タグは当たった体数の表（`SINGLE_TARGET_FALLOFF`。何体が100%で残りが何%か）、範囲タグは
当たった体数の表（`MULTI_TARGET_DAMAGE`）。HPを見る効果（`hp`/`ratio`/`lost_ratio`）は
**生きている先頭の敵**を見る。撃破（`mortal=True` のとき、HPが0になった敵は以後当たらない）は
`Modifier.on_kill` で通知する。既定の `count=1, mortal=False` は従来と完全に同じ振る舞い。
"""

from dataclasses import dataclass

# 範囲タグ（ゲーム内の説明: 対象が多いほど強い。全対象へのダメージが同時に減衰する）:
# 当たった体数 → 1体あたりのダメージ倍率。範囲タグのスキルを訓練用ダミーで測った実測
# （スタレゾふぁん！「ダメージ計算式」 https://blueprotocol-fan.com/bpsr-damage-formula/ 。
# 著者はルールを調べておらず、1〜5体の表だけ）
MULTI_TARGET_DAMAGE = {0: 0.0, 1: 1.0, 2: 1.0, 3: 1.0, 4: 0.812, 5: 0.718}
MAX_TARGETS = 5
# 敵の種別（`Target.rank`）と表示名
RANKS = ("normal", "elite", "boss")
RANK_LABELS = {"normal": "ノーマル", "elite": "精鋭", "boss": "ボス"}
# 単体タグ（対象が少ないほど強い。主対象は減衰せず、他の対象は急激に減衰する）:
# 当たった体数 → (100%で当たる体数, 残りの1体あたりの倍率)。生きている先頭から順に100%の側になる。
# バーニングクロスの新品のかかしへの実測（会心どうしの比。2体は両方100%、4体に当てると 62.03k/130.60k＝47.5%、
# 5体に当てると 52.39k/137.88k＝38.0%で、100%は主対象の1体だけ）。会心でも会心でなくても同じ割合
# （5体のラーヴァ・クリムゾンは会心の有無によらず38%、1分間の測定の4体のクロスも約47%）。
# ラーヴァ・クリムゾンの5体の行も同じ値だったので、ほかのスキルもこの表を使う。
# スキルごとに違えば `Skill.single_target_falloff` に同じ形の表を書く
SINGLE_TARGET_FALLOFF = {1: (1, 1.0), 2: (2, 1.0), 3: (1, 0.633), 4: (1, 0.475), 5: (1, 0.38)}


def extra_target_rate(tag, reached):
    """`reached` 体に当たった攻撃がもう1体にも当たるとしたときの、その1体へのダメージの倍率（主対象のダメージに対する比）。"""
    more = min(reached + 1, MAX_TARGETS)
    if tag == "full":
        return 1.0
    if tag == "area":
        return MULTI_TARGET_DAMAGE[more] / MULTI_TARGET_DAMAGE[min(reached, MAX_TARGETS)]
    full, rate = SINGLE_TARGET_FALLOFF[more]
    return 1.0 if full >= more else rate


@dataclass(frozen=True)
class Target:
    """対象の定義（戦闘をまたいで共有してよい不変の値）。"""

    max_hp: float
    # HPがこの割合まで減ると無敵になり、それ以上は減らない
    invulnerable_ratio: float = 0.0
    # 戦闘開始時のHPの割合（削れた状態の対象から始めたいとき）
    initial_ratio: float = 1.0
    # 対象の祈り強度（S4）。None なら祈り強度の差による増減を掛けない（S3 のシナリオはすべて None）
    season_strength: float | None = None
    # 過去のシーズンのフィールドの敵・レイドボス（S4: 与ダメージ+100%）
    past_season: bool = False
    # 敵の数（1〜5。同じ最大HP・初期HPの敵が並ぶ）
    count: int = 1
    # True なら、無敵のライン（invulnerable_ratio）が0のときHPが0になった敵は撃破されて以後当たらない
    mortal: bool = False
    # 配置: 幻夢の断罪の追加発動（本体が当たった敵から3m以内の全員に当たる）で、1体が3mの外にいる確率。
    # 0 なら配置を考えない（全員に当たる。実戦想定）。測定用のかかし5体は 9/13
    # （scenarios/targets.py の FIVE_DUMMIES）
    judgment_echo_miss_chance: float = 0.0
    # 敵の種別（`RANKS`）: ノーマル `normal`・精鋭 `elite`・ボス `boss`（ゲームのモンスターの3種類）。
    # 「精鋭以上の対象へ」（精鋭打撃・焚攻・料理。`battle_helpers.target_is_elite`）は精鋭とボスに、
    # 「対ボスダメージ」（装備のレアステータス。`WorkingStat.boss_dmg_bonus`）はボスにだけ乗る。
    # 1体の測定用のかかしは精鋭、5体のかかし（scenarios/targets.py）はノーマル（ゲーム内で確認）。
    # 既定のボスは、種別を持つ前（精鋭以上・対ボスダメージは無条件）と同じ結果になる
    rank: str = "boss"
    # 対象が祈願防御力を持つか（S4 の祈願防御係数を掛けるか。`DamageCalculator._season_defense_multiplier`）。
    # **測定用のかかしは持たない**（祈り強度の補正が掛からないのと同じ。S4炎舞3分320紫の実測で、掛けると全スキルが
    # 一様に0.7倍＝1 − 2142÷7142 になり、外すと合計が −0.9%。ゲーム内で確認）。S3 は祈願防御が無いので関係しない
    season_defense: bool = True

    def __post_init__(self):
        if self.max_hp <= 0:
            raise ValueError(f"max_hp は正の値にすること (given {self.max_hp})")
        for name in ("invulnerable_ratio", "initial_ratio", "judgment_echo_miss_chance"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} は 0~1 で書くこと (given {value})")
        if self.rank not in RANKS:
            raise ValueError(f"rank は {RANKS} のどれか (given {self.rank!r})")
        if not 1 <= self.count <= MAX_TARGETS:
            raise ValueError(f"count は 1~{MAX_TARGETS} で書くこと (given {self.count})")

    @property
    def elite(self):
        """精鋭以上（精鋭かボス）か。"""
        return self.rank in ("elite", "boss")

    @property
    def boss(self):
        return self.rank == "boss"


class TargetState:
    """1回の戦闘の中での対象のHP（`BattleState.target`）。"""

    def __init__(self, target):
        self.target = target
        # 無敵になるラインより下からは始めない
        start = max(self.floor, target.max_hp * target.initial_ratio)
        self.hps = [start] * target.count
        self._defeated = [False] * target.count

    @property
    def count(self):
        return self.target.count

    @property
    def multi(self):
        """複数体、または撃破がある（ダメージを体数で割り振る必要がある）。"""
        return self.target.count > 1 or self.target.mortal

    def _lead(self):
        """HPを見る効果が参照する敵（生きている先頭。全滅していれば先頭）。"""
        for index, defeated in enumerate(self._defeated):
            if not defeated:
                return index
        return 0

    @property
    def alive_count(self):
        return self._defeated.count(False)

    def alive_indices(self):
        """生きている敵の番号（先頭から。`spread` の並びと同じ順）。"""
        return [i for i, defeated in enumerate(self._defeated) if not defeated]

    def ratio_of(self, index):
        """`index` 番の敵の残りHPの割合。"""
        return self.hps[index] / self.target.max_hp

    @property
    def hp(self):
        return self.hps[self._lead()]

    @hp.setter
    def hp(self, value):
        self.hps[self._lead()] = value

    @property
    def max_hp(self):
        return self.target.max_hp

    @property
    def floor(self):
        """これより下には減らないHP（無敵になるライン）。"""
        return self.target.max_hp * self.target.invulnerable_ratio

    @property
    def ratio(self):
        """残りHPの割合（0~1）。"""
        return self.hp / self.target.max_hp

    @property
    def lost_ratio(self):
        """失ったHPの割合（0~1）。"""
        return 1.0 - self.ratio

    @property
    def invulnerable(self):
        return self.hp <= self.floor

    @staticmethod
    def damage_multiplier(hit_count):
        """範囲タグ: 当たった体数 → 1体あたりのダメージ倍率（`MULTI_TARGET_DAMAGE`）。"""
        return MULTI_TARGET_DAMAGE[min(hit_count, MAX_TARGETS)]

    def reach(self, skill=None, attack=None):
        """その攻撃が当たる敵の数（生きている敵のうち、スキルの届く範囲 `Skill.max_targets` と
        ヒットごとの上限 `Attack.max_targets` まで）。"""
        return len(self.struck_indices(skill, attack))

    def struck_indices(self, skill=None, attack=None):
        """その攻撃が当たる敵の番号（`spread` の並びと同じ順）。

        既定は生きている敵の先頭から、届く範囲（`Skill.max_targets`・`Attack.max_targets`）まで。
        当たる敵が決まっている攻撃（`Skill.target_indices`。敵ごとに抽選したイラプション）は、その敵のうち生きているもの。
        """
        indices = getattr(skill, "target_indices", None)
        if indices is None:
            alive = self.alive_indices()
        else:
            alive = [i for i in indices if not self._defeated[i]]
        reached = len(alive)
        for limit in (getattr(skill, "max_targets", None), getattr(attack, "max_targets", None)):
            if limit is not None:
                reached = min(reached, limit)
        return alive[:reached]

    def spread(self, damage, skill, attack=None, tag=None):
        """主対象へのダメージ `damage` を、当たる敵ごとのダメージの並び（生きている順）に直す。

        単体タグ（`Skill.target_tag == "single"`。既定）は体数の表（`SINGLE_TARGET_FALLOFF`）の数だけ100%・残りは表の倍率、
        範囲タグ（`"area"`）は全員が当たった体数の表（`MULTI_TARGET_DAMAGE`）の倍率、
        `"full"` は全員が減衰なし（100%）。`tag` を渡すとスキルのタグの代わりに使う（シーズンの差し替え）。
        """
        reached = self.reach(skill, attack)
        if reached == 0:
            return []
        if tag is None:
            tag = getattr(skill, "target_tag", "single")
        if tag == "full":
            return [damage] * reached
        if tag == "area":
            return [damage * self.damage_multiplier(reached)] * reached
        full, rate = self.single_falloff(skill, reached)
        return [damage] * full + [damage * rate] * (reached - full)

    def single_falloff(self, skill, reached):
        """単体タグ: (100%で当たる体数, 残りの倍率)。表は当たった体数で引く。"""
        table = getattr(skill, "single_target_falloff", None) or SINGLE_TARGET_FALLOFF
        row = table[min(reached, MAX_TARGETS)]
        full, rate = row
        return min(full, reached), rate

    def take(self, damage):
        """先頭の敵のダメージでHPを減らす（無敵のラインで頭打ち）。実際に減った量を返す。"""
        before = self.hp
        self.hp = max(self.floor, before - damage)
        return before - self.hp

    def hit(self, damages, indices=None):
        """`indices`（既定は生きている敵の先頭から）の敵へ順に `damages` を当てる。この攻撃で撃破された敵の数を返す。"""
        kills = 0
        for index, damage in zip(self.alive_indices() if indices is None else indices, damages):
            self.hps[index] = max(self.floor, self.hps[index] - damage)
            if self.target.mortal and self.floor <= 0 and self.hps[index] <= 0:
                self._defeated[index] = True
                kills += 1
        return kills
