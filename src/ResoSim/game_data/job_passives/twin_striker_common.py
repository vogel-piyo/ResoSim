from game_data.battle_helpers import (
    add_stacks,
    count_active,
    progress,
    resource,
    resource_amount,
    resource_is_full,
    snapshot,
    target_state,
)
from model.modifier import Modifier


# frame_soul を稼ぐスキル種別（通常攻撃＝basic、特殊攻撃＝special）
SOUL_SKILL_TYPES = ("basic", "special")


def _special_stacks(battle_state):
    """有効な特殊攻撃のスタック（敵のデバフ）。"""
    return [a.modifier for a in battle_state.active_modifiers if isinstance(a.modifier, SpecialHitStack)]


class SpecialHitStack(Modifier):
    """特殊攻撃の命中で付く「ターゲットが受ける自身のダメージアップ+2.5%」1スタック分。

    ターゲット（敵）が受けるダメージの補正は、自分の与ダメージへの汎用ボーナス
    （dmg_bonus）として扱う。物理/魔法ダメージや対ボスダメージを dmg_bonus に
    寄せているのと同じ扱い。

    共通アビリティに、この効果を対象のHPで強化するノードがある:
    「対象のHPが80%未満だった場合、基本効果+30%。対象のHPが低いほどボーナスが増え、
    HPが30%まで低下するとボーナスが最大値の100%に達する。」
    → 基本効果 × (1 + 強化)。強化は HP 80%以上で 0、80%未満で +30% から始まり、
    HP 30% で +100% に達する（間は比例。比例は仮）。

    対象のモデル（BattleState.target）が無いときは最大（+100%）とする
    （battle_helpers.target_state の約束）。

    タイマーはスタック全体で1つで、付くたびに（上限でも）効果時間が戻る（`battle_helpers.add_stacks`）。
    強化はスタックが付いた時点ではなく**ダメージ計算の時点の**対象のHPで決まる。

    **敵に付くデバフ**で、特殊攻撃が当たった敵にだけ付く（ゲームでも敵のデバフとして表示される）。
    敵ごとに1つのインスタンス（スタック数とタイマーを敵ごとに持つ）で、`target` は付いた敵の番号
    （`TargetState.hps` の位置。None なら対象が1体・対象のモデルなし）。
    ステータスには主対象に付いている分だけを足し、ほかの敵のダメージは
    `TwinStrikerCommonPassive.adjust_target_damages` が付き方の差だけ直す。5体のかかしの1分間の実測で、
    ブレイズアクス（3体まで）の後は当たった3体だけ値が ×1.024（汎用の区分 約2.05 に+5%）高かった。
    """

    affects_recast_speed = False

    def __init__(self, target=None, stacks=1):
        self.target = target
        self.stacks = stacks

    def covers(self, index):
        return self.target is None or index == self.target

    BASE_DAMAGE_UP = 0.025

    # 対象のHPによる強化（基本効果に対する割合）
    ENHANCE_BELOW_HP_RATIO = 0.80   # 対象のHPがこの割合を下回ると強化が始まる
    ENHANCE_MIN = 0.30              # 始まった瞬間の強化
    ENHANCE_MAX = 1.00              # 最大の強化
    ENHANCE_FULL_AT_HP_RATIO = 0.30 # 対象のHPがこの割合まで下がると最大

    def modify_active_final(self, context):
        if context.skill.by_summon:
            return
        if self.target is not None:
            target = target_state(context.battle_state)
            if target is not None and not self.covers(target.alive_indices()[0] if target.alive_count else 0):
                return
        context.final_stat.dmg_bonus += self.damage_up(context.battle_state) * self.stacks

    @classmethod
    def damage_up(cls, battle_state):
        """1スタックあたりのダメージアップ（強化込み。主対象のHPで決まる）。"""
        return cls.BASE_DAMAGE_UP * (1 + cls.enhancement(battle_state))

    @classmethod
    def damage_up_at(cls, ratio):
        """残りHPの割合が `ratio` の敵への1スタックあたりのダメージアップ。"""
        return cls.BASE_DAMAGE_UP * (1 + cls.enhancement_at(ratio))

    @classmethod
    def enhancement(cls, battle_state):
        """対象のHPによる強化（0 / 0.30〜1.00）。"""
        target = target_state(battle_state)
        if target is None:
            return cls.ENHANCE_MAX
        return cls.enhancement_at(target.ratio)

    @classmethod
    def enhancement_at(cls, ratio):
        if ratio >= cls.ENHANCE_BELOW_HP_RATIO:
            return 0.0
        span = cls.ENHANCE_BELOW_HP_RATIO - cls.ENHANCE_FULL_AT_HP_RATIO
        progress = min((cls.ENHANCE_BELOW_HP_RATIO - ratio) / span, 1.0)
        return cls.ENHANCE_MIN + (cls.ENHANCE_MAX - cls.ENHANCE_MIN) * progress


class TwinStrikerCommonPassive(Modifier):
    """ツインストライカー共通アビリティーツリー前半

    アビリティツリーのノードではなく Job.passives に載せる常在機構として扱う。
    ゲーム内では前半のポイントを30点使っているが、型を選べば必ず取るものなので
    選択の余地は無い（消費ポイントは AbilityPattern.fixed_first_half_points が持つ）。

    型（crimson/formless）で違うのは「frame_soul が最大スタックのときの効果」だけ
    なので、そこだけ apply_max_soul_bonus() に切り出して型ごとのサブクラスに任せる。
    """

    name = "twin_striker_common_ability"

    # 火属性攻撃力+25、筋力+50
    FIRE_ELEMENT_ATK = 25
    STRENGTH = 50

    # 攻撃力変換率 +0.125（Crimson は 0.6 → 0.725）。増加分の項だけが切り捨てられる:
    #   筋力による攻撃力 = 筋力 × 0.6 + floor(筋力 × 0.125)
    # 切り捨ては StatCalculator.build_final が行う（0.6 の項には掛からない）。
    MAIN_STAT_RATE_BONUS = 0.125

    # ファスト→攻撃速度の変換率 +1.0（Crimson は 0.6 → 1.6）
    FAST_TO_ATTACK_SPEED = 1.0

    # 筋力がこの値に達すると、マスタースキルのダメージアップ+5%
    MASTERY_DAMAGE_STRENGTH = 500
    MASTERY_DAMAGE_UP = 0.05

    # 筋力がこの値に達すると、frame_soul の効果+50%。
    # **会心ダメージには掛からない**（ゲームの仕様と実測で確認）。攻撃速度には掛けている。
    # 幸運ダメージに掛かるかは未確認（このビルドは会心確率 > 幸運確率で通らない）。
    SOUL_BOOST_STRENGTH = 300
    SOUL_BOOST = 0.5

    # frame_soul 1スタックあたりの効果
    SOUL_ATTACK_SPEED = 0.05    # マスタースキル攻撃速度（効果文の値）
    # 上に SOUL_BOOST（+50%）を掛けると 7.5% だが、**実測は 6.25%（5%×1.25）**。
    # 炎魂を保ったままのバーニングラッシュを20〜77ヒット続けた所要時間（炎魂1/3/5、
    # エメラルドホーンの有無、1分間の最初の区間の5件）から、炎舞加速の+20%を引いて
    # 1つあたり 6.20%±0.07%。6.25% で5件とも誤差（ヒットの表示は0.0806秒刻み）の範囲に
    # 収まり、7.5% と以前の 9.5% は外れる。9.5% は支払い1回ぶん（33フレーム）と
    # クリムゾンの1ヒット目までの時間という短い測定から出したもので、0.08秒刻みの
    # 影響をまともに受けていた。効果文から導けないので実測の値をそのまま持つ
    # （筋力300未満なら効果文どおり 5%）。
    SOUL_ATTACK_SPEED_BOOSTED = 0.0625
    SOUL_DMG_LUCK = 0.016       # 幸運確率 >= 会心確率 のとき、幸運ダメージ
    SOUL_DMG_CRIT = 0.012       # 会心確率 >  幸運確率 のとき、会心ダメージ

    # 特殊攻撃の命中で付くスタック（ターゲットが受けるダメージアップ）
    SPECIAL_STACK_DURATION = 8
    SPECIAL_STACK_CAP = 3

    # 自身のHPが対象より高い場合ダメージ+5%。炎魂があるとこの効果が+50%増えて 7.5% になる。
    # HPは**割合どうし**で比べる（_hp_above_target）。「炎魂がある」は**発動した時点の**
    # 炎魂で判定する（堕炎の宿命が同じ発動で消費した分も数える）。
    # 対象のモデル（BattleState.target）が無いときは条件が成立しているものとして扱う。
    HP_ADVANTAGE_DAMAGE = 0.05
    HP_ADVANTAGE_SOUL_BOOST = 0.5
    # 発動した時点の炎魂の数を、その発動の攻撃へ受け渡すキー（battle_helpers.snapshot）
    SOULS_AT_CAST = "_twin_striker_souls_at_cast"

    # frame_energy の上限+50 と、繰り上がりの単位
    FRAME_ENERGY_MAX_BONUS = 50
    FRAME_ENERGY_PER_SOUL = 50

    def modify_raw(self, context):
        stat = context.working_stat

        # 火属性攻撃力+25、筋力+50。
        # 筋力は、下の変換率や modify_final の閾値判定より先に足しておく。
        stat.atk_fire_element += self.FIRE_ELEMENT_ATK
        stat.strength += self.STRENGTH

        # 攻撃力変換率の増加（切り捨ては StatCalculator.build_final 側）
        stat.main_stat_rate_bonus += self.MAIN_STAT_RATE_BONUS

        # ファスト→攻撃速度の変換率の増加
        stat.fast_to_attack_speed_up += self.FAST_TO_ATTACK_SPEED

        # リソース「frame_energy」の上限+50
        stat.frame_energy_max_bonus += self.FRAME_ENERGY_MAX_BONUS

        if resource_is_full(context.battle_state, "frame_soul"):
            self.apply_max_soul_bonus(context)

    def apply_max_soul_bonus(self, context):
        """frame_soul が最大スタックに達しているときの効果（型ごとに実装する）。

        crimson : リソース「crimson_gauge」の回復効果+10%
        """

    def modify_final(self, context):
        stat = context.working_stat
        final = context.final_stat
        skill_type = context.skill.skill_type

        # 筋力が500ptに達すると、マスタースキルのダメージアップ+5%
        if skill_type == "mastery" and stat.strength >= self.MASTERY_DAMAGE_STRENGTH:
            final.skill_dmg_bonus += self.MASTERY_DAMAGE_UP

        souls = resource_amount(context.battle_state, "frame_soul")

        # 自身のHPが対象より高い場合ダメージ+5%（炎魂があれば7.5%）。
        # 炎魂0でも本体は乗るので、下の早期 return より前に置くこと。
        if self._hp_above_target(context.battle_state):
            advantage = self.HP_ADVANTAGE_DAMAGE
            at_cast = snapshot(context.battle_state, self.SOULS_AT_CAST).get(
                context.skill.name
            )
            if souls or at_cast:
                advantage *= 1 + self.HP_ADVANTAGE_SOUL_BOOST
            final.dmg_bonus += advantage

        if not souls:
            return

        # 筋力が300ptに達すると、frame_soul の効果+50%
        # （会心・幸運の一撃ダメージには掛からない——双炎型のステータス画面で炎魂5個の倍率が
        # 108.42%→116.42%＝1.6%×5。最大スタック時の効果にも掛けていない）

        # frame_soul 1つにつきマスタースキル攻撃速度。スキル種別ごとの分なので
        # attack_speed にだけ足し、general_attack_speed には入れない
        # （「攻撃速度X%につき〜」の効果に炎魂ぶんを入れないため）。
        if skill_type == "mastery":
            per_stack = (
                self.SOUL_ATTACK_SPEED_BOOSTED
                if stat.strength >= self.SOUL_BOOST_STRENGTH
                else self.SOUL_ATTACK_SPEED
            )
            final.attack_speed += per_stack * souls

    def modify_settled(self, context):
        # frame_soul 1つにつき、幸運確率と会心確率の大小で、伸びる側の一撃ダメージが変わる
        # （バフまで入った後の率で比べる）
        souls = resource_amount(context.battle_state, "frame_soul")
        if not souls:
            return
        final = context.final_stat
        if final.luck >= final.crit:
            final.dmg_luck += self.SOUL_DMG_LUCK * souls
        else:
            final.dmg_crit += self.SOUL_DMG_CRIT * souls

    @staticmethod
    def _hp_above_target(battle_state):
        """自身のHPの割合が対象のHPの割合より高いか。

        実数ではなく**割合（%）どうし**で比べる。新品の対象（100%）には自分も100%なので
        乗らず、少しでも削れると乗る——新品の対象に撃ったバーニングクロスは1ヒット目に乗らず
        2ヒット目にだけ乗る（汎用ダメージ区分で×1.036）ことが、実測4件と一致する。

        対象のモデルが無いときは成立しているものとして扱う（battle_helpers.target_state）。
        自身のHPがまだ登録されていない瞬間（BattleState.from_character の初回計算）も
        同じ扱いにする——そこで求めるのは最大HPで、dmg_bonus は関係しないため。
        """
        target = target_state(battle_state)
        hp = resource(battle_state, "hp")
        if target is None or hp is None:
            return True
        return hp.current / hp.maximum > target.ratio

    def on_cast(self, skill, simulator):
        """発動した時点の炎魂を、その発動の攻撃へ受け渡す。

        堕炎の宿命はクロス/ラーヴァ/クリムゾンの発動時に炎魂を消費するが、「炎魂があれば
        +7.5%」は消費する前の炎魂で判定される（炎魂1からのクロスの実測。仮）。
        Job.passives は gather_modifiers の先頭なので、アビリティの on_cast
        （堕炎の宿命の消費）より先にここが呼ばれる。
        """
        souls = resource_amount(simulator.state, "frame_soul")
        snapshot(simulator.state, self.SOULS_AT_CAST).put(skill.name, souls)

    def on_hit(self, context, result, simulator):
        skill_type = context.skill.skill_type

        # 特殊攻撃か通常攻撃が命中するたび frame_soul を1獲得（上限で頭打ち）。
        # 「持続10秒」は減衰の仕組みが無いため未実装で、溜まったままになる。
        if skill_type in SOUL_SKILL_TYPES:
            simulator.gain_resource("frame_soul", 1, source=self)

        # 特殊攻撃が命中すると、当たった敵に「受ける自身のダメージアップ」のスタックが増える（敵ごとに上限まで）
        if skill_type != "special":
            return
        target = target_state(context.battle_state)
        if target is None or not result.target_damages:
            add_stacks(simulator, SpecialHitStack, lambda n: SpecialHitStack(None, n), 1,
                       self.SPECIAL_STACK_CAP, self.SPECIAL_STACK_DURATION,
                       match=lambda m: m.target is None)
            return
        indices = result.target_indices or target.alive_indices()[:len(result.target_damages)]
        for index in indices:
            add_stacks(simulator, SpecialHitStack, lambda n, i=index: SpecialHitStack(i, n), 1,
                       self.SPECIAL_STACK_CAP, self.SPECIAL_STACK_DURATION,
                       match=lambda m, i=index: m.target == i)

    def adjust_target_damages(self, context, damages, indices):
        """特殊攻撃のスタック（敵のデバフ）の付き方が主対象と違う敵のダメージを直す。

        ステータスには主対象の分だけが入っているので、汎用の区分（1＋汎用＋スキルダメージ）の中で
        主対象の分を引いてその敵の分を足した比を掛ける。実ダメージが決まっている追加発動には掛けない。"""
        if not indices or getattr(context.skill, "flat_damage", None) is not None or context.skill.by_summon:
            return
        stacks = _special_stacks(context.battle_state)
        if not stacks or all(s.target is None for s in stacks):
            return
        target = target_state(context.battle_state)
        stat = context.final_stat
        region = 1 + stat.dmg_bonus + stat.skill_dmg_bonus
        if region <= 0:
            return

        def bonus(index):
            up = SpecialHitStack.damage_up_at(target.ratio_of(index))
            return up * sum(s.stacks for s in stacks if s.covers(index))

        # ステータスに入っているのは主対象（生きている先頭）の分。当たる敵が決まっている攻撃（敵ごとに抽選した
        # イラプション）は主対象に当たらないことがあるので、全員を主対象との差で直す
        lead = bonus(target.alive_indices()[0])
        for position, index in enumerate(indices):
            own = bonus(index)
            if own != lead:
                damages[position] *= (region - lead + own) / region

    def on_resource_gain(self, name, gained, simulator):
        """frame_energy を50獲得するたび frame_soul を1獲得。"""
        if name != "frame_energy" or gained <= 0:
            return
        souls = progress(simulator.state, "_twin_striker_frame_energy").take(
            gained, self.FRAME_ENERGY_PER_SOUL
        )
        if souls:
            simulator.gain_resource("frame_soul", souls, source=self)
