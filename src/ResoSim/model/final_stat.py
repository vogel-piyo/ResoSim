from dataclasses import dataclass, field


@dataclass
class FinalStat:
    """その時だけの攻撃の計算専用（Characterのコピーから書き換える）"""
    atk_magic: float
    atk_refinement: float
    atk_all_element: float

    crit: float
    fast: float
    luck: float
    mastery: float
    versatility: float

    dmg_crit: float
    dmg_luck: float
    dmg_genmou: float = 0

    ## シーズン（S4: 祈り強度）。自分の祈り強度は装備（CharacterStat.season_strength）と効果が積む。
    ## 対象の祈り強度との差で与ダメージが変わり（DamageCalculator._season_strength_multiplier）、
    ## 祈り強度に比例する固定ダメージ（Skill.scaling == "season_strength"）の基準にもなる
    season_strength: float = 0
    ## 祈願防御無視（S4 の映痕「極性」）。敵の祈願防御力から引く（DamageCalculator._season_defense_multiplier）
    season_defense_ignore: float = 0
    ## 精錬攻撃力+%（S4 の心相儀の精錬ノード・映痕）。物理/魔法の精錬値の両方に掛かる
    refinement_up: float = 0

    # 幸運の一撃そのものを止める（アビリティ「イラプション［炎舞］」）。
    # 率（luck）を0にする形にしないのは、gather_modifiers の後ろにいる Modifier が
    # 足し戻すと黙って復活してしまうため。判定する DamageCalculator が直接見る。
    lucky_disabled: bool = False

    # そのスキルの幸運の一撃だけに乗る幸運の一撃倍率（双炎型の「イラプション・破」）。
    # 幸運ダメージはスキルに依存しないステータス（StatCalculator.build_luck_stat）で計算するので、
    # スキルで決まる分はここに積み、DamageCalculator._luck_damage が攻撃のステータスから足す
    skill_dmg_luck: float = 0

    # 幸運率1あたりの幸運の一撃倍率の追加分（イラプション・破）。StatCalculator が全部の効果を積んだ後の
    # 幸運率で dmg_luck へ足す
    dmg_luck_per_luck: float = 0

    # 幸運の一撃の部分だけの会心率の増減（双炎[連撃] の「幸運の一撃の会心率-20%」）。
    # ゲームは幸運の一撃をヒットとは別の表示（幸運/会心幸運）で出し、ヒット本体の会心率は変わらない。
    # DamageCalculator はヒットの会心と同じ乱数を「会心率＋この値」と比べる（既定0ならヒットの会心と同じ）
    lucky_crit: float = 0
    # 会心率に掛かる割合（ゲームの AttrCritPer）。全部の加算を積んだ後に crit ×(1 + crit_up)。
    # S4 の怒炎狂鋭・一（1スタック+2.5%）がこれ（S4炎舞3分320紫の実測: 終了時の会心 38.71% ＝ 加算分 36.01% × 1.075）
    crit_up: float = 0
    # 「会心率のしきい値を超えた分の一定割合を会心ダメージへ」（イゴレウスのアクティブ）。(しきい値, 割合, 上限) の並び。
    # 全部の効果を積んで crit_up を掛けた後の会心率で、StatCalculator が dmg_crit へ足す
    # （modify_final の途中で会心率を読むと、後から足されるイグニッションなどの会心が入らない）
    crit_excess_to_dmg_crit: list = field(default_factory=list)
    # dmg_bonus に入っている分のうち、主対象（生きている先頭の敵）へのダメージにだけ乗る分。ほかの敵の
    # ダメージからは `adjust_target_bonuses` で引く（イマジン「蝕花の残影」）
    main_target_dmg_bonus: float = 0
    # crit_excess_to_dmg_crit のうち実際に dmg_crit へ足した量（炎舞ゲージはこの分を数えない。`CrimsonGaugeConversion`）
    crit_excess_dmg_crit: float = 0
    # 「攻撃速度に応じて〜」（炎舞［集中］・炎舞エリア・迅速）。(フィールド名, しきい値, 1あたり) の並びで、
    # 「最も高い率に+X」（ファストなら攻撃速度にも届く）を足した後の general_attack_speed で、StatCalculator が
    # フィールドへ max(0, 攻撃速度 − しきい値) × 1あたり を足す（modify_final の途中で読むと、ステータスハーモニーの
    # ファストの分の攻撃速度が入らない。S4炎舞3分320金の実測で、その分だけラッシュが一律 0.73% 低かった）
    general_attack_speed_to: list = field(default_factory=list)
    # 行き先の決まっている率への加算 [(名前, 量), ...]。「最も高い率に+X」（`add_to_highest_primary`）と同じく、
    # 全部の効果を積んだ後に、換算される値（ファスト→速度など）まで届かせて足す（ステータスハーモニー）
    primary_rate_additions: list = field(default_factory=list)

    atk: float = 0
    matk_refinement: float = 0
    atk_fire_element: float = 0
    atk_ice_element: float = 0

    all_element_strength: float = 0
    all_element_bonus: float = 0
    fire_element_strength: float = 0
    fire_element_bonus: float = 0
    ice_element_strength: float = 0
    ice_element_bonus: float = 0
    # ジョブの属性に無い属性のボーナス（その属性の攻撃＝Skill.element にだけ掛かる）
    thunder_element_bonus: float = 0
    light_element_bonus: float = 0
    wind_element_bonus: float = 0

    dmg_bonus: float = 0
    skill_dmg_bonus: float = 0
    skill_element_bonus: float = 0
    # 物理/魔法増強%（ダメージ式の「×(1 + 増強%)」。Job.damage_type の側だけが掛かる）
    physical_amp: float = 0
    magic_amp: float = 0
    # 幸運の一撃のダメージにだけ足す増強%（蒼海・暁光の武器改造「幸運の一撃の物理/魔法増強」。足すのはジョブの側だけ）
    lucky_amp: float = 0
    # 幸運の一撃のダメージの汎用の区分（1＋幸運率＋汎用）にだけ足す分（双炎・幸運）。ステータス画面には出ない
    lucky_dmg_bonus: float = 0

    # 敵の防御力（DamageCalculator._defense_multiplier）:
    #   敵の防御力 = (基礎防御力 － defense_down) × (1 － 防御力無視%)
    # defense_ignore_crit は会心の一撃のときだけ無視率へ加算される（炎舞破甲）。
    defense_down: float = 0
    defense_ignore: float = 0
    defense_ignore_crit: float = 0
    # ダメージ式の最終段（DamageCalculator が他の全ての倍率の後に1回だけ掛ける）。
    # 最終ダメージの効果どうしは足し合わずに掛け合わさるので、`add_final_dmg` で積む
    final_dmg_bonus: float = 0
    # 装備のセット効果による最終ダメージ。アビリティの最終ダメージ（final_dmg_bonus）とは
    # **別枠で掛け算**される——幻夢2部位の+300%と炎舞連撃の+27.5%が加算ではなく乗算で
    # 効いていた実測（炎舞連撃11スタックのクロス）から。
    equipment_final_dmg_bonus: float = 0
    # ダメージ全体へ最後に掛かる倍率（既定1.0）。「自身の与ダメージが最終的に-80%」
    # （イマジン「黒磊兵団の先鋒隊長」のパッシブ）のような、他のどの区分とも足し合わない減衰用
    damage_multiplier: float = 1.0
    # 攻撃の倍率への加算（「ダメージに攻撃力のX%を追加」。イマジン「ブラッドバウル」）。
    # 攻撃力を基準にするスキル（Skill.scaling == "atk"）の倍率に足される
    extra_atk_ratio: float = 0

    # 自分の防御力（防御力に比例するダメージの基準。敵の防御力ではない）
    defense: float = 0

    # fast から換算した速度。発動時間/詠唱時間/継続発動の間隔の短縮に使う
    attack_speed: float = 0
    chant_speed: float = 0
    # スキル種別に依らない攻撃速度（ステータス画面に出る値）。StatCalculator.build_final が
    # attack_speed と同じ値で作り、以後は誰も書き換えない。「攻撃速度X%につき」の効果は
    # こちらを読む——attack_speed の方は modify_final の段で「マスタースキル攻撃速度+5%」
    # 「バーニングラッシュの攻撃速度+20%」のようなスキル種別ごとの分が足されるため。
    general_attack_speed: float = 0
    # リキャスト時間/チャージ回復時間の短縮に使う（fast 由来は無い）。
    # RecastManager が毎時刻これを読むので、進行中のリキャストにも遡って効く。
    recast_speed: float = 0

    # 算出済みの最大HP（StatCalculator.build_final）。
    # BattleState.from_character が戦闘開始時に一度だけ読んでリソースの上限にする。
    hp: float = 0

    # 与ダメージのうち crimson_gauge へ変換される割合。**畳み込み前の3項**で持ち、
    # 読む側は crimson_gauge_conversion() を呼ぶ（modify_final の段でも up が積まれる
    # ため——アビリティ「炎舞エリア・迅速」は攻撃速度を見る）。率0のジョブでは何も起きない。
    crimson_gauge_rate: float = 0
    crimson_gauge_up: float = 0
    crimson_gauge_final_up: float = 0

    # 炎舞ゲージを支払うときの倍率（アビリティ「炎の契約」で 0.5 になる）
    crimson_gauge_cost_rate: float = 1.0

    # リソース上限への加算（ResourceDefinition.maximum_bonus_stat が名指す）。
    # hp と同じく BattleState.from_character が戦闘開始時に1度だけ読む。
    frame_energy_max_bonus: float = 0

    # 「生成される霊火+X%」。霊火を獲得する側が (1 + これ) を掛ける。
    frame_energy_up: float = 0

    def add_final_dmg(self, bonus):
        """「最終ダメージ+X%」を1つ積む。効果どうしは**掛け算**。

        S4炎舞の極320 の実測で、熱き戦意の+20%・特化の矢の+20%・炎舞連撃が重なったバーニングクロスは
        1.2×1.2×(1＋炎舞連撃)、熱き戦意と特化の矢が重なったラッシュは 1.2×1.2（足す形の 1.4 ではない）に
        0.1%以内で合う。
        """
        self.final_dmg_bonus = (1 + self.final_dmg_bonus) * (1 + bonus) - 1

    def crimson_gauge_conversion(self):
        """与ダメージのうち crimson_gauge へ変換される割合（3項を畳み込んだ値）。"""
        return (
            self.crimson_gauge_rate
            * (1 + self.crimson_gauge_up)
            * (1 + self.crimson_gauge_final_up)
        )

    _primary_names = (
        "crit",
        "fast",
        "luck",
        "mastery",
        "versatility",
    )
    def highest_primary_name(self):
        """「最も高い率」。会心は会心率に掛かる割合（`crit_up`。ゲームの AttrCritPer）を掛けた後の
        値で比べる（ステータス画面に出る会心率。掛けるのは `StatCalculator.build_final` でこれより後）。
        """
        return max(
            self._primary_names,
            key=lambda name: self.crit * (1 + self.crit_up) if name == "crit" else getattr(self, name),
        )
    # 「会心/ファスト/幸運/器用/万能のうち最も高い率に+X」の合計。行き先は全部の効果を
    # 積んだ後で `StatCalculator.build_final` が決めて足す（ファストなら速度、器用さなら
    # 属性ボーナスまで届かせる）
    highest_primary_rate_bonus: float = 0

    def add_to_highest_primary(self, value):
        """最も高い率に +value（行き先は `StatCalculator.build_final` が最後に決める）。

        その場で率に足すと、速度・属性ボーナスへの換算が済んだ後なので、行き先が
        ファスト/器用さのときに効果が消える。
        """
        self.highest_primary_rate_bonus += value