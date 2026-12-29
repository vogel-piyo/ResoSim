import dataclasses
import math

from model.working_stat import WorkingStat
from model.final_stat import FinalStat
from engine.modifier_sources import _overrides, character_modifiers, gather_stat_modifiers


def _against_boss(battle_state):
    """対象がボスか（「対ボスダメージ」が乗るか）。対象のモデルが無ければ True。

    ゲームのステータス画面の値を求めるとき（`BattleState.status_screen`）は False（相手の種類で決まる効果を含めない）。
    """
    if battle_state is None:
        return True
    if getattr(battle_state, "status_screen", False):
        return False
    target = getattr(battle_state, "target", None)
    return target is None or target.target.boss


class StatCalculator:
    """ステータスを生成する。"""
    PRIMARY_STATS = (
        "crit_raw",
        "fast_raw",
        "luck_raw",
        "mastery_raw",
        "versatility_raw",
    )

    # HP の式の「加算値」のうち、全ジョブ共通の固定値。因子/装備による上乗せは
    # WorkingStat.hp_bonus に積まれる。
    # HP = (HP_BASE + hp_bonus + 耐久力 × Job.endurance_to_hp_rate) × (1 + hp_up)。
    HP_BASE = 4

    LUCK_TO_DMG_LUCK = 0.25

    def build(self, context):
        """ context.working_stat を生成"""
        self.build_working(context)
        self.build_final(context)
        return context.final_stat

    def build_working(self, context):
        # キャラクターの素のステータスと、戦闘中ずっと同じ値を足すだけの効果
        # （Modifier.constant_raw）はひな形に1度だけ足しておき、ここではそれを写す
        index = character_modifiers(context.character)
        template = index.working_template
        if template is None:
            template = index.working_template = self._working_template(context, index)
        stat = WorkingStat.__new__(WorkingStat)
        stat.__dict__.update(template.__dict__)

        context.working_stat = stat

        # 何もしない既定のフックは飛ばす（呼ぶ効果と順は gather_modifiers と同じ）
        for modifier in gather_stat_modifiers(
            context.character, context.skill, context.battle_state, "modify_raw", index,
        ):
            modifier.modify_raw(context)

        for active in context.battle_state.active_modifiers:
            modifier = active.modifier
            if _overrides(type(modifier), "modify_active_raw"):
                modifier.modify_active_raw(context)

    def _working_template(self, context, index):
        """素のステータスに constant_raw の効果を足した WorkingStat（キャラクターごとに1度）。"""
        s = context.character.stat

        stat = WorkingStat(
            atk_magic=s.atk_magic,
            atk_refinement=s.atk_refinement,
            atk_all_element=s.atk_all_element,
            atk_magic_up=s.atk_magic_up,

            atk=s.atk,
            atk_up=s.atk_up,
            matk_refinement=s.matk_refinement,
            atk_fire_element=s.atk_fire_element,
            atk_ice_element=s.atk_ice_element,

            crit_raw=s.crit_raw,
            fast_raw=s.fast_raw,
            luck_raw=s.luck_raw,
            mastery_raw=s.mastery_raw,
            versatility_raw=s.versatility_raw,

            dmg_crit=s.dmg_crit,
            dmg_luck=s.dmg_luck,

            intellect=s.intellect,
            strength=s.strength,
            agility=s.agility,
            strength_up=s.strength_up,
            agility_up=s.agility_up,
            intellect_up=s.intellect_up,

            all_element_strength=s.all_element_strength,
            all_element_bonus=s.all_element_bonus,
            fire_element_strength=s.fire_element_strength,
            ice_element_strength=s.ice_element_strength,
            fire_element_bonus=s.fire_element_bonus,
            ice_element_bonus=s.ice_element_bonus,

            dmg_bonus=s.dmg_bonus,
            boss_dmg_bonus=s.boss_dmg_bonus,
            skill_dmg_bonus=s.skill_dmg_bonus,
            skill_element_bonus=s.skill_element_bonus,

            # 装備のレアステータス（攻撃速度アップ等）由来の速度加算。
            # endurance_gear は HP に使わないのでここでは写さない。
            attack_speed_bonus=s.attack_speed_bonus,
            chant_speed_bonus=s.chant_speed_bonus,
            recast_speed_bonus=s.recast_speed_bonus,

            # HP の計算に使う耐久力と、加算値への上乗せ（装備のレアステータス由来）。
            # hp_up（乗算値）は因子/アビリティが modify_raw で積む。
            endurance=s.endurance,
            hp_bonus=s.hp_bonus,

            # 自分の防御力（防御力に比例するダメージの基準。ダメージの防御係数とは無関係）
            defense=s.defense,

            # 祈り強度（S4）。シーズンが使わなければ写さない（S3 の滅妄強度はモデルに無い）
            season_strength=(
                s.season_strength if context.character.job.season.uses_season_strength else 0
            ),
        )

        # constant_raw の効果は WorkingStat とキャラクターしか見ないので、どの文脈で足しても同じ
        constant_context = dataclasses.replace(context, working_stat=stat)
        for modifier in index.constant_raw:
            modifier.modify_raw(constant_context)
        return stat

    def build_final(self, context):
        c = context.character
        s = context.working_stat

        job = c.job

        # 敏捷1ポイント毎に0.8のファストが上昇する（ジョブに関わらず）
        s.fast_raw += s.agility * (1 + s.agility_up) * c.stat_conversion.agility_to_fast

        # 「最も高い生ステータスに+X」は、全部積まれてから行き先を決める
        s.apply_highest_primary_bonus()

        if job.main_stat:
            stat_up = getattr(s, f"{job.main_stat}_up")
            main_stat_value = getattr(s, job.main_stat) * (1 + stat_up + s.main_stat_up)
            contribution = job.main_stat_rate * main_stat_value
            # 変換率の「増加分」（アビリティ等）は、その項だけを切り捨てて加算する。
            # 例: 筋力5103・増加分0.125 なら 5103*0.6 + floor(637.875) = 3061.8 + 637。
            # 複数ソースが積んだ増加分は、合計してから1回だけ切り捨てる。
            if s.main_stat_rate_bonus:
                contribution += math.floor(main_stat_value * s.main_stat_rate_bonus)
            if job.damage_type == "physical":
                s.atk += contribution
            else:
                s.atk_magic += contribution

        # 率として直接入るファスト（バフの「ファスト+13%」）は、速度の換算より前に足す
        fast = (
            c.stat_conversion.fast_rate(s.fast_raw, s.fast_conversion_multiplier)
            + s.fast_bonus
        )
        attack_speed = (
            fast * (job.fast_to_attack_speed + s.fast_to_attack_speed_up)
            + s.attack_speed_bonus
        )

        luck = c.stat_conversion.luck_rate(s.luck_raw, s.luck_conversion_multiplier)

        # 率として直接入る器用さ（イマジンの「器用さアップ+X%」）も、属性ボーナスへの変換より前に足す
        mastery = (
            c.stat_conversion.mastery_rate(s.mastery_raw, s.mastery_conversion_multiplier)
            + s.mastery_bonus
        )
        # 器用は「そのジョブの属性」のボーナスへ変換される（全属性ボーナスには入らない）。
        # 変換率は Job.mastery_element_bonus_rate（Crimson: 火 0.72）。
        mastery_element_bonus = job.mastery_element_bonus_rate * mastery

        # HP は全ジョブ共通の式で、耐久力→HP の変換率だけがジョブごとに異なる。
        # 加算値は固定値（HP_BASE）＋因子/装備の上乗せ（hp_bonus）で、
        # 乗算値（hp_up）は因子等が加算してきたものを一括で掛ける。
        hp = (
            self.HP_BASE + s.hp_bonus
            + s.endurance * (1 + s.endurance_up) * job.endurance_to_hp_rate
        ) * (1 + s.hp_up)

        stat = FinalStat(
            # 料理攻撃力（atk_flat/matk_flat）は攻撃力アップの後に足す
            atk_magic=s.atk_magic*(1 + s.atk_magic_up) + s.matk_flat,
            atk_refinement=s.atk_refinement,
            atk_all_element=s.atk_all_element,

            atk=s.atk*(1 + s.atk_up + s.atk_up_per_mastery * mastery) + s.atk_flat,
            matk_refinement=s.matk_refinement,
            # 属性攻撃力への乗算値（アビリティ「炎舞会心」の +50% など）は
            # 加算されたものをここで1回だけ掛ける
            atk_fire_element=s.atk_fire_element*(1 + s.atk_fire_element_up),
            atk_ice_element=s.atk_ice_element*(1 + s.atk_ice_element_up),

            crit=c.stat_conversion.crit_rate(s.crit_raw, s.crit_conversion_multiplier),
            fast=fast,
            luck=luck,
            mastery=mastery,
            versatility=c.stat_conversion.versatility_rate(s.versatility_raw, s.versatility_conversion_multiplier),

            dmg_crit=s.dmg_crit,
            # 基礎 0.4（CharacterStat の既定値）＋アビリティ/モジュール/レイド武器の加算分。
            # 幸運率からの換算は全部の効果を積んだ後に足す（_apply_luck_to_dmg_luck）
            dmg_luck=s.dmg_luck,
            dmg_genmou=s.dmg_genmou,
            season_strength=s.season_strength,
            season_defense_ignore=s.season_defense_ignore,
            refinement_up=s.refinement_up,

            # 属性強度からの変換に、率として直接入るボーナス（装備のレアステータス等）と、
            # ジョブの属性側にだけ器用からの変換を足す
            all_element_bonus=c.stat_conversion.element_rate(s.all_element_strength)
                              + s.all_element_bonus,
            fire_element_bonus=c.stat_conversion.element_rate(s.fire_element_strength)
                               + s.fire_element_bonus
                               + (mastery_element_bonus if job.element == "fire" else 0.0),
            ice_element_bonus=c.stat_conversion.element_rate(s.ice_element_strength)
                              + s.ice_element_bonus
                              + (mastery_element_bonus if job.element == "ice" else 0.0),
            thunder_element_bonus=s.thunder_element_bonus,
            light_element_bonus=s.light_element_bonus,
            wind_element_bonus=s.wind_element_bonus,

            # 対ボスダメージは対象がボスのときだけ（対象のモデルが無ければ乗る）
            dmg_bonus=s.dmg_bonus + (s.boss_dmg_bonus if _against_boss(context.battle_state) else 0.0),
            skill_dmg_bonus=s.skill_dmg_bonus,
            skill_element_bonus=s.skill_element_bonus,
            physical_amp=c.stat_conversion.amp_rate(s.physical_amp_strength),
            magic_amp=c.stat_conversion.amp_rate(s.magic_amp_strength),
            final_dmg_bonus=s.final_dmg_bonus,
            defense=s.defense * (1 + s.defense_up),

            # 敵の防御力への補正（DamageCalculator が読む）
            defense_down=s.defense_down,
            defense_ignore=s.defense_ignore,
            defense_ignore_crit=s.defense_ignore_crit,

            # ファスト1%あたり、攻撃速度 job.fast_to_attack_speed%、
            # 詠唱速度 job.fast_to_chant_speed% が上昇する
            attack_speed=attack_speed,
            general_attack_speed=attack_speed,
            chant_speed=(
                fast * (job.fast_to_chant_speed + s.fast_to_chant_speed_up)
                + s.chant_speed_bonus
            ),
            # リキャスト速度はファストから換算されない（加算ボーナスのみ）
            recast_speed=s.recast_speed_bonus,

            hp=hp,
            # 炎舞ゲージの変換率は畳み込まずに素通しする（modify_final の段でも
            # up が積まれるため。読む側は FinalStat.crimson_gauge_conversion()）
            crimson_gauge_rate=s.crimson_gauge_rate,
            crimson_gauge_up=s.crimson_gauge_up,
            crimson_gauge_final_up=s.crimson_gauge_final_up,
            crimson_gauge_cost_rate=s.crimson_gauge_cost_rate,
            frame_energy_max_bonus=s.frame_energy_max_bonus,
            frame_energy_up=s.frame_energy_up,
        )
        context.final_stat = stat

        # build_working が引いたばかりなので、ここでは引き直さない（作り直しの確認を省く）
        index = c.__dict__.get("_character_modifiers")
        for modifier in gather_stat_modifiers(
            context.character, context.skill, context.battle_state, "modify_final", index,
        ):
            modifier.modify_final(context)

        for active in context.battle_state.active_modifiers:
            modifier = active.modifier
            if _overrides(type(modifier), "modify_active_final"):
                modifier.modify_active_final(context)

        self._apply_highest_primary_rate(stat, job, s)
        # 攻撃速度に応じた効果は「最も高い率」の行き先（ファストなら攻撃速度も）が決まった後で
        for name, threshold, per in stat.general_attack_speed_to:
            setattr(stat, name, getattr(stat, name) + max(0.0, stat.general_attack_speed - threshold) * per)
        self._apply_luck_to_dmg_luck(stat)

        # 会心率に掛かる割合（ゲームの AttrCritPer）。加算を全部積んだ後に1回だけ掛ける
        if stat.crit_up:
            stat.crit *= 1 + stat.crit_up
        # 会心率のしきい値を超えた分を会心ダメージへ（イゴレウス）。会心率が決まった後で行う。会心の矢の「会心率2倍」
        # （`modify_settled`）は含まない（実測。矢の会心ダメージは2倍にする前の会心率の超過分だけ増えていた）
        for threshold, rate, cap in stat.crit_excess_to_dmg_crit:
            amount = min(max(0.0, stat.crit - threshold) * rate, cap)
            stat.dmg_crit += amount
            stat.crit_excess_dmg_crit += amount
        # 決まった後の率を読む効果（「会心1%につき〜」など）
        for modifier in gather_stat_modifiers(
            context.character, context.skill, context.battle_state, "modify_settled", index,
        ):
            modifier.modify_settled(context)

        # 精錬攻撃力+%（S4）。modify_final の段で積まれた分も含めて最後に1回だけ掛ける
        if stat.refinement_up:
            stat.atk_refinement *= 1 + stat.refinement_up
            stat.matk_refinement *= 1 + stat.refinement_up

        # 幸運の一撃が出ないスキル（発動効果）。率ではなくフラグで止める
        # （「〜が発生しなくなる」系はすべてこの形）
        if not context.skill.can_be_lucky:
            context.final_stat.lucky_disabled = True

    @staticmethod
    def _apply_highest_primary_rate(stat, job, s):
        """「最も高い率に+X」（`FinalStat.add_to_highest_primary`）を、全部の効果を積んだ後の
        率で行き先を決めて足す（行き先の決まっている `primary_rate_additions` を先に足す）。率から換算される値（ファスト→攻撃/詠唱速度、器用さ→そのジョブの
        属性ボーナス、幸運→幸運ダメージ）にも同じ式で届かせる。

        `modify_final` の中で速度などを読んだ効果には入らない。攻撃速度を読む炎舞［集中］・炎舞エリア・迅速は
        `FinalStat.general_attack_speed_to` でこの後に足すので入る（実測で確認）。
        """
        for name, value in stat.primary_rate_additions:
            StatCalculator._add_primary_rate(stat, job, s, name, value)
        value = stat.highest_primary_rate_bonus
        if value:
            StatCalculator._add_primary_rate(stat, job, s, stat.highest_primary_name(), value)

    @staticmethod
    def _add_primary_rate(stat, job, s, name, value):
        setattr(stat, name, getattr(stat, name) + value)
        if name == "fast":
            attack_speed = value * (job.fast_to_attack_speed + s.fast_to_attack_speed_up)
            stat.attack_speed += attack_speed
            stat.general_attack_speed += attack_speed
            stat.chant_speed += value * (job.fast_to_chant_speed + s.fast_to_chant_speed_up)
        elif name == "mastery":
            bonus = job.mastery_element_bonus_rate * value
            if job.element == "fire":
                stat.fire_element_bonus += bonus
            elif job.element == "ice":
                stat.ice_element_bonus += bonus

    @staticmethod
    def _apply_luck_to_dmg_luck(stat):
        """幸運率から幸運の一撃倍率への換算（率1あたり0.25＋`FinalStat.dmg_luck_per_luck`）。

        全部の効果を積んだ後の幸運率で計算する。`modify_final` で率に直接足す効果（イマジンインパクトの
        専用効果の幸運+1%）も換算に入る（双炎型のステータス画面の 68.66%/108.42% と一致）。
        """
        stat.dmg_luck += stat.luck * StatCalculator.LUCK_TO_DMG_LUCK
        stat.dmg_luck += max(stat.luck, 0.0) * stat.dmg_luck_per_luck

    def build_luck_stat(self, context):
        """幸運の一撃のダメージに使うステータス（スキルに依存しない状態）。

        ゲームの幸運ダメージはスキルによらずほぼ同じ値になる（3分間の実測: 通常の幸運は
        クロス・ラーヴァ 5,810、クリムゾン 5,763）。スキル名/種別で掛かる効果——幻夢2部位の
        クロス×4、虚蝕2部位の+25% など——を入れると、クロスの幸運が実測の5〜6倍になった。
        そこで同じ時点・同じバフのまま、スキルを中立な NO_SKILL にしてステータスを組み直す。
        """
        from model.damage_context import DamageContext, NO_SKILL
        neutral = DamageContext(
            battle_state=context.battle_state,
            character=context.character,
            skill=NO_SKILL,
            attack=context.attack,
        )
        return self.build(neutral)