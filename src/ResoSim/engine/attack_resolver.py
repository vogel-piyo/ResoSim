from model.damage_context import DamageContext
from engine.modifier_sources import gather_hook_modifiers, gather_modifiers
from model.plain_sum import plain_sum


class AttackResolver:

    def __init__(self, stat_calculator, damage_calculator, debug_log=None):
        self.stat_calculator = stat_calculator
        self.damage_calculator = damage_calculator
        self.debug_log = debug_log

    def resolve(self, simulator, skill, attack):
        context = DamageContext(
            battle_state=simulator.state,
            character=simulator.character,
            skill=skill,
            attack=attack,
        )

        # ステータス計算
        self.stat_calculator.build(context)

        # ダメージ計算
        combat = self.damage_calculator.calculate(context)

        # 複数体（または撃破のある対象）: 当たった敵へ割り振り、combat.damage は全員ぶんの合計にする
        # （記録・炎舞ゲージへの変換・追加発動はこの合計を見る）。1体の対象・対象なしは従来と同じ値のまま。
        target = simulator.state.target
        damages = None
        indices = None
        if target is not None:
            if target.multi:
                self._distribute(context, combat)
                damages = combat.target_damages
                indices = combat.target_indices
            else:
                damages = [combat.damage]

        if self.debug_log is not None:
            self.debug_log.log_attack(context, combat)

        # 結果を反映
        simulator.result.record(combat)
        if context.battle_state.first_hit_time is None:
            context.battle_state.first_hit_time = combat.time

        # 対象のHPを減らす。次の攻撃のステータス計算（「対象の失ったHPに応じて」など）が
        # 減った後のHPを見るように、on_hit より前・この攻撃の解決の直後に行う。
        kills = 0
        if target is not None:
            if target.multi:
                kills = target.hit(damages, indices)
            else:
                target.take(combat.damage)

        # 発動効果など、ダメージ発生に反応するModifierを呼ぶ
        for modifier in gather_hook_modifiers(
            context.character, context.skill, context.battle_state, "on_hit",
        ):
            modifier.on_hit(context, combat, simulator)

        # 撃破に反応するModifier（霊火刈奪など）。撃破した体数ぶん呼ぶ
        for _ in range(kills):
            for modifier in gather_modifiers(context.character, context.skill, context.battle_state):
                modifier.on_kill(context, simulator)

        return combat

    @classmethod
    def _distribute(cls, context, combat):
        """1体ぶんのダメージ `combat.damage` を、当たる敵へ割り振って全員ぶんの合計に直す（`target.multi` のときだけ呼ぶ）。

        スキルの届く範囲の敵に当たり、ダメージは単体/範囲のタグで割り振られる（`TargetState.spread`）。
        実ダメージが決まっている追加発動（flat_damage）はすでに合計から作られているので、主対象だけに当てる
        （`target_tag == "full"` のものだけは全員に同じ値で当てる）。戦闘の状態は書き換えない——
        影の評価（`optimizer/stat_weights.py`）も同じ割り振りをここで行う。
        """
        target = context.battle_state.target
        season = getattr(context.character.job, "season", None)
        tag = (season.target_tag(context.skill) if season is not None
               else getattr(context.skill, "target_tag", "single"))
        if getattr(context.skill, "flat_damage", None) is None or tag == "full":
            # 幸運の一撃は減衰せず、当たった敵のすべてに同じ値で入る（5体のかかしの実測。敵ごとに抽選されているが、
            # 会心と同じく平均は変わらないので1つの抽選を全員に使う）
            luck = combat.luck_damage
            damages = target.spread(combat.damage - luck, context.skill, context.attack, tag)
            if luck:
                damages = [damage + luck for damage in damages]
            indices = target.struck_indices(context.skill, context.attack)[:len(damages)]
            lucks = [luck] * len(damages)
            cls._adjust_targets(context, damages, indices, lucks)
            combat.damage = plain_sum(damages)
            combat.luck_total = plain_sum(lucks)
        else:
            damages = [combat.damage]
            indices = target.alive_indices()[:1]
        combat.target_damages = damages
        combat.target_indices = indices

    @staticmethod
    def _adjust_targets(context, damages, indices, lucks):
        """敵ごとに違う汎用ダメージ（敵に付くデバフ。`adjust_target_bonuses`）の分だけ、敵ごとのダメージ（と、
        そのうちの幸運の一撃の部分 `lucks`）を直す。

        ステータスには主対象の分だけが入っているので、各効果が主対象との差を `bonuses` に足し、
        汎用の区分（1＋汎用＋スキルダメージ）の中でまとめて1回掛ける。実ダメージが決まっている追加発動には掛けない。"""
        stat = context.final_stat
        region = 1 + stat.dmg_bonus + stat.skill_dmg_bonus
        if not indices or region <= 0 or getattr(context.skill, "flat_damage", None) is not None:
            return
        bonuses = [0.0] * len(indices)
        for modifier in gather_modifiers(context.character, context.skill, context.battle_state):
            hook = getattr(modifier, "adjust_target_bonuses", None)
            if hook is not None:
                hook(context, bonuses, indices)
        for position, bonus in enumerate(bonuses):
            if bonus != 0:
                damages[position] *= (region + bonus) / region
                lucks[position] *= (region + bonus) / region
