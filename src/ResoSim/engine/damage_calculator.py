import random

from engine.events.event import AttackResult
from model.plain_sum import plain_sum


class DamageCalculator:
    DEFENSE_PHYSICAL = 2786
    DEFENSE_MAGIC = 565

    def __init__(self, rng=None, expected=False, stat_calculator=None, streams=None):
        """rng を渡すとその乱数源を使う（省略時は random モジュール）。

        streams（`RandomStreams`）を渡すと、会心/幸運の判定を**スキルごとの流れ**から引く
        （`crit/<スキル名>`・`luck/<スキル名>`）。「そのスキルの n 回目の判定」に、ほかのスキルの
        ヒット数に依らず同じ乱数が当たるので、seed を揃えたビルドどうしの比較がよく揃う。

        expected=True にすると、ダメージの値だけを expected_damage（会心×幸運の4通りを
        確率で重み付けした期待値）に差し替える。会心/幸運の判定自体は従来通り rng で行い、
        AttackResult にそのまま載せる —— result.critical に反応する Modifier
        （PhantomCritAccelerator など）を黙って無効化しないため。
        """
        self.rng = rng if rng is not None else random
        self.streams = streams
        self.expected = expected
        # 幸運の一撃のダメージはスキルに依存しないステータスで計算する
        # （StatCalculator.build_luck_stat）。None なら攻撃のステータスをそのまま使う
        # （単体テストなど、DamageCalculator だけを直接呼ぶ場合）。
        self.stat_calculator = stat_calculator
        # 直前に計算したダメージのうち、幸運の一撃の部分（`AttackResult.luck_damage`）
        self.luck_part = 0.0

    def calculate(self, context):
        """ダメージ=基礎×汎用×万能×属性×増強×会心×シーズンダメージ×シーズン強度×団結×最終

        団結（団結の力）は `FinalStat.damage_multiplier` に入る（`allies.UnityPower`）。シーズン強度（S4 の祈り強度）は
        対象が祈り強度を持つときだけ掛かる（`_season_strength_multiplier`）。S4 では祈願防御係数も掛かる
        （`_season_defense_multiplier`。シーズンが `season_defense` を持つときだけ）。
        増強は物理/魔法増強強度（薬）から `FinalStat.physical_amp`/`magic_amp` が作る。
        """
        # 実ダメージが決まっている追加発動（幻夢の断罪の追加発動＝元の半分）は、
        # 倍率の連鎖も会心/幸運の判定も通さずそのまま返す
        flat = getattr(context.skill, "flat_damage", None)
        if flat is not None:
            return AttackResult(
                time=context.battle_state.time,
                skill=context.skill,
                attack=context.attack,
                damage=flat,
                critical=False,
                lucky=False,
            )

        # シーズンダメージ =  減妄ダメージ
        stat = context.final_stat

        if self.streams is not None:
            name = context.skill.name
            crit_rng = self.streams.stream(f"crit/{name}")
            luck_rng = self.streams.stream(f"luck/{name}")
        else:
            crit_rng = luck_rng = self.rng
        skill = context.skill
        if skill.always_crit:
            is_critical = luck_critical = True
        elif not skill.can_crit:
            is_critical = luck_critical = False
        else:
            # 幸運の一撃の部分の会心は、ヒットと同じ乱数を「ヒットの会心率＋lucky_crit」と比べる
            # （FinalStat.lucky_crit。既定0ならヒットの会心と同じ）
            roll = crit_rng.random()
            is_critical = roll < stat.crit
            luck_critical = roll < stat.crit + stat.lucky_crit
        # 率が残っていても、止められていれば幸運の一撃は起きない
        is_lucky = not stat.lucky_disabled and luck_rng.random() < stat.luck

        if self.expected:
            damage = self.expected_damage(context)
        else:
            damage = self._calculate_damage(context, is_critical, is_lucky, luck_critical)

        return AttackResult(
            time=context.battle_state.time,
            skill=context.skill,
            attack=context.attack,
            damage=damage,
            critical=is_critical,
            lucky=is_lucky,
            luck_damage=self.luck_part,
        )


    def _calculate_damage(self, context, is_critical, is_lucky, luck_critical=None):
        """luck_critical は幸運の一撃の部分の会心（None ならヒットの会心と同じ）。"""
        self.luck_part = 0.0
        stat = context.final_stat
        job = context.character.job
        skill = context.skill
        element = skill.element or job.element

        ratio = context.attack.ratio
        if skill.scaling == "defense":
            # 自分の防御力に比例するダメージ（イマジン）。攻撃と同じく敵の防御力を受ける
            damage = stat.defense * self._defense_multiplier(stat, job, is_critical)
        elif skill.scaling == "hp":
            # 自分の最大HPに比例する「固定」ダメージ（イマジン「ドゴルマン」）。防御係数を通らない
            damage = stat.hp
        elif skill.scaling == "season_strength":
            return self._season_strength_damage(context, is_critical)
        else:
            base_atk, refinement = self._attack_and_refinement(stat, job)
            damage = (
                base_atk * self._defense_multiplier(stat, job, is_critical)
                + refinement
                + stat.atk_all_element
                + self._element_atk(stat, element)
            )
            ratio += stat.extra_atk_ratio
        damage = damage*ratio + context.attack.fixed

        # 通常ダメージ
        damage *= 1 + stat.dmg_bonus + stat.skill_dmg_bonus         # 汎用(対精鋭、アビリティ、イマジン、モジュール等)
        damage *= (
            1 + stat.all_element_bonus + self._element_bonus(stat, element)
            + stat.skill_element_bonus
        )     # 属性ボーナス（器用からの変換は StatCalculator が畳み込み済み）
        damage *= 1 + 0.35 * stat.versatility                       # 万能
        damage *= 1 + self._amp(stat, job)                          # 物理/魔法増強
        if is_critical:
            damage *= 1 + stat.dmg_crit

        damage *= 1 + stat.dmg_genmou                               # シーズンダメージ
        damage *= 1 + stat.final_dmg_bonus                          # 最終
        damage *= 1 + stat.equipment_final_dmg_bonus                # 最終（装備。別枠）
        damage *= stat.damage_multiplier                            # 他と足し合わない減衰
        damage *= self._season_strength_multiplier(stat, context)   # シーズン強度（祈り強度の差）
        damage *= self._season_defense_multiplier(stat, job, context)   # 祈願防御係数（S4）

        if is_lucky:
            luck_damage = self._luck_damage(
                context, is_critical if luck_critical is None else luck_critical)
            damage += luck_damage
            self.luck_part = luck_damage * context.skill.damage_weight

        # 確率で発動する追加攻撃を、期待値モードで確率の重み付き1回に潰すための係数
        # （通常は 1.0。game_data/procs.py の ProcOnHit 参照）。
        return damage * context.skill.damage_weight


    def expected_damage(self, context):
        # 乱数を振らず、補正後の会心率/幸運率で4通りを確率重み付けする。
        #
        # 会心率/幸運率はバフで100%を超えうる（例: Ignition の crit +0.96）。乱数判定の
        # `rng.random() < 率` は率>1なら必ず成立＝実効確率1なので、こちらも [0,1] に
        # 丸めて意味を揃える。丸めないと (1 - 率) が負になり、期待値が壊れる。
        stat = context.final_stat
        skill = context.skill
        if skill.always_crit:
            crit = luck_crit = 1.0
        elif not skill.can_crit:
            crit = luck_crit = 0.0
        else:
            crit = min(max(stat.crit, 0.0), 1.0)
            # 幸運の一撃の部分の会心率（FinalStat.lucky_crit。乱択と同じく丸めてから）
            luck_crit = min(max(stat.crit + stat.lucky_crit, 0.0), 1.0)
        luck = 0.0 if stat.lucky_disabled else min(max(stat.luck, 0.0), 1.0)

        # 幸運の組は（ヒットの会心, 幸運の一撃の会心）の同時確率。乱択と同じく同じ乱数を2つの率と比べる形
        both = min(crit, luck_crit)
        patterns = [
            (False, False, None, (1 - crit) * (1 - luck)),
            (True, False, None, crit * (1 - luck)),
            (False, True, False, (1 - max(crit, luck_crit)) * luck),
            (True, True, True, both * luck),
            (True, True, False, (crit - both) * luck),
            (False, True, True, (luck_crit - both) * luck),
        ]

        # 確率0の組は計算しない（0を足しても合計は変わらない）。幸運の組は幸運ダメージ用に
        # ステータスを組み直す（build_luck_stat）ので、幸運率0の攻撃（発動効果・
        # lucky_disabled。炎舞のビルドでは攻撃の9割）で無駄が大きい
        damages, luck_parts = [], []
        for is_critical, is_lucky, luck_critical, probability in patterns:
            if probability:
                damages.append(self._calculate_damage(context, is_critical, is_lucky, luck_critical) * probability)
                luck_parts.append(self.luck_part * probability)
        self.luck_part = plain_sum(luck_parts)
        return plain_sum(damages)


    # シーズン強度の補正（スタレゾふぁん！「ダメージ計算式」 https://blueprotocol-fan.com/bpsr-damage-formula/ ）
    SEASON_STRENGTH_PER_EXCESS = 1 / 3000       # 上回った分1につき+0.0333…%（150で+5%）
    SEASON_STRENGTH_DEFICITS = ((75, 0.003), (150, 0.004))   # 不足分の上限 → 不足分1あたりの減り
    SEASON_STRENGTH_FLOOR = 0.1
    SEASON_STRENGTH_CAP = 1.2
    PAST_SEASON_BONUS = 1.0

    def _season_strength_multiplier(self, stat, context):
        """対象との祈り強度の差による倍率。対象が無いか、祈り強度を持たなければ 1。

        上回るときは 1 + 超過分÷3000（上限1.2）。不足するときは 不足1〜75 で 1 − 0.003×不足、76〜150 で
        1 − 0.004×不足、151以上で 0.1（下限0.1）。測定用のかかしには掛からない（台湾版で確認）ので、
        かかしの `Target` は祈り強度を持たせない。過去のシーズンの敵の+100%は掛け算とした（**仮**）。
        """
        target = getattr(context.battle_state, "target", None)
        if target is None:
            return 1.0
        definition = target.target
        multiplier = 1.0 + (self.PAST_SEASON_BONUS if definition.past_season else 0.0)
        if definition.season_strength is None:
            return multiplier
        difference = stat.season_strength - definition.season_strength
        if difference >= 0:
            factor = 1 + difference * self.SEASON_STRENGTH_PER_EXCESS
        else:
            deficit = -difference
            factor = self.SEASON_STRENGTH_FLOOR
            for limit, per in self.SEASON_STRENGTH_DEFICITS:
                if deficit <= limit:
                    factor = 1 - per * deficit
                    break
        return multiplier * min(self.SEASON_STRENGTH_CAP, max(self.SEASON_STRENGTH_FLOOR, factor))

    def _season_defense_multiplier(self, stat, job, context=None):
        """祈願防御係数（S4）= 1 − 祈願防御力 ÷ (祈願防御力 + 5000)、祈願防御力 = 2142 − 祈願防御無視。

        シーズンが祈願防御力を持たなければ（S3）1。祈り強度に比例する固定ダメージと幸運の一撃には掛けない（**仮**）。
        対象が祈願防御力を持たなければ（測定用のかかし。`Target.season_defense`）1。対象が無ければ掛ける。
        """
        season = getattr(job, "season", None)
        if season is None or season.season_defense is None:
            return 1.0
        target = getattr(getattr(context, "battle_state", None), "target", None)
        if target is not None and not target.target.season_defense:
            return 1.0
        defense = max(0.0, season.season_defense - stat.season_defense_ignore)
        return 1 - defense / (defense + season.season_defense_denominator)

    def _season_strength_damage(self, context, is_critical):
        """祈り強度に比例する固定ダメージ（S4 の心相儀「幻滅の崩界」「戦意激動」）。

        基礎＝祈り強度×倍率＋固定値。ダメージアップ・属性ボーナス・万能・増強・シーズンダメージ・
        敵の防御を受けない。会心（`can_crit` なら）・最終ダメージ・`damage_multiplier`・
        祈り強度の差による倍率は受ける（どれを受けるかは**仮**）。幸運の一撃は足さない。
        """
        stat = context.final_stat
        damage = stat.season_strength * context.attack.ratio + context.attack.fixed
        if is_critical:
            damage *= 1 + stat.dmg_crit
        damage *= 1 + stat.final_dmg_bonus
        damage *= stat.damage_multiplier
        damage *= self._season_strength_multiplier(stat, context)
        return damage * context.skill.damage_weight

    def _attack_and_refinement(self, stat, job):
        if job.damage_type == "physical":
            return stat.atk, stat.atk_refinement
        return stat.atk_magic, stat.matk_refinement

    def _element_atk(self, stat, element):
        """その属性の属性攻撃力（火/氷以外の属性には属性攻撃力が無い）。"""
        if element == "fire":
            return stat.atk_fire_element
        if element == "ice":
            return stat.atk_ice_element
        return 0.0

    def _amp(self, stat, job):
        return stat.physical_amp if job.damage_type == "physical" else stat.magic_amp

    def _element_bonus(self, stat, element):
        """その属性の属性ボーナス（FinalStat.<属性>_element_bonus。無い属性は0）。"""
        return getattr(stat, f"{element}_element_bonus", 0.0)

    def _defense_multiplier(self, stat, job, is_critical):
        """防御係数 = 1 － 敵の防御力 ÷ (敵の防御力 + 6500)

        敵の防御力 = (基礎防御力 － 防御力ダウン) × (1 － 防御力無視%)

        基礎防御力は物理ダメージと魔法ダメージで異なり、シーズンが持つ（`Season.defense_*`。
        S3 は物理2786・魔法565。シーズンを持たないジョブはクラス定数）。
        defense_ignore_crit は**会心の一撃のときだけ**無視率に加算される分で、
        アビリティ「炎舞破甲」（会心ダメージを与えると物理防御力を22%無視）が積む。
        """
        season = getattr(job, "season", None)
        if season is None:
            base_defense = self.DEFENSE_PHYSICAL if job.damage_type == "physical" else self.DEFENSE_MAGIC
        else:
            base_defense = season.defense_physical if job.damage_type == "physical" else season.defense_magic

        ignore = stat.defense_ignore
        if is_critical:
            ignore += stat.defense_ignore_crit
        # 会心率と同じく、積み上げで1を超えうるので丸めてから使う
        # （丸めないと防御力が負になり、防御係数が1を超えてしまう）。
        ignore = min(max(ignore, 0.0), 1.0)

        defense = max(0.0, base_defense - stat.defense_down) * (1 - ignore)
        return 1 - defense / (defense + 6500)


    def _luck_stat(self, context):
        if self.stat_calculator is None:
            return context.final_stat
        # 期待値モードでは1ヒットで会心あり/なしの2回呼ばれるので、同じ攻撃では1回だけ組む
        cached = getattr(context, "_luck_stat", None)
        if cached is None:
            cached = self.stat_calculator.build_luck_stat(context)
            context._luck_stat = cached
        return cached

    @staticmethod
    def _skill_dmg_luck(context):
        """そのスキルの幸運の一撃だけに乗る倍率（`FinalStat.skill_dmg_luck`。攻撃のステータスから読む）。"""
        final = context.final_stat
        return 0.0 if final is None else final.skill_dmg_luck

    def _luck_damage(self, context, is_crit):
        stat = self._luck_stat(context)
        job = context.character.job
        base_atk, refinement = self._attack_and_refinement(stat, job)

        damage = (
            base_atk
            + refinement
            + stat.atk_all_element
            + self._element_atk(stat, job.element)
        ) * (stat.dmg_luck + self._skill_dmg_luck(context))

        damage *= 1 + stat.luck + stat.dmg_bonus + stat.lucky_dmg_bonus    # 汎用
        damage *= 1 + 0.35 * stat.versatility                    # 万能
        # 属性（skill_element_bonus は幸運時はスキルボーナスを無視する仕様なので入れない）
        damage *= 1 + stat.all_element_bonus + self._element_bonus(stat, job.element)
        # 増強（仮）。幸運の一撃に掛かるかは未確認だが、式の他の区分と同じく掛けておく
        # （武器改造に「幸運の一撃の物理増強」があるので、掛かるのは確からしい）。lucky_amp は幸運の一撃だけの分
        damage *= 1 + self._amp(stat, job) + stat.lucky_amp

        if is_crit:
            damage *= 1 + stat.dmg_crit
        damage *= 1 + stat.dmg_genmou
        damage *= 1 + stat.final_dmg_bonus
        damage *= 1 + stat.equipment_final_dmg_bonus
        damage *= stat.damage_multiplier

        return damage