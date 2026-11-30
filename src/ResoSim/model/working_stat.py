from dataclasses import dataclass


@dataclass
class WorkingStat:
    """率への変換前"""
    atk_magic: float
    atk_refinement: float
    atk_all_element: float
    atk_magic_up: float

    atk: float = 0
    atk_up: float = 0
    ## ↓器用さ（率）1につき足す攻撃力アップ。器用さは build_final で率になってから決まるので、そこで atk_up に足す
    ## （双炎型の紅蓮「器用さ1%につき攻撃力+0.2%」は 0.2）
    atk_up_per_mastery: float = 0
    matk_refinement: float = 0
    atk_fire_element: float = 0
    atk_ice_element: float = 0

    crit_raw: float = 0
    fast_raw: float = 0
    luck_raw: float = 0
    mastery_raw: float = 0
    versatility_raw: float = 0

    dmg_crit: float = 0
    dmg_luck: float = 0
    dmg_genmou: float = 0

    intellect: float = 0
    strength: float = 0
    agility: float = 0
    strength_up: float = 0
    agility_up: float = 0
    intellect_up: float = 0
    main_stat_up: float = 0

    all_element_strength: float = 0
    all_element_bonus: float = 0
    fire_element_strength: float = 0
    ice_element_strength: float = 0
    # 属性強度からの変換とは別に、率として直接加算されるもの
    # （レイド武器の「氷属性ボーナス+8%」など）
    fire_element_bonus: float = 0
    ice_element_bonus: float = 0
    # ジョブの属性に無い属性のボーナス（イマジンの「雷/光/風属性ボーナス+X%」）。
    # その属性の攻撃（Skill.element。イマジンの落雷など）にだけ掛かる
    thunder_element_bonus: float = 0
    light_element_bonus: float = 0
    wind_element_bonus: float = 0

    dmg_bonus: float = 0
    # 対ボスダメージ。対象がボスのときだけ FinalStat.dmg_bonus に足す（`StatCalculator.build_final`）
    boss_dmg_bonus: float = 0
    skill_dmg_bonus: float = 0
    skill_element_bonus: float = 0

    ## ↓料理の「追加で物理/魔法攻撃力+N」（料理攻撃力）。攻撃力アップ（atk_up）の
    ## **後**に足される: 攻撃力 = (…)×(1 + 攻撃力アップ) + 料理攻撃力
    atk_flat: float = 0
    matk_flat: float = 0
    ## ↓物理/魔法増強強度（薬の「物理ダメージ強化度+N」）。
    ## 率（増強%）へは 強度 ÷ (強度 + 11000) で変換される（StatConversion.amp_rate）
    physical_amp_strength: float = 0
    magic_amp_strength: float = 0

    ## ↓火/氷属性攻撃力への乗算値（「火属性攻撃力+50%」＝アビリティ「炎舞会心」）。
    ## 複数ソースは加算してから、StatCalculator.build_final が1回だけ乗算する。
    atk_fire_element_up: float = 0
    atk_ice_element_up: float = 0

    ## ↓敵の防御力。DamageCalculator の防御係数が使う:
    ##   敵の防御力 = (基礎防御力 － defense_down) × (1 － 防御力無視%)
    ## defense_ignore_crit は**会心の一撃のときだけ**無視率に加算される分
    ## （アビリティ「炎舞破甲」＝会心ダメージを与えると物理防御力を22%無視）。
    defense_down: float = 0
    defense_ignore: float = 0
    defense_ignore_crit: float = 0
    ## ↓ダメージ式の最終段（他の全ての倍率の後に1回だけ掛かる）。
    ## 「最終ダメージ+X%」系はここへ加算する。
    final_dmg_bonus: float = 0

    ## ↓ファスト（率）への直接の加算。バフの「ファスト+13%」など。
    ## 変換後の率に足されてから攻撃速度/詠唱速度が換算されるので、速度にも届く
    ## （FinalStat.fast に後から足すと速度には届かない）。
    fast_bonus: float = 0
    ## ↓器用さ（率）への直接の加算。イマジンの「器用さアップ+X%」。fast_bonus と同じく
    ## 変換後の率に足されてから器用さ→属性ボーナスの変換を通るので、属性ボーナスにも届く
    mastery_bonus: float = 0

    ## ↓速度（ファスト由来以外の加算分）
    attack_speed_bonus: float = 0
    chant_speed_bonus: float = 0
    ## ↓リキャスト速度。ファスト由来は無く、この加算分だけで決まる
    recast_speed_bonus: float = 0
    ## ↓ファスト→速度の変換率そのものへの加算（アビリティ等）
    fast_to_attack_speed_up: float = 0
    fast_to_chant_speed_up: float = 0

    ## ↓HP。耐久力は CharacterStat から写され、hp_up は因子/アビリティが
    ## modify_raw で加算する「乗算値」（複数ソースは加算してから一括で乗算される）。
    ## hp_bonus は「加算値」のうち固定値（StatCalculator.HP_BASE）に上乗せされる分で、
    ## 因子/アビリティは modify_raw で、装備はレアステータス（HP上限アップ）経由で積む。
    endurance: float = 0
    hp_bonus: float = 0
    hp_up: float = 0
    ## ↓「耐久力+X%」（イマジンのパッシブ）。耐久力へ (1 + これ) を掛けてから HP へ換算する
    endurance_up: float = 0

    ## ↓自分の防御力（CharacterStat.defense）と「物理防御力+X%」。敵の防御力ではない
    ## （そちらは defense_down / defense_ignore）。防御力に比例するダメージ
    ## （Skill.scaling == "defense"。イマジンのファルファラ/黒磊兵団の指揮官）が読む
    defense: float = 0
    defense_up: float = 0

    ## シーズン（S4: 祈り強度）。自分の祈り強度は装備（CharacterStat.season_strength）と効果が積む。
    ## 対象の祈り強度との差で与ダメージが変わり（DamageCalculator._season_strength_multiplier）、
    ## 祈り強度に比例する固定ダメージ（Skill.scaling == "season_strength"）の基準にもなる
    season_strength: float = 0
    ## 祈願防御無視（S4 の映痕「極性」）。敵の祈願防御力から引く（DamageCalculator._season_defense_multiplier）
    season_defense_ignore: float = 0
    ## 精錬攻撃力+%（S4 の心相儀の精錬ノード・映痕）。物理/魔法の精錬値の両方に掛かる
    refinement_up: float = 0

    ## ↓リソース獲得。crimson_gauge_rate は「与ダメージの何割がゲージに変換されるか」で、
    ## ジョブ固有パッシブ（Job.passives）が modify_raw で積む。crimson_gauge_up は
    ## 「回復効果+X%」の乗算値（複数ソースは加算してから一括で乗算される）。
    ## crimson_gauge_final_up は「炎舞回復**最終**効果」（紅蓮の覚悟）で、up とは別段。
    ## 畳み込みは行わず3項とも FinalStat へ素通しし、読む側が
    ## FinalStat.crimson_gauge_conversion() を呼ぶ（up は modify_final の段でも
    ## 積まれるため——炎舞エリア・迅速は攻撃速度を見る）。
    crimson_gauge_rate: float = 0
    crimson_gauge_up: float = 0
    crimson_gauge_final_up: float = 0

    ## ↓炎舞ゲージを支払うときの倍率（アビリティ「炎の契約」で 0.5 になる）。
    ## 乗算値なので既定は 1.0。BurningRush._pay が読む。
    crimson_gauge_cost_rate: float = 1.0

    ## ↓リソース上限への加算（アビリティ等）。
    ## ResourceDefinition.maximum_bonus_stat が名指した FinalStat のフィールドを
    ## BattleState.from_character が戦闘開始時に1度だけ読む。
    frame_energy_max_bonus: float = 0

    ## ↓「生成される霊火+X%」（イグニッション）。獲得量に (1 + これ) が掛かる。
    ## FinalStat へ素通しされ、獲得側（skills/twin_striker_crimson.py の
    ## gain_frame_energy）が読む。
    frame_energy_up: float = 0

    ## ↓メインステータス→攻撃力の「変換率の増加分」（アビリティ等）。
    ## 基礎の Job.main_stat_rate とは別に持つのは、この項だけが
    ## 切り捨てて加算されるため（StatCalculator.build_final）。
    main_stat_rate_bonus: float = 0

    ## ↓ステータスの変換率の変更用（因子）
    crit_conversion_multiplier: float = 1.0
    fast_conversion_multiplier: float = 1.0
    luck_conversion_multiplier: float = 1.0
    mastery_conversion_multiplier: float = 1.0
    versatility_conversion_multiplier: float = 1.0


    ## ↓5つのうちの最大値に加算するために使う
    ## （add_to_highest_primary が溜め、StatCalculator.build_final が行き先を決めて足す）
    highest_primary_bonus: float = 0
    _primary_names = (
        "crit_raw",
        "fast_raw",
        "luck_raw",
        "mastery_raw",
        "versatility_raw",
    )
    def highest_primary_name(self):
        return max(
            self._primary_names,
            key=lambda name: getattr(self, name),
        )
    def add_to_highest_primary(self, value):
        """「5つのうち最も高いものに+X」。どれが最も高いかは、他の効果がすべて
        積まれた後（敏捷→ファスト変換の後）に決まるので、ここでは量だけを溜めておき
        `StatCalculator.build_final` が `apply_highest_primary_bonus` で1回だけ足す。
        その場で足すと、後から積まれるもの（エメラルドホーンのファスト+12600 など）を
        見ずに行き先が決まってしまう（装備更新後の炎舞のビルドで、ゲームがファストへ
        入れている +2000 が会心へ入っていた）。"""
        self.highest_primary_bonus += value
    def apply_highest_primary_bonus(self):
        if not self.highest_primary_bonus:
            return
        name = self.highest_primary_name()
        setattr(
            self,
            name,
            getattr(self, name) + self.highest_primary_bonus,
        )
        self.highest_primary_bonus = 0