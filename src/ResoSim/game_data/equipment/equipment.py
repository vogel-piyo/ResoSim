"""装備1点。**選択だけを持ち、数値は持たない**（数値は tables.py が返す）。

この分離が最適化の前提になっている。最適化は「どのステータスをどの段に置くか」という
選択の組み合わせを探索するので、選択（`Equipment`）は軽く・比較可能で・イミュータブル
である必要がある。数値テーブルは実データ更新のたびに変わるが、探索側のコードは
影響を受けない。
"""

from dataclasses import dataclass, replace

from game_data.equipment import fields, tables
from game_data.equipment.equipment_kind import (
    KYOKU,
    RARE_JOB_CHOICE,
    RARE_NONE,
    RARE_WEAPON_MODS,
    EquipmentKind,
    equipment_kind as resolve_kind,
    stage_name,
)
from game_data.equipment.equipment_series import (
    EquipmentSeries,
    allowed_series,
    equipment_series as resolve_series,
)
from game_data.equipment.equipment_slot import EquipmentSlot
from game_data.equipment.gem import NORMAL as GEM_NORMAL, Gem, gem as resolve_gem
from game_data.equipment.rare_stat import (
    RAID_RARE_STATS,
    RareStat,
    rare_stat as resolve_rare_stat,
)
from game_data.equipment.sub_stat import SubStat


# ステータス3（改鋳ステータス）の段。改鋳していなければ付かない（`Equipment.sub_stats` の None）
RECAST_STAGE = 2
# 品質（S4）。紫は極と同じ値で、完成度が `tables.PURPLE_MAX_COMPLETENESS` まで・レアステータスが付かない
GOLD = "gold"
PURPLE = "purple"
QUALITIES = (GOLD, PURPLE)
QUALITY_DISPLAY_NAMES = {GOLD: "金", PURPLE: "紫"}


@dataclass(frozen=True)
class Equipment:
    """1部位分の装備。

    `sub_stats` は**プレイヤーが選ぶ段だけ**を段番号順に並べたもので、
    `kind.chosen_stages` と同じ長さ・同じ順になる。

    - 極 → 3個（ステータス1・2・3）
    - 匠 → 2個（ステータス1・3。ステータス2の段が無い）
    - 虚妄 → 1個（ステータス3のみ。1・2はジョブの型で固定される）
    - レイド武器 → 0個（1・2は型で固定され、改鋳ステータスの段が無い。
      レアステータスだけは型ごとの5種から1つ選ぶ）
    - 蒼海・暁光 → 0個（レイド武器と同じ段構成。レアステータスは `rare_stat` ではなく `mods` に4つ）

    段どうしでステータスが重複してよいかは種別が決める（`kind.restricted_stages`
    同士だけが重複禁止）。重複した場合は同じフィールドに加算される。

    ステータス3（改鋳ステータス。段2）は**改鋳していなければ付かない**ので None にできる（何も足さない）。
    """

    slot: EquipmentSlot
    level: int
    kind: EquipmentKind = KYOKU
    sub_stats: tuple = ()
    rare_stat: RareStat | None = None
    gem: Gem | None = None
    # 埋め込んだジェムの等級（通常/精/極）。`Gem` は等級ごとの効果を全部持つカタログ側の
    # オブジェクトで、そのどれを選んだかはこちらが持つ（sub_stats と同じ「選択」）。
    gem_grade: str = GEM_NORMAL
    # 装備のシリーズ（例: 虚妄の「幻夢」「虚蝕」）。同じ種別の中でシリーズだけが違い、
    # 数値には一切影響しない——効くのは何部位揃えたかで決まるセット効果だけで、
    # そちらは `EquipmentSet.set_modifiers()` が Modifier として返す。
    # 省略可（None ならセット効果なし）。
    series: EquipmentSeries | None = None
    # 完成度（S4 の極・匠。1〜100）。数値は完成度1と100の間を直線で補う（`tables.completeness_value`）。
    # 100（既定）なら従来どおり。完成度を持たない装備（S3・虚妄・レイド武器など）は100だけ
    completeness: int = tables.MAX_COMPLETENESS
    # 品質（金/紫）。紫は S4 の極だけで、完成度が80まで・レアステータスが付かない。値は同じ完成度の極と同じ
    quality: str = GOLD
    # 武器改造の効果（蒼海・暁光の武器のレアステータス①〜④。`RareStat` か None の4つ組。空なら何も付けていない）。
    # ①②は共通の5種（同じものは選べない。仮）、③はレイド武器と同じ型ごとの5種、④は型ごとの3種（`tables.weapon_mod_choices`）
    mods: tuple = ()

    # ----------------------------------------------------------------
    # 検証
    # ----------------------------------------------------------------

    def validate(self, main_stat, job_id=None):
        """ジョブのメインステータスに照らして装備の正当性を検証する。

        出現しないステータスやレアステータスの種類はメインステータスに依存するため、
        `Equipment` 単体では判定できない。ジョブを知っている呼び出し側
        （`CharacterBuilder.equip`）から呼ぶ。

        レイド武器のレアステータスだけは候補が**ジョブの型**で決まるので `job_id` も
        受け取る。省略した場合はレイド武器用のレアステータスであることだけを確かめ、
        型ごとの候補に入っているかは見ない。
        """
        if not self.kind.allows_slot(self.slot):
            raise ValueError(
                f"{self.kind.display_name} は {self.slot.display_name} に着けられない。 "
                f"available: {[s.display_name for s in self.kind.allowed_slots]}"
            )

        if not self.kind.allows_level(self.level):
            raise ValueError(
                f"{self.kind.display_name} に装備レベル {self.level} は無い。 "
                f"available: {sorted(self.kind.allowed_levels)}"
            )

        if self.series is not None and self.series not in allowed_series(self.kind, self.level):
            available = allowed_series(self.kind, self.level)
            raise ValueError(
                f"{self.slot.display_name}: シリーズ {self.series.name} は "
                f"Lv{self.level} の{self.kind.display_name}には無い（シリーズはシーズンの合う装備にだけ付く）。 "
                f"available: {sorted(s.name for s in available)}"
            )

        self._validate_completeness()

        chosen = self.kind.chosen_stages
        if len(self.sub_stats) != len(chosen):
            raise ValueError(
                f"{self.slot.display_name}: {self.kind.display_name} が選べるのは "
                f"{[stage_name(s) for s in chosen]} の {len(chosen)} 個 "
                f"(given {len(self.sub_stats)})"
            )

        for stage, sub in zip(chosen, self.sub_stats):
            if sub is None:
                if stage != RECAST_STAGE:
                    raise ValueError(
                        f"{self.slot.display_name}: 未選択にできるのはステータス3（改鋳）だけ（{stage_name(stage)}）"
                    )
                continue
            allowed = tables.allowed_sub_stats(self.kind, stage, self.slot, main_stat)
            if sub not in allowed:
                raise ValueError(
                    f"{self.slot.display_name}: {sub.display_name} は "
                    f"{main_stat} の {self.slot.display_name}（{self.kind.display_name}・"
                    f"{stage_name(stage)}）には出現しない。 "
                    f"available: {[s.display_name for s in allowed]}"
                )

        self._validate_restricted_are_distinct()
        self._validate_weapon_pair(job_id)
        self._validate_mods(job_id)

        if self.rare_stat is not None:
            if self.kind.rare_stat_source in (RARE_NONE, RARE_WEAPON_MODS):
                raise ValueError(
                    f"{self.slot.display_name}: {self.kind.display_name} に"
                    f"レアステータスは付かない ({self.rare_stat.name})"
                )
            if self.kind.rare_stat_source == RARE_JOB_CHOICE:
                # 候補は部位/メインステータスではなくジョブの型で決まる。型が分からない
                # ときは「レイド武器用のものか」だけ見る（型ごとの絞り込みは
                # CharacterBuilder 経由の検証に任せる）。
                available = (
                    RAID_RARE_STATS if job_id is None
                    else tables.job_rare_stat_choices(job_id)
                )
                if self.rare_stat not in available:
                    where = self.kind.display_name
                    if job_id is not None:
                        where = f"{where}（{job_id}）"
                    raise ValueError(
                        f"{self.slot.display_name}: レアステータス {self.rare_stat.name} は "
                        f"{where}では選べない。 "
                        f"available: {sorted(r.name for r in available)}"
                    )
            elif not self.rare_stat.allows(self.slot, main_stat, self.level):
                available = tables.allowed_rare_stats(self.slot, main_stat, self.level)
                raise ValueError(
                    f"{self.slot.display_name}: レアステータス {self.rare_stat.name} は "
                    f"{main_stat} の {self.slot.display_name}（Lv{self.level}）には"
                    f"付けられない。 available: {sorted(r.name for r in available)}"
                )

        if self.gem is not None:
            if not self.gem.allows(self.slot):
                available = tables.allowed_gems(self.slot)
                raise ValueError(
                    f"{self.slot.display_name}: ジェム {self.gem.name} は"
                    f"この部位に埋め込めない。 "
                    f"available: {sorted(g.name for g in available)}"
                )
            # 等級が存在するか（`Equipment` を直接組んだ場合はここが最初の検証になる）
            self.gem.effects(self.gem_grade)

        return self

    def _validate_completeness(self):
        """完成度と品質（紫は S4 の極だけ・完成度80まで・レアステータス無し）。"""
        if self.quality not in QUALITIES:
            raise ValueError(f"{self.slot.display_name}: 品質 {self.quality!r} は無い。 available: {list(QUALITIES)}")
        if not isinstance(self.completeness, int) or not 1 <= self.completeness <= tables.MAX_COMPLETENESS:
            raise ValueError(
                f"{self.slot.display_name}: 完成度は 1〜{tables.MAX_COMPLETENESS} の整数 (given {self.completeness!r})"
            )
        has = tables.has_completeness(self.kind, self.level)
        if self.completeness != tables.MAX_COMPLETENESS and not has:
            raise ValueError(
                f"{self.slot.display_name}: {self.kind.display_name}{self.level} は完成度を持たない（100だけ）"
            )
        if self.quality == PURPLE:
            if self.kind is not KYOKU or not has:
                raise ValueError(
                    f"{self.slot.display_name}: 紫品質は S4 の極だけ（{self.kind.display_name}{self.level}）"
                )
            if self.completeness > tables.PURPLE_MAX_COMPLETENESS:
                raise ValueError(
                    f"{self.slot.display_name}: 紫品質の完成度は {tables.PURPLE_MAX_COMPLETENESS} まで "
                    f"(given {self.completeness})"
                )
            if self.rare_stat is not None:
                raise ValueError(
                    f"{self.slot.display_name}: 紫品質にレアステータスは付かない ({self.rare_stat.name})"
                )

    def _validate_weapon_pair(self, job_id):
        """S4 の金品質の極の武器のステータス1・2は、クラスの2つの型の推奨ステータスの組だけ（`tables.weapon_sub_stat_pairs`）。"""
        pairs = tables.weapon_sub_stat_pairs(self.kind, self.slot, self.level, self.quality, job_id)
        if pairs is None:
            return
        if tuple(self.sub_stats[:2]) not in pairs:
            raise ValueError(
                f"{self.slot.display_name}: 金品質の極の武器（Lv{self.level}）のステータス1・2は、"
                f"クラスの型の推奨ステータスの組だけ（{job_id}）。 "
                f"available: {[(a.display_name, b.display_name) for a, b in pairs]}"
            )

    def _validate_mods(self, job_id):
        """武器改造の効果（蒼海・暁光の武器だけ。①〜④の枠ごとの候補・①②の重複）。"""
        if not self.mods:
            return
        if self.kind.rare_stat_source != RARE_WEAPON_MODS:
            raise ValueError(
                f"{self.slot.display_name}: 武器改造の効果を付けられるのは蒼海・暁光の武器だけ（{self.kind.display_name}）"
            )
        if len(self.mods) != tables.WEAPON_MOD_SLOTS:
            raise ValueError(
                f"{self.slot.display_name}: 武器改造の効果は①〜④の {tables.WEAPON_MOD_SLOTS} 枠（None で空き） "
                f"(given {len(self.mods)})"
            )
        for position, mod in enumerate(self.mods):
            if mod is None:
                continue
            available = tables.weapon_mod_choices(position, job_id, self.kind, self.level)
            if mod not in available:
                raise ValueError(
                    f"{self.slot.display_name}: 武器改造の{'①②③④'[position]}に {mod.name} は選べない"
                    f"{'' if job_id is None else f'（{job_id}）'}。 available: {[r.name for r in available]}"
                )
        first, second = self.mods[0], self.mods[1]
        if first is not None and first is second:
            raise ValueError(f"{self.slot.display_name}: 武器改造の①と②は同じにできない ({first.name})")

    def mod_modifiers(self):
        """武器改造の効果のうち `Modifier` で効くもの（率・条件つき）。`EquipmentSet.set_modifiers()` が拾う。"""
        return tuple(m.modifier for m in self.mods if m is not None and m.modifier is not None)

    def _validate_restricted_are_distinct(self):
        """「1種出現しない」規則を受ける段どうしは同じステータスにできない（極の1・2）。"""
        seen = {}
        for stage, sub in zip(self.kind.chosen_stages, self.sub_stats):
            if stage not in self.kind.restricted_stages or sub is None:
                continue
            if sub in seen:
                raise ValueError(
                    f"{self.slot.display_name}: {stage_name(seen[sub])} と "
                    f"{stage_name(stage)} は同じにできない ({sub.display_name})"
                )
            seen[sub] = stage

    # ----------------------------------------------------------------
    # 数値への変換
    # ----------------------------------------------------------------

    def contributions(self, main_stat):
        """フィールド名 → 加算値 の辞書を返す。

        武器攻撃力・メインステータス・虚妄/レイド武器の固定サブステータスは、ジョブが
        分からないと**行き先のフィールドが**決まらないので `fields` のセンチネル名のまま
        返す（解決するのは `EquipmentSet.contributions(job)`）。防御力はフィールド名は
        決まっているが**値**がメインステータスの種類で変わるので、`main_stat` を受け取る
        （`validate` と同じ引数）。
        """
        result = {}

        base = tables.base_values(self.kind, self.slot, self.level, main_stat, self.completeness)
        _add(result, "season_strength", base.season_strength)
        _add(result, fields.ATTACK, base.attack)
        _add(result, "defense", base.defense)
        _add(result, fields.MAIN_STAT, base.main_stat)
        # 装備由来の耐久力は HP 計算に使う endurance とは別の受け皿へ入れる
        _add(result, "endurance_gear", base.endurance)

        for stage in self.kind.fixed_stages:
            _add(
                result,
                fields.fixed_sub_stat(stage),
                tables.sub_stat_value(self.kind, self.slot, self.level, stage, self.completeness),
            )

        for stage, sub in zip(self.kind.chosen_stages, self.sub_stats):
            if sub is None:     # 改鋳していないステータス3
                continue
            _add(
                result,
                sub.field,
                tables.sub_stat_value(self.kind, self.slot, self.level, stage, self.completeness),
            )

        if self.rare_stat is not None:
            _add(
                result,
                self.rare_stat.field,
                tables.rare_stat_value(self.rare_stat, self.level),
            )

        # 武器改造の③（生ステータスの足し算で済むもの）。①②④は `mod_modifiers` で効く
        for mod in self.mods:
            if mod is not None and mod.field is not None:
                _add(result, mod.field, tables.rare_stat_value(mod, self.level))

        if self.gem is not None:
            # 1つのジェムが複数の効果を持つ（器用+1010 かつ 万能+880 など）
            for field, value in self.gem.effects(self.gem_grade):
                _add(result, field, value)

        return result

    # ----------------------------------------------------------------
    # 差分生成（最適化が変種を安く作るため）
    # ----------------------------------------------------------------

    def with_sub_stats(self, *sub_stats):
        return replace(self, sub_stats=_coerce_sub_stats(sub_stats))

    def with_level(self, level):
        return replace(self, level=level)

    def with_kind(self, spec):
        """種別だけを差し替える。

        段の数が変わるので、`sub_stats` は新しい種別に合わせて別途入れ直すこと
        （`validate` が個数の不一致を弾く）。
        """
        return replace(self, kind=resolve_kind(spec))

    def with_completeness(self, completeness, quality=None):
        return replace(self, completeness=completeness, quality=self.quality if quality is None else quality)

    def with_rare_stat(self, spec):
        return replace(self, rare_stat=None if spec is None else resolve_rare_stat(spec))

    def with_mods(self, specs):
        """武器改造の効果（①〜④）を差し替える。名前・`RareStat`・None の並び（空なら外す）。"""
        return replace(self, mods=_coerce_mods(specs))

    def with_series(self, spec):
        return replace(self, series=None if spec is None else resolve_series(spec))

    def with_gem(self, spec, grade=None):
        """ジェムと等級を差し替える。等級は `"clock_gazer:kiwami"` でも第2引数でもよい。"""
        if spec is None:
            return replace(self, gem=None, gem_grade=GEM_NORMAL)
        resolved, resolved_grade = resolve_gem(spec, grade)
        return replace(self, gem=resolved, gem_grade=resolved_grade)


def make_equipment(slot, level, sub_stats=(), rare_stat=None, gem=None, kind=KYOKU,
                   gem_grade=None, series=None, completeness=None, quality=None, mods=()):
    """文字列でも enum/インスタンスでも受け取る `Equipment` のファクトリ。

    `completeness` を省略すると、金なら100・紫なら80（紫の上限）。

        make_equipment("head", 260, ("crit", "luck", "fast"), rare_stat="chant_speed_up")
        make_equipment("head", 260, ("crit", "luck", "fast"), gem="clock_gazer:kiwami")
        make_equipment("bracelet_left", 260, ("crit",), kind="kyomou", series="genmu")
        make_equipment("weapon", 270, kind="raid", rare_stat="raid_crit_damage_up")
        make_equipment("arms", 320, ("crit", "luck", "fast"), completeness=61, quality="purple")
        make_equipment("weapon", 380, kind="eien",
                       mods=("mod_crit", "mod_fast", "raid_crit_damage_up", "mod_crimson_ignition_amp"))

    `mods`（蒼海・暁光の武器改造）は4つに満たなければ後ろを None（空き）で埋める。
    """
    quality = quality or GOLD
    if completeness is None:
        completeness = tables.PURPLE_MAX_COMPLETENESS if quality == PURPLE else tables.MAX_COMPLETENESS
    resolved_gem, resolved_grade = (
        (None, GEM_NORMAL) if gem is None else resolve_gem(gem, gem_grade)
    )
    return Equipment(
        slot=EquipmentSlot.coerce(slot),
        level=level,
        kind=resolve_kind(kind),
        sub_stats=_coerce_sub_stats(sub_stats),
        rare_stat=None if rare_stat is None else resolve_rare_stat(rare_stat),
        gem=resolved_gem,
        gem_grade=resolved_grade,
        series=None if series is None else resolve_series(series),
        completeness=int(completeness),
        quality=quality,
        mods=_coerce_mods(mods),
    )


def _coerce_mods(specs):
    specs = tuple(specs or ())
    if not specs or all(s is None for s in specs):
        return ()
    if len(specs) > tables.WEAPON_MOD_SLOTS:
        raise ValueError(f"武器改造の効果は {tables.WEAPON_MOD_SLOTS} つまで (given {len(specs)})")
    specs = specs + (None,) * (tables.WEAPON_MOD_SLOTS - len(specs))
    return tuple(None if s is None else resolve_rare_stat(s) for s in specs)


def _coerce_sub_stats(sub_stats):
    return tuple(None if s is None else SubStat.coerce(s) for s in sub_stats)


def _add(target, field, value):
    if value:
        target[field] = target.get(field, 0) + value
