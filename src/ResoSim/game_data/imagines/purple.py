"""紫のバトルイマジン（精鋭）。

数値はスタレゾ Wiki「バトルイマジン」の一覧から。防御・回復だけの効果（バリア・被ダメージ軽減・回復）は実装していない。
「変異ミーン」（変身して別のスキルを使うもの）は実装対象外。「オセンカニクモ」は無敵と
防御力だけなので入れていない。各クラスの docstring に、落としている効果と仮に決めたことを書く。
"""

import dataclasses
from game_data.battle_helpers import counter, critical_events, lucky_events, state_of
from game_data.imagines.imagine import (
    ADAPTIVE_ATK_UP, CLASS_SKILL_TYPES, Hit, Imagine, PURPLE, RECAST_90, RECAST_120,
    SEASON_LEVEL, STEP_ACTIVE, STEP_DAMAGE, STEP_DAMAGE_B, STEP_PASSIVE,
    add_adaptive_atk_up, equipped_imagines, grow, is_own_proc, is_pressed_class_skill, IMAGINE_CAST_TIME, measured_at, pick,
    split_hit,
)


class LuckEffectImagine(Imagine):
    """パッシブが「幸運の一撃時に幸運効果: …」のイマジン。

    幸運の一撃のたびに `fire_luck_effect` を呼ぶ（内部クールダウン `LUCK_ICD`）。
    嵐のキングゴブリンの5凸（装備していない平原のイマジンの幸運効果も発動する）からも
    `fire_luck_effect` を直接呼ぶ。
    """

    LUCK_ICD = 0.1

    def on_hit(self, context, result, simulator):
        if lucky_events(context, result, simulator, self.state_key("lucky")):
            self.trigger_luck_effect(simulator)

    def trigger_luck_effect(self, simulator):
        if self.ready(simulator.state, "luck_icd", self.LUCK_ICD):
            self.fire_luck_effect(simulator)

    def fire_luck_effect(self, simulator):
        raise NotImplementedError


class ElementBonusImagine(Imagine):
    """「発動後20秒間 X属性ボーナス+8%」「X属性ボーナス+3%」の形（属性だけが違う）。"""

    RECAST = RECAST_120
    DURATION = 20
    ELEMENT_FIELD = None

    def __init_subclass__(cls, **kwargs):
        if cls.ELEMENT_FIELD is not None and "ACTIVE" not in cls.__dict__:
            cls.ACTIVE = ((cls.ELEMENT_FIELD, grow(0.08, STEP_ACTIVE)),)
            cls.PASSIVE = ((cls.ELEMENT_FIELD, grow(0.03, STEP_PASSIVE)),)
        super().__init_subclass__(**kwargs)


class KillerCrabSpider(LuckEffectImagine):
    """キラーカニクモ。幸運の一撃で爆発（物理）。爆発のたびに「幸運効果の属性ダメージ」が
    スタックする（10スタック・0.5秒）。アクティブ中はスタックが上限で減らない。

    「幸運効果の属性ダメージ」は幸運効果の攻撃（`Skill.luck_effect`）の全属性ボーナスに足す（仮）。
    """

    name = "killer_crab_spider"
    display_name = "キラーカニクモ"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 75, break_value=100),)
    EXPLOSION = grow(0.112, STEP_PASSIVE)
    STACK = grow(0.04, STEP_PASSIVE)
    MAX_STACKS = 10
    STACK_DURATION = 0.5

    class _Stacks:
        def __init__(self):
            self.count = 0
            self.until = float("-inf")

    def fire_luck_effect(self, simulator):
        self.proc(simulator, "explosion", self.value(self.EXPLOSION), luck_effect=True)
        stacks = state_of(simulator.state, self.state_key("stacks"), self._Stacks)
        now = simulator.state.time
        stacks.count = min(self.MAX_STACKS, (stacks.count if now < stacks.until else 0) + 1)
        stacks.until = now + self.STACK_DURATION

    def passive_final(self, context):
        if not context.skill.luck_effect:
            return
        state = context.battle_state
        if self.effect_active(state):
            count = self.MAX_STACKS
        else:
            stacks = state_of(state, self.state_key("stacks"), self._Stacks)
            count = stacks.count if state.time < stacks.until else 0
        context.final_stat.all_element_bonus += count * self.value(self.STACK)


class DeepGreenFang(Imagine):
    """深緑の牙。アクティブ中、クラススキルを使うたびに究極スキルの残りリキャストを短縮
    （1秒に1回）。パッシブは究極スキルのダメージ+%。"""

    name = "deep_green_fang"
    display_name = "深緑の牙"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 75, break_value=100),)
    PASSIVE = (("dmg_bonus@ultimate", grow(0.12, STEP_PASSIVE)),)
    ULT_REDUCTION = grow(0.5, STEP_ACTIVE)

    def on_cast(self, skill, simulator):
        state = simulator.state
        if not is_pressed_class_skill(skill) or not self.effect_active(state):
            return
        if not self.ready(state, "ult_icd", 1.0):
            return
        for equipped in simulator.character.skills or ():
            if equipped.skill_type == "ultimate":
                self.reduce_recast(simulator, self.value(self.ULT_REDUCTION), equipped)


class CannibalBowl(ElementBonusImagine):
    name = "cannibal_bowl"
    display_name = "カニバルバウル"
    rarity = PURPLE
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 75, break_value=99),)
    ELEMENT_FIELD = "fire_element_bonus"


class Dogolman(Imagine):
    """ドゴルマン。自身の最大HPに比例する「固定」物理ダメージ（`Skill.scaling = "hp"`。
    防御係数を通さず、他の倍率は通す——仮）。パッシブは最大HP+%。
    アクティブの「HPアップ」は時限の最大HPの変動が未対応なので入れていない。"""

    name = "dogolman"
    display_name = "ドゴルマン"
    rarity = PURPLE
    RECAST = RECAST_120
    scaling = "hp"
    HITS = (Hit(grow(0.5, STEP_ACTIVE), 75, break_value=99),)
    PASSIVE = (("hp_up", grow(0.05, STEP_PASSIVE)),)

    def effect_active(self, battle_state):
        return False


class ProvidenceEye(Imagine):
    """プロビデンスアイ。バリアは入れていない（ダメージだけ）。"""

    name = "providence_eye"
    display_name = "プロビデンスアイ"
    rarity = PURPLE
    RECAST = RECAST_120
    HITS = (Hit(grow(7.5, STEP_DAMAGE_B), 75, break_value=100),)


class VoidOgre(Imagine):
    """虚蝕オーガ。命中で虚蝕侵蝕（10秒・1秒ごとに魔法ダメージ・最大5スタック）を付け、
    侵蝕のダメージの100%ぶんHPを回復する。

    何スタック付くかが分からないので**上限の5スタック**が付くものとしている（仮）。
    リキャストは凸で変わらない60秒。
    """

    name = "void_ogre"
    display_name = "虚蝕オーガ"
    rarity = PURPLE
    target_tag = "single"
    RECAST = 60
    HITS = (Hit(grow(4.02, STEP_DAMAGE), 36, break_value=36),)
    PASSIVE = (("hp_up", grow(0.05, STEP_PASSIVE)),)
    EROSION = grow(0.24, STEP_DAMAGE)
    EROSION_FIXED = 2
    STACKS = 5
    TICKS = 10

    def on_finish(self, simulator):
        self.proc(
            simulator, "erosion", self.value(self.EROSION) * self.STACKS,
            fixed=self.EROSION_FIXED * self.STACKS, count=self.TICKS, interval=1.0,
            hit_delay=1.0,
        )

    def on_hit(self, context, result, simulator):
        if context.skill.name == f"{self.name}_erosion":
            simulator.gain_resource("hp", result.damage, source=self)

    def effect_active(self, battle_state):
        return False


class MightyBoar(Imagine):
    """マイティボア。アクティブ・パッシブとも特殊攻撃のダメージ+%（回復量は入れていない）。"""

    name = "mighty_boar"
    display_name = "マイティボア"
    rarity = PURPLE
    target_tag = "single"
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(15.0, STEP_DAMAGE), 150, break_value=200),)
    ACTIVE = (("dmg_bonus@special", grow(0.16, STEP_ACTIVE)),)
    PASSIVE = (("dmg_bonus@special", grow(0.06, STEP_PASSIVE)),)


class GoblinGuard(Imagine):
    """ゴブリン衛士。命中した対象の物理防御力ダウン（10秒・重ならない）。
    自身のレジストダメージ軽減・パッシブのレジストは入れていない。"""

    name = "goblin_guard"
    display_name = "ゴブリン衛士"
    rarity = PURPLE
    target_tag = "single"
    RECAST = RECAST_120
    DURATION = 10
    HITS = (Hit(grow(6.0, STEP_DAMAGE), 60, break_value=99),)
    DEFENSE_DOWN = grow(1000, STEP_ACTIVE)

    def active_final(self, context, buff):
        # 物理防御力だけが下がる（魔法のジョブの攻撃には効かない）
        if context.character.job.damage_type == "physical":
            context.final_stat.defense_down += self.value(self.DEFENSE_DOWN) * buff.strength


class GoblinArcher(LuckEffectImagine):
    """ゴブリン弓兵。アクティブは幸運と幸運の一撃倍率、パッシブは幸運の一撃で矢（物理）。"""

    name = "goblin_archer"
    display_name = "ゴブリン弓兵"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(9.0, STEP_DAMAGE), 88, break_value=100),)
    ACTIVE = (
        ("luck_raw", grow(17920, STEP_ACTIVE)),
        ("dmg_luck", grow(0.10, STEP_ACTIVE)),
    )
    ARROW = grow(0.112, STEP_PASSIVE)

    def fire_luck_effect(self, simulator):
        self.proc(simulator, "arrow", self.value(self.ARROW), luck_effect=True)


class FlameElderGoblin(Imagine):
    name = "flame_elder_goblin"
    display_name = "炎のエルダーゴブリン"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(5.25, STEP_DAMAGE), 52, break_value=100),)
    ACTIVE = (("intellect_up", grow(0.10, STEP_ACTIVE)),)
    PASSIVE = (("intellect_up", grow(0.04, STEP_PASSIVE)),)


class Troll(Imagine):
    """トロール。ブレイク効率（アクティブ・パッシブ）はブレイクのモデルが無いので入れていない。"""

    name = "troll"
    display_name = "トロール"
    rarity = PURPLE
    target_tag = "single"
    RECAST = RECAST_120
    HITS = (Hit(grow(9.0, STEP_DAMAGE), 90, break_value=1500),)


class BanditScoutCaptain(Imagine):
    name = "bandit_scout_captain"
    display_name = "山賊の斥候隊長"
    rarity = PURPLE
    target_tag = "single"
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 75, break_value=100),)
    ACTIVE = (("agility_up", grow(0.10, STEP_ACTIVE)),)
    PASSIVE = (("agility_up", grow(0.04, STEP_PASSIVE)),)


class BanditGuardCaptain(Imagine):
    """山賊の護衛隊長。パッシブの耐久力+%（最大HPに効く）だけ。アクティブ（アースバリア・
    被弾時の回復・時限の耐久力アップ）は防御の効果なので入れていない。"""

    name = "bandit_guard_captain"
    display_name = "山賊の護衛隊長"
    rarity = PURPLE
    RECAST = RECAST_120
    PASSIVE = (("endurance_up", grow(0.05, STEP_PASSIVE)),)


class MukuWarrior(Imagine):
    """ムークウォーリアー。自身の攻撃は必ず会心。パッシブはクラス/共鳴スキルの会心で
    必ず会心の追加の物理ダメージ（5秒に1回）。"""

    name = "muku_warrior"
    display_name = "ムークウォーリアー"
    rarity = PURPLE
    target_tag = "single"
    RECAST = RECAST_120
    DURATION = 20
    always_crit = True
    HITS = (Hit(grow(6.0, STEP_DAMAGE), 60, break_value=100),)
    ACTIVE = (
        ("crit_raw", grow(17920, STEP_ACTIVE)),
        ("dmg_crit", grow(0.08, STEP_ACTIVE)),
    )
    STRIKE = grow(0.56, STEP_PASSIVE)
    ICD = 5.0

    def on_hit(self, context, result, simulator):
        skill = context.skill
        if skill.skill_type not in CLASS_SKILL_TYPES + ("imagine",):
            return
        if not critical_events(context, result, simulator, self.state_key("crit")):
            return
        if self.ready(context.battle_state, "strike_icd", self.ICD):
            self.proc(simulator, "strike", self.value(self.STRIKE), always_crit=True)


class MukuSmasher(ElementBonusImagine):
    name = "muku_smasher"
    display_name = "ムークスマッシャー"
    rarity = PURPLE
    target_tag = "single"
    HITS = (Hit(grow(9.0, STEP_DAMAGE), 90, break_value=100),)
    ELEMENT_FIELD = "thunder_element_bonus"


class GreatFang(ElementBonusImagine):
    name = "great_fang"
    display_name = "グレートファング"
    rarity = PURPLE
    HITS = (Hit(grow(9.0, STEP_DAMAGE), 90, break_value=100),)
    ELEMENT_FIELD = "light_element_bonus"


class StormGoblinWarrior(ElementBonusImagine):
    name = "storm_goblin_warrior"
    display_name = "嵐のゴブリンウォーリアー"
    rarity = PURPLE
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 70, break_value=100),)
    ELEMENT_FIELD = "wind_element_bonus"


class DarkMistGunnerCaptain(Imagine):
    """暗霧銃士の隊長。マスタリースキルのダメージ+%（回復量は入れていない）。"""

    name = "dark_mist_gunner_captain"
    display_name = "暗霧銃士の隊長"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(7.5, STEP_DAMAGE_B), 75, break_value=100),)
    ACTIVE = (("dmg_bonus@mastery", grow(0.16, STEP_ACTIVE)),)
    PASSIVE = (("dmg_bonus@mastery", grow(0.06, STEP_PASSIVE)),)


class DarkMistSwordsmanCaptain(Imagine):
    """暗霧剣士の隊長。マスタリースキルを使うたびにヘビースラッシュが1スタック溜まり、
    アクティブで全部消費して1スタックにつきダメージ+15%。段の間隔は分からないので同時（仮）。"""

    name = "dark_mist_swordsman_captain"
    display_name = "暗霧剣士の隊長"
    rarity = PURPLE
    target_tag = "single"
    RECAST = RECAST_120
    HITS = (
        Hit(grow(0.9, STEP_DAMAGE), 9, break_value=15),
        Hit(grow(1.5, STEP_DAMAGE), 15, break_value=25),
        Hit(grow(3.6, STEP_DAMAGE), 36, break_value=60),
    )
    MAX_STACKS = (10, 10, 10, 15, 15, 20)
    PER_STACK = 0.15

    class _Stacks:
        def __init__(self):
            self.count = 0
            self.consumed = 0

    def _stacks(self, battle_state):
        return state_of(battle_state, self.state_key("stacks"), self._Stacks)

    def on_cast(self, skill, simulator):
        if skill.skill_type == "mastery" and is_pressed_class_skill(skill):
            stacks = self._stacks(simulator.state)
            stacks.count = min(self.value(self.MAX_STACKS), stacks.count + 1)

    def on_use(self, simulator):
        stacks = self._stacks(simulator.state)
        stacks.consumed, stacks.count = stacks.count, 0

    def passive_final(self, context):
        if context.skill is self:
            context.final_stat.dmg_bonus += (
                self.PER_STACK * self._stacks(context.battle_state).consumed
            )

    def effect_active(self, battle_state):
        return False


class GilmyHunter(LuckEffectImagine):
    """ギルミーハンター。アクティブは幸運と幸運の一撃倍率、パッシブは幸運の一撃で
    雷属性の雷撃。

    幸運アップの値は一覧（4480）と個別ページ（400）が食い違っているので、同系統の
    ゴブリン弓兵と同じ 4480（5凸 8960）にしてある（仮）。
    """

    name = "gilmy_hunter"
    display_name = "ギルミーハンター"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(6.5, STEP_DAMAGE), 65, break_value=100),)
    ACTIVE = (
        ("luck_raw", grow(17920, STEP_ACTIVE)),
        ("dmg_luck", grow(0.10, STEP_ACTIVE)),
    )
    THUNDER = grow(0.112, STEP_PASSIVE)

    def fire_luck_effect(self, simulator):
        self.proc(
            simulator, "thunder", self.value(self.THUNDER), luck_effect=True, element="thunder",
        )


class GilmyMage(ElementBonusImagine):
    name = "gilmy_mage"
    display_name = "ギルミーメイジ"
    rarity = PURPLE
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 70, break_value=100),)
    ELEMENT_FIELD = "ice_element_bonus"


class ForestGoblinWarrior(Imagine):
    """森のゴブリンウォーリアー。筋力+%。アクティブ中の「次の攻撃に小範囲の物理ダメージを
    追加」は倍率が書かれていないので入れていない。"""

    name = "forest_goblin_warrior"
    display_name = "森のゴブリンウォーリアー"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 75, break_value=100),)
    ACTIVE = (("strength_up", grow(0.10, STEP_ACTIVE)),)
    PASSIVE = (("strength_up", grow(0.04, STEP_PASSIVE)),)


class _ScoutStacks:
    def __init__(self):
        self.hits = []          # 直近のダメージの時刻（3秒の窓）
        self.stacks = 0
        self.expire = float("-inf")


class MukuScout(Imagine):
    """ムークスカウト。攻撃力アップは**適応**（物理ジョブなら物理攻撃力）。

    パッシブ: 3秒間に10回ダメージを与えるごとに攻撃力+X%を1スタック（最大3・持続5秒）。
    - 数えるのは自分の攻撃のヒット（発動効果も含む）と幸運の一撃（ゲームの表示で別の1回になるもの）。
      10回に届いたら数え直す（仮）
    - 新しいスタックが付くたびに全スタックの期限を5秒に更新する（仮）
    双炎型のアクススパイラル単発の実測で、1ヒット目には乗らず、5・8ヒット目で1段ずつ上がった
    （以前は常に最大スタックとしていて、単発の1ヒット目が8.8%高かった）。

    アクティブ: 使うとパッシブを最大スタックにし、20秒間スタック数を2倍とみなす。
    """

    name = "muku_scout"
    display_name = "ムークスカウト"
    rarity = PURPLE
    target_tag = "single"
    RECAST = RECAST_120
    DURATION = 20
    # 発動から1ヒット目まで0.87秒（実測）。1回の発動で20ヒット（実測）で、倍率は等分。
    # ヒットは約0.95秒ごとに2発ずつ（2発目は0.33秒後）、9秒近くかけて出る（5体のかかしの1分間の実測:
    # 1ヒット目から 0/0.40/0.96/1.28/1.92/2.24/2.82/3.21/…/8.57/8.90秒）。最初の組の0.40秒も実測どおり
    HITS = tuple(
        dataclasses.replace(piece, at=measured_at(IMAGINE_CAST_TIME, 0.87 + offset))
        for piece, offset in zip(
            split_hit(Hit(grow(7.6, STEP_DAMAGE), 60, break_value=100), 20),
            (0.0, 0.40) + tuple(
                t for i in range(1, 10) for t in (i * 0.952, i * 0.952 + 0.33)
            ),
        )
    )
    STACKS = 3
    HITS_PER_STACK = 10
    WINDOW = 3
    STACK_DURATION = 5
    # 1スタックあたりの攻撃力アップ（凸ごと。PASSIVE の表ではないので S4 の引き上げも受けない）
    STACK_ATK_UP = grow(0.02, STEP_PASSIVE)

    constant_raw = False

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.ATK_PER_STACK = pick(cls.STACK_ATK_UP, cls.refine)
        cls.ATK_UP = cls.ATK_PER_STACK * cls.STACKS

    def _state(self, battle_state):
        return state_of(battle_state, self.state_key("stacks"), _ScoutStacks)

    def stacks(self, battle_state):
        state = self._state(battle_state)
        return state.stacks if battle_state.time < state.expire else 0

    def modify_raw(self, context):
        battle_state = context.battle_state
        if battle_state is None:
            return
        stacks = self.stacks(battle_state)
        if stacks and self.effect_active(battle_state):
            stacks *= 2
        if stacks:
            add_adaptive_atk_up(context, self.ATK_PER_STACK * stacks)

    def on_use(self, simulator):
        state = self._state(simulator.state)
        state.stacks = self.STACKS
        state.expire = simulator.state.time + self.STACK_DURATION
        state.hits.clear()
        super().on_use(simulator)

    def on_hit(self, context, result, simulator):
        now = simulator.state.time
        state = self._state(simulator.state)
        if now >= state.expire:
            state.stacks = 0
        hits = state.hits
        hits.append(now)
        # 幸運の一撃もゲームの表示では別の1回のダメージ（期待値モードでは確率を積んで数える）
        for _ in range(lucky_events(context, result, simulator, self.state_key("lucky"))):
            hits.append(now)
        while hits and hits[0] < now - self.WINDOW - 1e-9:
            hits.pop(0)
        if len(hits) >= self.HITS_PER_STACK:
            hits.clear()
            state.stacks = min(state.stacks + 1, self.STACKS)
            state.expire = now + self.STACK_DURATION


MukuScout.ATK_PER_STACK = pick(MukuScout.STACK_ATK_UP, MukuScout.refine)
MukuScout.ATK_UP = MukuScout.ATK_PER_STACK * MukuScout.STACKS


class BlueSpineLizard(Imagine):
    name = "blue_spine_lizard"
    display_name = "ブルースパインリザード"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 72, break_value=96),)
    ACTIVE = (("versatility", grow(0.065, STEP_ACTIVE)),)
    PASSIVE = (("versatility_raw", grow(20160, STEP_PASSIVE)),)


class TrickElder(LuckEffectImagine):
    """トリックエルダー。長い詠唱の時間は分からないので0（仮）。パッシブは幸運の一撃で
    光属性の爆発。"""

    name = "trick_elder"
    display_name = "トリックエルダー"
    rarity = PURPLE
    RECAST = RECAST_120
    HITS = (Hit(grow(3.0, STEP_DAMAGE), 30),)
    EXPLOSION = grow(0.12, STEP_PASSIVE)

    def fire_luck_effect(self, simulator):
        self.proc(
            simulator, "explosion", self.value(self.EXPLOSION), luck_effect=True, element="light",
        )

    def effect_active(self, battle_state):
        return False


class EvilHealer(Imagine):
    """悪しき癒し手。パッシブの「5秒ごとに、次のダメージに魔法ダメージを1回追加（会心しない）」。
    回復で増える分・アクティブの回復とその回復量に比例するダメージは、回復のモデルが
    無いので入れていない。"""

    name = "evil_healer"
    display_name = "悪しき癒し手"
    rarity = PURPLE
    RECAST = RECAST_120
    HITS = (Hit(grow(5.25, STEP_DAMAGE), 52, break_value=100),)
    EXTRA = grow(0.45, STEP_PASSIVE)
    INTERVAL = 5.0

    def on_hit(self, context, result, simulator):
        if is_own_proc(context.skill, self):
            return
        if self.ready(context.battle_state, "extra_icd", self.INTERVAL):
            self.proc(simulator, "extra", self.value(self.EXTRA), can_crit=False)

    def effect_active(self, battle_state):
        return False


class CabbageMelancholic(Imagine):
    """甘藍憂鬱者。アクティブの会心/会心ダメージは甘藍マークのランク（1〜3）で変わり、
    パッシブの会心ダメージは10秒ごとに幅の中で変わる。どちらも足すだけの効果なので、
    ランクは3つの平均・パッシブは幅の中央で入れてある（平均としては同じ）。"""

    name = "cabbage_melancholic"
    display_name = "甘藍憂鬱者"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(7.5, STEP_DAMAGE), 74, break_value=100),)
    ACTIVE = (
        ("crit_raw", grow((13440 + 17920 + 22400) / 3, STEP_ACTIVE)),
        ("dmg_crit", grow((0.06 + 0.08 + 0.10) / 3, STEP_ACTIVE)),
    )
    PASSIVE = (("dmg_crit", grow(0.06, STEP_PASSIVE)),)


def random_count(simulator, key):
    """「ランダムに1〜3回」。期待値モードでは平均の2回。"""
    if simulator.accumulate_events:
        return 2
    return simulator.random(key).randint(1, 3)


class CabbageCruel(LuckEffectImagine):
    """甘藍冷酷者。アクティブは稲妻を1〜3本、パッシブは幸運の一撃で1〜3回の火属性の爆発
    （期待値モードでは平均の2回）。"""

    name = "cabbage_cruel"
    display_name = "甘藍冷酷者"
    rarity = PURPLE
    RECAST = RECAST_120
    HITS = (Hit(grow(3.33, STEP_DAMAGE), 33, break_value=33),)
    EXPLOSION = grow(0.05, STEP_PASSIVE)

    def attacks_for(self, simulator):
        return self.attacks * random_count(simulator, self.state_key("lightning"))

    def fire_luck_effect(self, simulator):
        self.proc(
            simulator, "explosion", self.value(self.EXPLOSION), luck_effect=True,
            element="fire", count=random_count(simulator, self.state_key("explosions")),
        )

    def effect_active(self, battle_state):
        return False


class KokuraiCommander(Imagine):
    """黒磊兵団の指揮官。アクティブ中、ダメージを与えると自身の物理防御力に比例する
    物理ダメージを追加（1秒に1回）。パッシブは物理防御力+%（この追加ダメージにだけ効く）。
    倍率の「+シーズンLv×0.5%」のシーズンLvは `SEASON_LEVEL`（未入力で0）。"""

    name = "kokurai_commander"
    display_name = "黒磊兵団の指揮官"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (Hit(grow(5.25, STEP_DAMAGE), 52, break_value=100),)
    PASSIVE = (("defense_up", grow(0.06, STEP_PASSIVE)),)
    RATIO = grow(1.0, STEP_ACTIVE)
    PER_LEVEL = grow(0.005, STEP_ACTIVE)

    def on_hit(self, context, result, simulator):
        if is_own_proc(context.skill, self) or not self.effect_active(context.battle_state):
            return
        if self.ready(context.battle_state, "defense_icd", 1.0):
            ratio = self.value(self.RATIO) + SEASON_LEVEL * self.value(self.PER_LEVEL)
            self.proc(simulator, "defense_strike", ratio, scaling="defense")


class KokuraiVanguardCaptain(Imagine):
    """黒磊兵団の先鋒隊長。

    パッシブ: **自身の与ダメージが最終的に-80%**（`FinalStat.damage_multiplier`。この
    イマジンの回転攻撃は除く——「パッシブの影響は受けない」）。通常攻撃以外のクラススキルを
    使うたびに共鳴スキル（装備しているイマジンすべて。仮）のリキャストを短縮し、剣意を
    1スタック獲得（最大15）。
    アクティブ: 火属性の回転攻撃を 1＋剣意 回。剣意は使うと消費する（仮）。
    「全タイプの属性ボーナスを受ける」は入れていない。
    """

    name = "kokurai_vanguard_captain"
    display_name = "黒磊兵団の先鋒隊長"
    rarity = PURPLE
    RECAST = RECAST_90
    element = "fire"
    HITS = (Hit(grow(6.5, STEP_DAMAGE), 65, break_value=20),)
    REDUCTION = (1, 1, 1, 2.5, 2.5, 4)
    MAX_STACKS = 15
    PENALTY = 0.8

    def _stacks(self, battle_state):
        return counter(battle_state, self.state_key("stacks"))

    def on_cast(self, skill, simulator):
        if not is_pressed_class_skill(skill, include_basic=False):
            return
        for imagine in equipped_imagines(simulator.character):
            self.reduce_recast(simulator, self.value(self.REDUCTION), imagine)
        stacks = self._stacks(simulator.state)
        stacks.value = min(self.MAX_STACKS, stacks.value + 1)

    def attacks_for(self, simulator):
        stacks = self._stacks(simulator.state)
        count = 1 + int(stacks.value)
        stacks.value = 0
        return self.attacks * count

    def passive_final(self, context):
        if context.skill is not self:
            context.final_stat.damage_multiplier *= 1 - self.PENALTY

    def effect_active(self, battle_state):
        return False


class BlacklandFox(Imagine):
    name = "blackland_fox"
    display_name = "ブラックランドフォックス"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    # 1回の発動で2ヒット（S4双炎型の3分間の実測）。押してから1ヒット目まで1.01秒・2ヒット目はその2.05秒後、
    # 値は 7:3（会心でない 91.3k と 39.1k、125.9k と 54.0k）。合計の倍率・固定値をこの比で分ける
    HITS = tuple(
        Hit(tuple(r * share for r in grow(7.5, STEP_DAMAGE)), 74 * share,
            break_value=100 * share, at=measured_at(IMAGINE_CAST_TIME, 1.01 + offset))
        for share, offset in ((0.7, 0.0), (0.3, 2.05))
    )
    ACTIVE = (("mastery_bonus", grow(0.065, STEP_ACTIVE)),)
    PASSIVE = (("mastery_raw", grow(20160, STEP_PASSIVE)),)


class EmeraldHorn(Imagine):
    """エメラルドホーン。2回連続の弾道攻撃（合計の倍率を2つに等分。仮）。

    ファスト+X%は速度の換算より前に足す（`WorkingStat.fast_bonus`）ので、攻撃速度/詠唱速度にも
    届く（ゲームで攻撃速度が 75.08% → 95.88% になるのを確認）。
    """

    name = "emerald_horn"
    display_name = "エメラルドホーン"
    rarity = PURPLE
    RECAST = RECAST_120
    DURATION = 20
    HITS = (
        Hit(grow(7.5 / 2, STEP_DAMAGE_B), 37, break_value=50),
        Hit(grow(7.5 / 2, STEP_DAMAGE_B), 37, break_value=50),
    )
    ACTIVE = (("fast_bonus", grow(0.065, STEP_ACTIVE)),)
    PASSIVE = (("fast_raw", grow(20160, STEP_PASSIVE)),)


PURPLE_IMAGINES = (
    KillerCrabSpider,
    DeepGreenFang,
    CannibalBowl,
    Dogolman,
    ProvidenceEye,
    VoidOgre,
    MightyBoar,
    GoblinGuard,
    GoblinArcher,
    FlameElderGoblin,
    Troll,
    BanditScoutCaptain,
    BanditGuardCaptain,
    MukuWarrior,
    MukuSmasher,
    GreatFang,
    StormGoblinWarrior,
    DarkMistGunnerCaptain,
    DarkMistSwordsmanCaptain,
    GilmyHunter,
    GilmyMage,
    ForestGoblinWarrior,
    MukuScout,
    BlueSpineLizard,
    TrickElder,
    EvilHealer,
    CabbageMelancholic,
    CabbageCruel,
    KokuraiCommander,
    KokuraiVanguardCaptain,
    BlacklandFox,
    EmeraldHorn,
)
