from collections import defaultdict

from game_data.factors.factor_build import FactorBuild
from game_data.factor_patterns.factor_pattern import FactorPattern
from game_data.lookup import available_names, resolve
from game_data.imagines.registry import split_refine
from game_data.ability_patterns.ability_node import FIRST_HALF, SECOND_HALF
from game_data.ability_patterns.ability_pattern import AbilityPattern
from game_data.jobs.job import Job
from game_data.jobs.equipped_skill_slot import EquippedSkillSlot
from game_data.character import Character
from game_data.character_stat import CharacterStat
from game_data.allies import make_ally
from game_data.consumables import CATEGORY_DISPLAY_NAMES, CONSUMABLE_REGISTRY
from game_data.equipment.equipment import Equipment, make_equipment
from game_data.equipment.equipment_set import EquipmentSet
from game_data.imprints.imprint import ATTRIBUTE, CLASS, parse_imprint
from game_data.modules.module import Module, ModuleLinkBonus
from game_data.skills.skill_grades import GradedSkill, check_rank


class CharacterBuilder:
    """キャラクターを構築するためのビルダー。Characterクラスのインスタンスを作るために使う"""

    def __init__(self, job: Job, pattern: FactorPattern, ability_pattern: AbilityPattern,):
        self.job = job

        self._stat = CharacterStat()
        self._stat_conversion = job.season.stat_conversion

        self._skill_slots: list[EquippedSkillSlot] = []
        # スキルのランク・レベル（名前 → (ランク, レベル)。装備とは別に持つ。`skills/skill_grades.py`）
        self._skill_ranks = {}
        self._module_slots = []

        self._factor_pattern  = pattern
        self._factor_capacities = defaultdict(int)
        self._factor_modifiers = []
        self._factors = []
        self._oath_level = None
        self._removed_nodes = ()
        self._factor_build_applied = False

        self._ability_pattern = ability_pattern
        self._selected_ability_nodes: set[str] = set()
        self._abilities = []
        self._modules = []
        self._module_link_total = None

        self._equipment = EquipmentSet()
        # 精錬（部位ごとのレベル。装備とは別に持つ。`equipment/refinement.py`）
        self._refinement = {}

        self._consumables = []
        self._allies = []
        self._imprints = []
        self._extra_imprint_circuits = 0

        for slot in job.skill_slots:
            equipped = EquippedSkillSlot(definition=slot)
            if slot.auto_equip:
                for skill_cls in slot.candidates:
                    equipped.add(skill_cls())
            self._skill_slots.append(equipped)

    def stat(self, stat):
        self._stat = stat
        return self

    def skill(self, spec, refine=None, **kwargs):
        """スキルを装備する。名前（str）・クラス・インスタンスのいずれでも指定できる。

        イマジンは凸（0〜5。省略すると5凸）を `refine` か `"muku_boss:3"` の形で渡せる。
        ランクを持つスキルなら同じ書き方でランク（`skill_rank` のランクだけの書き方）。
        `kwargs` はインスタンス化するときにそのまま渡る（嵐のキングゴブリンの `plains`）。
        """
        spec, spec_refine = split_refine(spec)
        if spec_refine is not None:
            if refine is not None and refine != spec_refine:
                raise ValueError(f"凸の指定が2つある: {spec_refine} と {refine}")
            refine = spec_refine
        args = () if refine is None else (refine,)
        skill = resolve(spec, self.job.available_skills, "skill", *args, **kwargs)

        for slot in self._skill_slots:
            # 凸違いのイマジンは候補のクラスのサブクラス（Imagine.at）なので isinstance で見る
            if any(isinstance(skill, candidate) for candidate in slot.definition.candidates):
                slot.add(skill)
                return self

        raise ValueError(
            f"{skill.name} cannot be equipped by {self.job.name}. "
            f"available: {available_names(self.job.available_skills)}"
        )


    def skill_rank(self, name, grade=None, level=None):
        """スキルのランク（G0〜G6）・レベル（Lv1〜30）を決める。省略した方は変えない（既定は G6・Lv30）。

            builder.skill_rank("burning_rush", 4, 25)

        キャラクターが持つ性質なので、装備していないスキルに書いてもよい（装備したときに効く）。
        """
        cls = next((c for c in self.job.available_skills if c.name == name and issubclass(c, GradedSkill)), None)
        if cls is None:
            raise ValueError(f"{name}: ランク・レベルを持つスキルではない（{self.job.name}）")
        old = self._skill_ranks.get(name, (None, None))
        self._skill_ranks[name] = (old[0] if grade is None else grade, old[1] if level is None else level)
        check_rank(name, *(d if v is None else v for v, d in zip(
            self._skill_ranks[name], (cls.DEFAULT_GRADE, cls.DEFAULT_LEVEL))))
        return self

    def ability(self, *node_ids: str):
        """アビリティノードを選択する（複数まとめて渡せる。渡した順に検証される）。"""
        for node_id in node_ids:
            self._select_ability_node(node_id)
        return self

    def _select_ability_node(self, node_id: str):
        pattern = self._ability_pattern

        node = pattern.find_node(node_id)
        if node is None:
            raise ValueError(
                f"Unknown ability node: {node_id}"
            )

        if node.id in self._selected_ability_nodes:
            raise ValueError(
                f"{node.display_name} ({node.id}) is already selected."
            )

        # 合流ノードは複数の親を持つ。どれか1つでも選択済みなら解禁される。
        parents = pattern.find_parents(node.id)
        if parents and not any(
            parent.id in self._selected_ability_nodes for parent in parents
        ):
            names = " / ".join(f"{p.display_name} ({p.id})" for p in parents)
            raise ValueError(
                f"{node.display_name} ({node.id}) requires one of: {names}."
            )

        if pattern.point_limit is not None:
            self._check_ability_points(node)

        self._selected_ability_nodes.add(node.id)
        self._abilities.append(node.ability)

    def _check_ability_points(self, node):
        """1ノード1ポイント。上限と、後半の解放条件（前半で使った点数）を見る。"""
        pattern = self._ability_pattern

        if node.section == SECOND_HALF:
            first_half = pattern.fixed_first_half_points + sum(
                1 for selected in self._selected_ability_nodes
                if pattern.find_node(selected).section == FIRST_HALF
            )
            if first_half < pattern.second_half_unlock_points:
                raise ValueError(
                    f"{node.display_name} ({node.id}) is in the second half, which "
                    f"unlocks at {pattern.second_half_unlock_points} points spent in "
                    f"the first half ({first_half} spent)."
                )

        spent = pattern.fixed_first_half_points + len(self._selected_ability_nodes)
        if spent + 1 > pattern.point_limit:
            raise ValueError(
                f"{node.display_name} ({node.id}) exceeds the ability point limit "
                f"({pattern.point_limit}; {spent} already spent)."
            )

    @property
    def ability_points_spent(self) -> int:
        """使用済みのアビリティポイント（木の外の必須アビリティ分を含む）。"""
        return (
            self._ability_pattern.fixed_first_half_points
            + len(self._selected_ability_nodes)
        )

    def module(self, spec, link_level=None):
        """モジュール（パワーコア）を装備する。

        `link_level` はそのコアの**合計リンクレベル**で、1/4/8/12/16/20 が
        効果 Lv1~6 の閾値（`game_data/modules/module.py`）::

            builder.module("crit_focus", 20)   # 集中・会心 Lv6

        名前（str）・クラス・インスタンスのいずれでも指定できる。インスタンスを
        渡すときだけ `link_level` を省略できる（そのインスタンスが持つ値を使う）。
        """
        if link_level is None:
            if not isinstance(spec, Module):
                raise ValueError(
                    f"module({spec!r}) にはリンクレベルが必要"
                    f"（例: .module({spec!r}, 20)）"
                )
            module = spec
        else:
            module = resolve(
                spec, self.job.available_modules, "module", link_level
            )

        if type(module) not in self.job.available_modules:
            raise ValueError(
                f"{module.name} cannot be used by {self.job.name}. "
                f"available: {available_names(self.job.available_modules)}"
            )

        self._modules.append(module)
        return self

    def module_link_total(self, total):
        """リンク効果の数（既定は装備したリンクレベルの合計）を直接決める。

        効果ごとの価値をリンク効果と切り分けて測るための入口
        （`optimizer/module_values.py`）。ゲームの装備では使わない。
        """
        if total < 0:
            raise ValueError(f"リンク効果の数が負: {total}")
        self._module_link_total = total
        return self

    def equip(self, equipment, *args, **kwargs):
        """装備を1点着ける。

        `Equipment` インスタンスを渡すほか、`make_equipment` と同じ引数を
        そのまま並べても良い::

            builder.equip("head", 80, ("crit", "luck"), rare_stat="attack_speed_up")
        """
        if not isinstance(equipment, Equipment):
            equipment = make_equipment(equipment, *args, **kwargs)

        # 出現しないステータスやレアステータスの種類はメインステータス依存で、
        # レイド武器のレアステータスの候補は型（job.id）依存なので、
        # ジョブを知っているここで検証する。
        equipment.validate(self.job.main_stat, self.job.id)
        self._check_gem_season(equipment)

        if self._equipment.piece(equipment.slot) is not None:
            raise ValueError(
                f"{equipment.slot.display_name} には既に装備がある"
            )

        self._equipment = self._equipment.with_piece(equipment)
        return self

    def equipment(self, equipment_set):
        """装備一式をまとめて差し替える（最適化から組み替えるときの入口）。"""
        equipment_set.validate(self.job.main_stat, self.job.id)
        for piece in equipment_set.pieces:
            self._check_gem_season(piece)
        self._equipment = equipment_set
        return self

    def refinement(self, slot, level):
        """部位の精錬レベル（0〜30）を決める。部位のレベルなので、装備を替えても残る（`equipment/refinement.py`）。

            builder.refinement("weapon", 30).refinement("head", 25)
        """
        from game_data.equipment.equipment_slot import EquipmentSlot
        from game_data.equipment.refinement import check_level
        slot = EquipmentSlot.coerce(slot)
        level = check_level(slot, level)
        if level:
            self._refinement[slot] = level
        else:
            self._refinement.pop(slot, None)
        return self

    def _check_gem_season(self, equipment):
        """先のシーズンのジェム（S3 のジョブに S4 の刻印）は着けられない。過去のシーズンのジェムは着けられる。"""
        gem = equipment.gem
        if gem is not None and not gem.usable_in(self.job.season.id):
            raise ValueError(
                f"{equipment.slot.display_name}: ジェム {gem.name}（{gem.season}）は "
                f"{self.job.season.id} のジョブには着けられない"
            )

    def consumable(self, spec):
        """料理か薬を使う（名前・クラス・インスタンス）。料理・薬はそれぞれ1つまで。"""
        item = resolve(spec, CONSUMABLE_REGISTRY, "consumable")
        if not item.usable_in(self.job.season.id):
            raise ValueError(
                f"{CATEGORY_DISPLAY_NAMES[item.category]} {item.display_name}（{item.season}）は "
                f"{self.job.season.id} のジョブには使えない"
            )
        if any(c.category == item.category for c in self._consumables):
            raise ValueError(
                f"{CATEGORY_DISPLAY_NAMES[item.category]}は1つしか使えない"
                f"（{item.display_name} を足そうとした）"
            )
        self._consumables.append(item)
        return self

    def ally(self, spec):
        """味方から受けるバフを載せる（`game_data/allies.py`。`"名前"` / `"名前:引数=値"`・
        クラス・インスタンス）。同じ味方のバフは1つまで（同じ効果を2人から受けても重ならないものとする）。"""
        item = make_ally(spec)
        if any(a.name == item.name for a in self._allies):
            raise ValueError(f"味方のバフ {item.name} は既に載っている")
        self._allies.append(item)
        return self

    def imprint(self, spec, value=None):
        """映痕を着ける（S4。`"atk_up:0.03"` / `imprint("atk_up", 0.03)`）。

        回路の数は装備している幻影因子で決まるので、確かめるのは `build()`（因子より先に書いてよい）。
        """
        self._imprints.append(parse_imprint(spec, value))
        return self

    def extra_imprint_circuits(self, amount):
        """「ステータス/クラスタイプ」の回路を直接足す。映痕を1つ足したときの価値を測るための入口
        （`optimizer/imprint_values.py`）。ゲームの装備では使わない。"""
        if amount < 0:
            raise ValueError(f"足す回路の数が負: {amount}")
        self._extra_imprint_circuits = amount
        return self

    def _checked_imprints(self):
        """映痕が回路に収まるか確かめ、同じ「進化ステータス±」の2つめ以降を無効にした並びを返す。"""
        if not self._imprints:
            return ()
        attribute_only = class_only = 0
        either = self._extra_imprint_circuits
        for factor in self._factors:
            a, c, e = getattr(factor, "CIRCUITS", (0, 0, 0))
            attribute_only += a
            class_only += c
            either += e
        attributes = sum(1 for i in self._imprints if i.effect.category == ATTRIBUTE)
        classes = sum(1 for i in self._imprints if i.effect.category == CLASS)
        if (attributes > attribute_only + either or classes > class_only + either
                or attributes + classes > attribute_only + class_only + either):
            raise ValueError(
                f"映痕が因子の回路に収まらない: ステータスタイプ{attributes}・クラスタイプ{classes}"
                f"（回路は ステータスタイプのみ{attribute_only}・クラスタイプのみ{class_only}・ステータス/クラスタイプ{either}）"
            )
        # build() を2回呼んでも同じ結果になるよう、着けたものは書き換えずに写す
        imprints = [parse_imprint((imprint.effect.name, imprint.value)) for imprint in self._imprints]
        # 進化ステータス±は、同じ効果のうち値の一番大きい1つだけが有効
        best = {}
        for imprint in imprints:
            if imprint.effect.kind != "conversion":
                continue
            other = best.get(imprint.effect.name)
            if other is None or imprint.value > other.value:
                best[imprint.effect.name] = imprint
        for imprint in imprints:
            imprint.inactive = imprint.effect.kind == "conversion" and best[imprint.effect.name] is not imprint
        return tuple(imprints)

    def build(self):
        skills = []
        for slot in self._skill_slots:
            skills.extend(
                type(skill).at_rank(*self._skill_ranks[skill.name])() if skill.name in self._skill_ranks else skill
                for skill in slot.items
            )

        # 装備由来のステータスをここで畳み込む。渡された CharacterStat は書き換えず、
        # 新しいインスタンスが返る（BASE_STAT のような共有インスタンスを壊さない）。
        stat = self._equipment.apply_to(self._stat, self.job)
        if self._refinement:
            from dataclasses import replace
            from game_data.equipment.refinement import refinement_contributions
            stat = replace(stat, **{
                field: getattr(stat, field) + value
                for field, value in refinement_contributions(
                    {slot: level for slot, level in self._refinement.items() if self._equipment.piece(slot) is not None},
                    self.job,
                ).items()
            })
        from game_data.equipment.refinement import with_attack_floor
        stat = with_attack_floor(stat)
        if self._oath_level is not None:
            from dataclasses import replace
            from game_data.factor_patterns.oath import oath_level_stats
            endurance, season_strength = oath_level_stats(self._oath_level)
            stat = replace(
                stat, endurance=stat.endurance + endurance,
                season_strength=stat.season_strength + season_strength,
            )

        # リンク効果（装備したリンクレベルの合計 × 筋力/知力/敏捷/耐久力 +2）は
        # コア個別の効果とは別枠なので、合計を数えて Modifier を1つ足す。
        # self._modules は書き換えない（build() を2回呼んでも二重に付かないため）。
        modules = list(self._modules)
        total_link_level = sum(m.link_level for m in self._modules)
        if self._module_link_total is not None:
            total_link_level = self._module_link_total
        if total_link_level:
            modules.append(ModuleLinkBonus(total_link_level))

        return Character(
            job=self.job,
            stat=stat,
            equipment=self._equipment,
            # セット効果は攻撃のたびに数え直さず、ここで1度だけ確定させる
            equipment_modifiers=self._equipment.set_modifiers(self.job.id),
            stat_conversion=self._stat_conversion,
            skills=skills,
            abilities=self._abilities,
            modules=modules,
            factor_capacities=dict(self._factor_capacities),
            factors=tuple(self._factors),
            factor_modifiers=tuple(self._factor_modifiers),
            imprints=self._checked_imprints(),
            consumables=tuple(self._consumables),
            allies=tuple(self._allies),
        )


    def _apply_node(self, node):
        self._factor_modifiers.extend(
            node.modifiers
        )

        for capacity in node.capacities:
            self._factor_capacities[
                capacity.factor_type
            ] += capacity.amount


    def oath_level(self, level):
        """心相晶のレベル（S4 の祈願心相晶。1〜100）。

        耐久力と祈り強度を足し、レベルで解放されていない段を効かなくする（`factor_patterns/oath.py`）。
        段の解放を見るので `apply_factor_build` より前に呼ぶこと。呼ばなければすべて解放・加算なし。
        """
        from game_data.factor_patterns.oath import check_oath_level

        if not self.job.season.uses_season_strength:
            raise ValueError("心相晶のレベルは S4（祈願心相晶）のジョブでだけ指定できます")
        if self._factor_build_applied:
            raise ValueError("oath_level は apply_factor_build より前に呼んでください")
        self._oath_level = None if level is None else check_oath_level(level)
        return self


    def remove_factor_nodes(self, *keys):
        """心相儀の固定のノードを外す（祈願心相晶の固有効果 "core"・精錬 "refinement"。`FactorNode.removable`）。

        精錬は親ノードなので、外すとそれより後の段にも進めない（`FactorPattern.reach_level`）。
        段の解放を見るので `apply_factor_build` より前に呼ぶこと。呼ばなければ従来どおり。
        """
        if self._factor_build_applied:
            raise ValueError("remove_factor_nodes は apply_factor_build より前に呼んでください")
        self._removed_nodes = self._factor_pattern.check_removed(tuple(self._removed_nodes) + tuple(keys))
        return self


    def apply_factor_build(self, build: FactorBuild):

        if build.pattern != self._factor_pattern:
            raise ValueError(
                "FactorPattern does not match."
            )

        # 選んだ分岐の選択肢 → 固定のノードの順（Modifier の呼ばれる順を変えないため）。
        # 選択の数・解放の確認も active_nodes が行う
        for node in self._factor_pattern.active_nodes(build.selections, self._oath_level, self._removed_nodes):
            self._apply_node(node)
        self._factor_build_applied = True

        return self


    def factor_capacity(self, factor_type, amount):
        """因子の枠を直接足す（**出どころが分かっていない枠のための逃げ道**）。

        通常、枠は因子ツリーのノードが `FactorCapacity` で与えるので
        `apply_factor_build` が数える。恒常性（`FactorType.STASIS`）だけは、ゲーム内で
        何が枠を与えているのかまだ分かっていないため、実物のビルドを写したシナリオが
        ここで直接足している。出どころが分かったらノード側へ移し、この呼び出しは消す。
        """
        self._factor_capacities[factor_type] += amount
        return self


    def equip_factor(self, spec):
        """因子を装備する。名前（str）・クラス・インスタンスのいずれでも指定できる。"""
        factor = resolve(spec, self.job.season.factors, "factor")

        current = sum(
            1
            for equipped in self._factors
            if equipped.factor_type == factor.factor_type
        )

        limit = self._factor_capacities[
            factor.factor_type
        ]

        if current >= limit:
            raise ValueError(
                f"No {factor.factor_type} capacity."
            )

        self._factors.append(
            factor
        )

        return self


    # def _apply_node(self, node):

    #     self._factor_modifiers.extend(
    #         node.modifiers
    #     )

    #     for capacity in node.capacities:

    #         self._factor_capacities[
    #             capacity.factor_type
    #         ] += capacity.amount


    # def select_node(self, node):
    #     self._apply_node(node)


    # def equip_factor(self, factor):

    #     current = sum(
    #         1
    #         for f in self._factors
    #         if f.factor_type == factor.factor_type
    #     )

    #     limit = self._factor_capacities[
    #         factor.factor_type
    #     ]

    #     if current >= limit:
    #         raise ValueError(
    #             "No capacity."
    #         )

    #     self._factors.append(
    #         factor
    #     )

    #     return self
    

    # def equip_factor(self, slot_id, factor):

    #     slot = self.get_factor_slot(slot_id)

    #     slot.add(factor)

    #     return self


    # def select_factor_option(self, slot_id, option):
    #     """ノードを選択"""
    #     slot = self.get_factor_slot(slot_id)

    #     slot.select_option(option)

    #     return self


    # def select(self, effect):

    #     if (
    #         effect
    #         not in
    #         self.definition.pattern.selectable_effects
    #     ):
    #         raise ValueError()

    #     if len(self.selected_effects) >= \
    #     self.definition.pattern.selectable_count:
    #         raise ValueError()

    #     self.selected_effects.append(effect)