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

        # 複数体（または撃破のある対象）: スキルの届く範囲の敵に当たり、ダメージは単体/範囲の
        # タグで割り振られる（TargetState.spread）。combat.damage は全員ぶんの合計にする
        # （記録・炎舞ゲージへの変換・追加発動はこの合計を見る）。実ダメージが決まっている
        # 追加発動（flat_damage）はすでに合計から作られているので、主対象だけに当てる
        # （`target_tag == "full"` のものだけは全員に同じ値で当てる）。
        # 1体の対象・対象なしは従来と同じ値のまま。
        target = simulator.state.target
        damages = None
        indices = None
        if target is not None:
            if target.multi:
                season = getattr(context.character.job, "season", None)
                tag = (season.target_tag(context.skill) if season is not None
                       else getattr(context.skill, "target_tag", "single"))
                if getattr(context.skill, "flat_damage", None) is None or tag == "full":
                    damages = target.spread(combat.damage, context.skill, context.attack, tag)
                    # 敵ごとに違う補正（敵に付くデバフ。`Modifier.adjust_target_damages`）
                    indices = target.struck_indices(context.skill, context.attack)[:len(damages)]
                    for modifier in gather_modifiers(context.character, context.skill, context.battle_state):
                        hook = getattr(modifier, "adjust_target_damages", None)
                        if hook is not None:
                            hook(context, damages, indices)
                    combat.damage = plain_sum(damages)
                else:
                    damages = [combat.damage]
                    indices = target.alive_indices()[:1]
                combat.target_damages = damages
                combat.target_indices = indices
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