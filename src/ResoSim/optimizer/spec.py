"""最適化が扱う「ビルドの選択」の値型。

最適化は候補を大量に作ってプロセスをまたいで評価するので、候補は**文字列とタプルだけ**で
表す（`BuildSpec`）。ハッシュできるのでキャッシュのキーになり、pickle も軽く、
そのまま人が読める形で出力できる。`Equipment` などのゲームデータへの解決は
`build_character` が1箇所で行う。

選択の余地が無いもの（ジョブ・因子パターン・アビリティツリー・素のステータス・
モジュール）は `Template` が持ち、`BuildSpec.template` の名前で引く
（ワーカープロセスへは名前だけを送る）。
"""

from dataclasses import dataclass, field, replace
from typing import Callable

from game_data.character_builder import CharacterBuilder
from game_data.equipment.equipment import make_equipment
from game_data.equipment.equipment_set import equipment_set
from game_data.factors.factor_build import FactorBuild
from game_data.imagines.registry import IMAGINE_REGISTRY, imagine_name, split_refine
from game_data.skills.skill_grades import check_rank
from game_data.skills.skill_rank_tables import MAX_GRADE, MAX_LEVEL
from optimizer.battle import LEGACY_ATTACKING_DUMMY, normalize as normalize_battle
from optimizer.battle import (
    condition as battle_condition, duration as battle_duration,
    party_effects as battle_party_effects, setup as battle_setup,
    target as battle_target,
)

_IMAGINE_NAMES = frozenset(imagine.name for imagine in IMAGINE_REGISTRY)


@dataclass(frozen=True)
class PieceSpec:
    """装備1部位の選択（`make_equipment` の引数を文字列で持つ）。"""

    slot: str
    level: int
    kind: str
    sub_stats: tuple = ()
    rare_stat: str | None = None
    gem: str | None = None
    gem_grade: str | None = None
    series: str | None = None
    # 完成度（S4 の極・匠。1〜100）と品質（gold/purple）。既定は従来どおりの金・完成度100
    completeness: int = 100
    quality: str = "gold"
    # 武器改造の効果（蒼海・暁光の武器のレアステータス①〜④。名前か None の4つ組。空なら付けていない）
    mods: tuple = ()

    def to_equipment(self):
        return make_equipment(
            self.slot, self.level, self.sub_stats,
            rare_stat=self.rare_stat, gem=self.gem, kind=self.kind,
            gem_grade=self.gem_grade, series=self.series,
            completeness=self.completeness, quality=self.quality, mods=self.mods,
        )


def normalize_skill_ranks(skills, ranks):
    """スキルの並びとランク・レベルをそろえた形 (skills, skill_ranks) にする。

    `skills` に書いたランク（`"twin_rush:0"`）は `skill_ranks` へ移し、既定（G6・Lv30）のものは書かない。
    名前の順に並べるので、同じ中身なら同じビルドになる。
    """
    table = {name: (grade, level) for name, grade, level in ranks}
    names = []
    for spec in skills:
        name, grade = split_refine(spec)
        if grade is None or name in _IMAGINE_NAMES:
            names.append(spec)
            continue
        names.append(name)
        table[name] = (grade, table.get(name, (None, MAX_LEVEL))[1])
    return tuple(names), tuple(
        (name, *check_rank(name, *rank)) for name, rank in sorted(table.items())
        if tuple(rank) != (MAX_GRADE, MAX_LEVEL)
    )


@dataclass(frozen=True)
class BuildSpec:
    """最適化の対象になる選択の一式。

    - `abilities` … 選んだアビリティノードのid（順序は問わない。組むときに並べ直す）
    - `skills` … `.skill(...)` で装備するスキル（マスタリー＋イマジン）
    - `skill_ranks` … スキルのランク・レベル `((名前, ランク, レベル), ...)`（`game_data/skills/skill_grades.py`）。
      G6・Lv30 のものは書かない。キャラクターが持つ性質なので、最適化は動かさず付いて回る（スキルを差し替えても残る）。
      `skills` に `"twin_rush:0"` の形で書いたランクもここへ移す（`normalize_skill_ranks`）
    - `factor_selections` … 因子パターンの分岐の選択（`FactorBranch.option` の番号。2択なら 0=左/1=右。
      None は選ばない——S4 の祈願心相晶で、解放されていない分岐は None）
    - `oath_level` … 心相晶のレベル（S4。1〜100。`factor_patterns/oath.py`）。耐久力・祈り強度を足し、
      解放されていない段を効かなくする。None ならすべて解放・加算なし。最適化は動かさない
    - `removed_nodes` … 外した心相儀の固定のノード（祈願心相晶の固有効果 "core"・精錬 "refinement"。
      `FactorNode.removable`）。精錬を外すとそれより後の段にも進めない。空なら従来どおり。最適化は動かさない
    - `factors` … 装備する因子の名前（グレード込み。例 `polarity_x2_g10`）
    - `equipment` … `PieceSpec` のタプル
    - `consumables` … 使う料理と薬の名前（それぞれ1つまで。`game_data/consumables.py`）
    - `rotation` … ローテーションの手順（`scenarios/rotation_script.py` の `RotationScript`）。
      None ならテンプレートの既定（`Template.rotation_script`）
    - `allies` … 味方から受けるバフ（`game_data/allies.py` の `"名前"` / `"名前:引数=値"`）。
      **最適化の条件**で、最適化はこれを動かさない（出発点に書いたものがずっと付いて回る）
    - `modules` … パワーコアごとの合計リンクレベル `((名前, 合計), ...)`。None ならテンプレートの
      ものを使う。`module_links` はリンク効果の数（None なら合計どおり）。どちらも最適化では
      動かさず、モジュールの価値表（`optimizer/module_values.py`）が効果を切り分けて測るのに使う
    - `imprints` … 映痕（S4。`"効果:値"`。`game_data/imprints/imprint.py`）。モジュールと同じく
      手に入るものが乱数で決まるが、最適化は同じ品質のまま効果を替えて選ぶ（`Optimizer.optimize_imprints`。因子を替えても回路に収まるよう、
      S4 のプリセットは因子を一番上のグレードから選ぶ）。`extra_imprint_circuits` は「ステータス/クラスタイプ」の回路を
      足す数で、映痕の価値表（`optimizer/imprint_values.py`）が1つ足したときの価値を測るのに使う
    - `stat_offsets` … 素のステータスへ足す `((フィールド名, 量), ...)`。ステータスの重みを
      シミュレーションで測るときの摂動用で、最適化の結果には入らない
    - `stat_overrides` … キャラクターのレベルなどで決まり、まだモデルに無い基礎値の上書き
      `((名前, 値), ...)`（名前は `STAT_OVERRIDES`。GUI で入力する）。最適化は動かさず、そのまま付いて回る
    - `refinement` … 精錬（部位ごとのレベル `((部位, レベル), ...)`。`game_data/equipment/refinement.py`）。
      None ならテンプレートの既定（`Template.refinement`。`refinement_of`）。装備とは別に部位が持つので、
      最適化は動かさず付いて回る（装備を替えてもそのまま）
    - `battle` … 戦闘の条件（戦闘時間・攻撃する対象）の上書き `((キー, 値), ...)`（`optimizer/battle.py`）。
      空ならテンプレートのまま。味方のバフと同じく最適化の条件で、動かさない
    """

    template: str
    abilities: frozenset
    skills: tuple
    factor_selections: tuple
    factors: tuple
    equipment: tuple
    consumables: tuple = ()
    rotation: object = None
    stat_offsets: tuple = ()
    allies: tuple = ()
    modules: tuple | None = None
    module_links: int | None = None
    imprints: tuple = ()
    extra_imprint_circuits: int = 0
    stat_overrides: tuple = ()
    battle: tuple = ()
    oath_level: int | None = None
    refinement: tuple | None = None
    removed_nodes: tuple = ()
    skill_ranks: tuple = ()

    def __post_init__(self):
        skills, ranks = normalize_skill_ranks(self.skills, self.skill_ranks)
        object.__setattr__(self, "skills", skills)
        object.__setattr__(self, "skill_ranks", ranks)

    def with_(self, **changes):
        return replace(self, **changes)

    def __setstate__(self, state):
        # 精錬を持つ前の pickle（`best.pkl` など）。精錬攻撃力の基礎値を上書きしていれば、その値は精錬込みなので
        # 精錬なし、上書きしていなければテンプレートの既定（以前は基礎値に精錬の分が入っていた）
        if "refinement" not in state:
            overrides = dict(state.get("stat_overrides") or ())
            state = dict(state, refinement=() if _overrides_refinement(overrides) else None)
        state = dict(state)
        if not state.pop(OATH_ENDURANCE_KEY, False):
            state["stat_overrides"] = without_late_oath_endurance(
                state.get("stat_overrides") or (), state.get("oath_level"))
        # `skills` に書いたランク（`"twin_rush:0"`）を持つ以前の pickle も同じ形に直す
        state["skills"], state["skill_ranks"] = normalize_skill_ranks(
            state["skills"], state.get("skill_ranks") or ())
        # 以前の対象「攻撃してくるかかし1体」は、かかし1体の維持の設定に直す
        battle = state.get("battle") or ()
        if dict(battle).get("target") == LEGACY_ATTACKING_DUMMY:
            state["battle"] = normalize_battle(battle)
        self.__dict__.update(state)

    def __getstate__(self):
        state = {**self.__dict__, OATH_ENDURANCE_KEY: True}
        state.pop("_hash", None)   # 文字列のハッシュはプロセスごとに違う
        return state

    def __hash__(self):
        # 最適化は同じ候補を何度も辞書で引くので、1度だけ求める
        value = self.__dict__.get("_hash")
        if value is None:
            value = hash(tuple(getattr(self, name) for name in self.__dataclass_fields__))
            object.__setattr__(self, "_hash", value)
        return value

    @property
    def imagines(self):
        """装備しているイマジン（`"muku_boss:3"` のように凸が付いていればそのまま）。"""
        candidates = template(self.template).imagines
        return tuple(name for name in self.skills if imagine_name(name) in candidates)

    @property
    def rotation_script(self):
        """実際に使うローテーションの手順（未指定ならテンプレートの既定）。"""
        return self.rotation if self.rotation is not None else template(self.template).rotation_script


@dataclass(frozen=True)
class Template:
    """ビルドのうち最適化で動かさない部分。

    `rotation(imagines, script)` は装備しているイマジンの名前と手順の列（`RotationScript`）を
    受け取ってローテーションを返す。`rotation_script` はその既定、`rotation_moves` は
    ローテーションの最適化が挿し込む手順の候補、`rotation_wait_targets` は「待つ」の対象に
    選べるスキル、`rotation_conditions` は手順に付けてみる条件の候補
    （`scenarios/rotation_conditions.py` の書き方）。
    `stasis_capacity` は恒常性の枠（出どころ未特定で直接足しているもの。
    `scenarios/twin_striker_crimson.py` 参照）。
    """

    name: str
    job: object
    factor_pattern: object
    ability_pattern: object
    stat: object
    modules: tuple
    rotation: Callable
    setup: Callable | None = None
    # 開始状態の説明（`setup` が作る状態。画面・レポートに出す。戦闘の条件の `start_<リソース>` で上書きできる）
    start_label: str = ""
    # `setup` の後に当てる既定の開始状態 `((名前, 割合), ...)`（`optimizer/battle.py` の `START_RESOURCES` の名前）。
    # リソースではないもの（双炎ランク）のため。戦闘の条件の `start_<名前>` が優先する
    start_defaults: tuple = ()
    duration: float | None = None
    # 戦闘時間を最初のヒットから数える（`Simulator.run(from_first_hit=...)`。ゲームの計測と同じ）
    clock_from_first_hit: bool = True
    # 攻撃する対象（`engine/battle/target.py` の `Target`）。None なら対象のモデル無し
    target: object | None = None
    # 選べるスキルのうちイマジン枠の候補（名前。凸は付けない）。ローテーションへ渡すのに使う
    imagines: tuple = ()
    extra_capacities: tuple = field(default=())   # ((FactorType, amount), ...)
    rotation_script: object = None
    rotation_moves: tuple = ()
    rotation_wait_targets: tuple = ()
    rotation_conditions: tuple = ()
    # ローテーションの最適化が、今のローテーションとは別に登ってみる出発点（`RotationScript` の並び）
    rotation_starts: tuple = ()
    # マスタリースキル枠の候補（名前）。最適化はこの中で1つずつ差し替える（空なら動かさない）
    mastery_skills: tuple = ()
    # マスタリースキルを枠に入れたときに挿してみる手順 `((名前, ((手順, ...), ...)), ...)`。
    # 書いていないスキルは `(("press", 名前),)`
    mastery_moves: tuple = ()
    # 名前を書かずにスキルに頼る手順の種類 → スキル名 `((種類, スキル名), ...)`。外したスキルに
    # 頼る手順はローテーションから取り除く（炎舞の `("crimson",)` はラーヴァが無いと出ない）
    rotation_step_skills: tuple = ()
    # `modules` の元になったモジュール個体（`ModuleItem`。手持ちから選び直すときの「今の一式」）
    module_items: tuple = ()
    # 因子の候補から外す因子（グレードを除いた名前。例 `twin_striker_x9`）。別の型の因子など
    excluded_factors: tuple = ()
    # 精錬の既定（`BuildSpec.refinement` が None のとき。`((部位, レベル), ...)`）
    refinement: tuple = ()


_TEMPLATES = {}


def register_template(tpl):
    _TEMPLATES[tpl.name] = tpl
    return tpl


def template(name):
    if name not in _TEMPLATES:
        # ワーカープロセスでは登録が済んでいないので、既知のテンプレートを読み込む
        from optimizer import presets  # noqa: F401  (import で登録される)
    try:
        return _TEMPLATES[name]
    except KeyError:
        raise ValueError(
            f"Unknown template: {name!r}. available: {sorted(_TEMPLATES)}"
        ) from None


def selections_of(spec):
    """分岐の選択（None は選ばない）。"""
    return tuple(None if c is None else int(c) for c in spec.factor_selections)


def factor_capacities(spec):
    """その選択で得られる因子の枠（FactorType → 数）。"""
    tpl = template(spec.template)
    capacities = {}
    pattern = tpl.factor_pattern
    for node in pattern.active_nodes(selections_of(spec), spec.oath_level, spec.removed_nodes):
        for capacity in node.capacities:
            capacities[capacity.factor_type] = (
                capacities.get(capacity.factor_type, 0) + capacity.amount
            )
    for factor_type, amount in tpl.extra_capacities:
        capacities[factor_type] = capacities.get(factor_type, 0) + amount
    return capacities


def ordered_abilities(pattern, selected):
    """選んだノードを `CharacterBuilder.ability` が受け付ける順に並べる。

    親が選ばれたものから順に取り、前半を先に使い切る（後半は前半の点数で解放されるため）。
    並べられないノードが残れば（どの親も選ばれていない）ValueError。
    """
    from game_data.ability_patterns.ability_node import FIRST_HALF

    remaining = set(selected)
    placed = set()
    order = []
    while remaining:
        ready = sorted(
            node_id for node_id in remaining
            if not pattern.find_parents(node_id)
            or any(p.id in placed for p in pattern.find_parents(node_id))
        )
        first = [n for n in ready if pattern.find_node(n).section == FIRST_HALF]
        batch = first or ready
        if not batch:
            raise ValueError(f"unreachable ability nodes: {sorted(remaining)}")
        order.extend(batch)
        placed.update(batch)
        remaining.difference_update(batch)
    return tuple(order)


# 上書きできる基礎値（`BuildSpec.stat_overrides`）。`CharacterStat` のフィールドは素のステータスを置き換え
# （装備の分はその上に足される）、`stamina_max` はジョブのスタミナの上限を置き換える
# 心相晶の Lv31 からの耐久力（1つにつき+100）を基礎値の外で足すようになった後の形、の印（JSON・pickle）
OATH_ENDURANCE_KEY = "oath_endurance_all_levels"


def without_late_oath_endurance(overrides, oath_level):
    """印の無い以前のビルドの基礎値の上書きから、Lv31 からの耐久力の分を引く。

    以前は Lv30 までしか足していなかったので、最大HPに合わせた耐久力の上書きにはその分が入っている。
    上書きしていなければ何もしない。
    """
    from game_data.factor_patterns.oath import ENDURANCE_PER_LEVEL, FIRST_TIER

    late = max(int(oath_level or 0) - FIRST_TIER, 0) * ENDURANCE_PER_LEVEL
    return tuple(
        (name, value - late if late and name == "endurance" else value) for name, value in overrides
    )


STAT_OVERRIDES = ("endurance", "season_strength", "atk_refinement", "matk_refinement", "stamina_max")


def _overrides_refinement(overrides):
    return "atk_refinement" in overrides or "matk_refinement" in overrides


def refinement_of(spec):
    """そのビルドの精錬（None ならテンプレートの既定）。"""
    return template(spec.template).refinement if spec.refinement is None else spec.refinement


def _with_resource_maximum(job, name, maximum):
    resources = tuple(
        replace(r, maximum=maximum) if r.name == name else r for r in job.resources
    )
    return replace(job, resources=resources)


def build_character(spec):
    """`BuildSpec` から `Character` を組む（最適化の評価はすべてここを通る）。"""
    tpl = template(spec.template)
    overrides = dict(spec.stat_overrides)
    unknown = set(overrides) - set(STAT_OVERRIDES)
    if unknown:
        raise ValueError(f"上書きできない基礎値: {sorted(unknown)}（{STAT_OVERRIDES}）")
    job = tpl.job
    stamina = overrides.pop("stamina_max", None)
    if stamina is not None:
        job = _with_resource_maximum(job, "stamina", float(stamina))
    builder = CharacterBuilder(
        job=job, pattern=tpl.factor_pattern, ability_pattern=tpl.ability_pattern,
    )
    if spec.oath_level is not None:
        builder.oath_level(spec.oath_level)
    if spec.removed_nodes:
        builder.remove_factor_nodes(*spec.removed_nodes)
    builder.apply_factor_build(FactorBuild(
        pattern=tpl.factor_pattern, selections=selections_of(spec),
    ))
    for factor_type, amount in tpl.extra_capacities:
        builder.factor_capacity(factor_type, amount)

    stat = tpl.stat
    if overrides:
        stat = replace(stat, **{name: float(value) for name, value in overrides.items()})
    if spec.stat_offsets:
        stat = replace(stat, **{
            name: getattr(stat, name) + amount for name, amount in spec.stat_offsets
        })
    builder.stat(stat)
    builder.equipment(equipment_set(*(p.to_equipment() for p in spec.equipment)))
    for slot, level in refinement_of(spec):
        builder.refinement(slot, level)
    for name in spec.skills:
        builder.skill(name)
    for name, grade, level in spec.skill_ranks:
        builder.skill_rank(name, grade, level)
    builder.ability(*ordered_abilities(tpl.ability_pattern, spec.abilities))
    for name, link_level in (tpl.modules if spec.modules is None else spec.modules):
        builder.module(name, link_level)
    if spec.module_links is not None:
        builder.module_link_total(spec.module_links)
    for name in spec.factors:
        builder.equip_factor(name)
    for imprint in spec.imprints:
        builder.imprint(imprint)
    if spec.extra_imprint_circuits:
        builder.extra_imprint_circuits(spec.extra_imprint_circuits)
    for name in spec.consumables:
        builder.consumable(name)
    for name in spec.allies:
        builder.ally(name)
    condition = battle_condition(spec)
    if condition is not None:
        from game_data.allies import BattleCondition, make_ally
        # 味方のバフの欄に戦闘の状況を自分で書いてあれば、そちらを優先する
        if not any(isinstance(make_ally(name), BattleCondition) for name in spec.allies):
            builder.ally(condition)
    for effect in battle_party_effects(spec):
        builder.ally(effect)
    return builder.build()


def build_rotation(spec):
    """`BuildSpec` のローテーション（`Rotation`）を組む（評価はすべてここを通る）。"""
    imagines = tuple(imagine_name(name) for name in spec.imagines)
    return template(spec.template).rotation(imagines, spec.rotation_script)


def build_scenario(spec):
    """`BuildSpec` を `Scenario` にする（`Scenario.mean()` で評価できる形）。"""
    from scenarios.scenario import Scenario

    tpl = template(spec.template)
    return Scenario(
        id=f"optimized_{tpl.name}",
        display_name=f"{tpl.name} (最適化)",
        build=lambda: build_character(spec),
        rotation=lambda: build_rotation(spec),
        setup=battle_setup(spec, tpl),
        duration=battle_duration(spec, tpl),
        clock_from_first_hit=tpl.clock_from_first_hit,
        target=battle_target(spec, tpl),
    )


def save_spec(path, spec):
    """`BuildSpec` をファイルに保存する（pickle。文字列とタプルだけなので軽い）。"""
    import pickle
    with open(path, "wb") as handle:
        pickle.dump(spec, handle)


def load_spec(path):
    import pickle
    from optimizer.battle import move_conditions
    with open(path, "rb") as handle:
        spec = pickle.load(handle)
    allies, battle = move_conditions(spec.allies, spec.battle)
    return spec if allies == spec.allies else spec.with_(allies=allies, battle=battle)
