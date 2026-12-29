from dataclasses import dataclass
from enum import Enum

from model.modifier import Modifier


class Execution(Enum):
    """攻撃スキルの実行種類。

    CAST（発動）  : 使用すると発動が始まり、発動時間の経過（＝発動の終了）で攻撃が発生する。
    CHANT（詠唱） : 使用すると詠唱が始まり、詠唱が完了した時点で攻撃が発生する。
    """
    CAST = "cast"
    CHANT = "chant"


class SelfUsePolicy(Enum):
    """詠唱中/発動の継続中に、同じスキルを再び使おうとしたときの挙動。"""
    CANCEL = "cancel"   # 実行中のものを中止する
    BLOCK = "block"     # 使用自体が無視される（実行中のものはそのまま続く）


@dataclass(frozen=True)
class Attack:
    ratio: float
    fixed: float
    delay: float = 0   # 「攻撃発生」から何秒後のHitか（多段ヒットの間隔用）
    # ヒットの位置を**発動時間に対する割合**で書く（発動の開始が0、次のスキルを使えるように
    # なる時点が1.0。1.0を超えれば「次のスキルを使えるようになった後に遅れてヒット」）。
    # 発動時間が攻撃速度で縮めばヒットの時刻も同じ比率で縮む。None なら従来どおり
    # 「発動の終了＋hit_delay＋delay」。1つのスキルの攻撃はどちらかに揃えること。
    at: float | None = None
    # ブレイク値（ゲームの「ブレイク100」）。ブレイクのモデルはまだ無いので値を持つだけで、
    # ダメージ計算には使わない
    break_value: float = 0
    # このヒットだけ当たる敵の数を絞る（None ならスキルの max_targets のまま）。
    # 実例: バーニングラッシュの1ヒット目は主対象だけ
    max_targets: int | None = None


def uses_hit_fractions(skill):
    """そのスキルの攻撃が、ヒットの位置を発動時間の割合（Attack.at）で持つか。"""
    return any(attack.at is not None for attack in skill.attacks)


@dataclass(frozen=True)
class ResourceCost:
    resource: str
    amount: float


class Skill(Modifier):
    execution: Execution = Execution.CAST

    # 発動時間＝**発動が始まってから次のスキルを使えるようになるまで**。攻撃速度で短縮される
    # （fixed_cast_time=True なら短縮されない。究極スキルがこれ）。ヒットの時刻は
    # Attack.at（発動時間に対する割合）で書く——後隙もこの中に含まれる。
    cast_time: float = 0
    chant_time: float = 0       # 詠唱時間
    fixed_cast_time: bool = False   # True なら発動時間が攻撃速度で短縮されない

    recast: float = 0           # リキャスト時間（発動/詠唱が始まった瞬間から計る）
    charge_time: float = 0      # チャージ時間（0 なら recast と同じ値を使う）
    max_charges: int = 1

    use_delay: float = 0        # 使用してから発動/詠唱が始まるまでの遅延
    hit_delay: float = 0        # 攻撃が発生してから命中するまでの遅延

    # 発動の継続
    channel: bool = False
    channel_interval: float = 0             # 継続中に攻撃が発生する間隔（既定は詠唱速度で短縮）
    channel_duration: float | None = None   # None なら中止されるまで継続する
    channel_attacks: tuple[Attack, ...] = ()
    # 継続の最初の攻撃だけに足す遅れ（間隔と同じ速度で縮む）。最初の窓（channel_duration）も同じだけ延びる。
    # 最初のヒットと続きのヒットでモーションが違うスキル用（例: S4 のバーニングラッシュ）。既定0
    channel_first_delay: float = 0
    # True なら継続の間隔を詠唱速度ではなく**攻撃速度**で短縮する。
    # 既定の規則（継続＝詠唱速度）から外れるスキル用のオプトイン（例: BurningRush）。
    channel_uses_attack_speed: bool = False

    self_use: SelfUsePolicy = SelfUsePolicy.CANCEL

    skill_type: str | None = None
    is_melee: bool = False
    attacks: tuple[Attack, ...] = ()
    costs: tuple[ResourceCost, ...] = ()

    # **ダメージを計算せず、この値をそのまま与える**（None なら普通に計算する）。
    # 「発動元のダメージのちょうど半分」のような、倍率ではなく実ダメージで決まる追加発動用。
    # 会心/幸運の判定も行わない（実測で「会心時の追加発動も会心扱いになっていない」）。
    flat_damage: float | None = None

    # ダメージ全体に掛かる係数。期待値モード（Simulator(expected_damage=True)）で
    # 「確率で発動する追加攻撃」を確率で重み付けして確定発動させるために使う
    # （game_data/procs.py の ProcOnHit 参照）。通常は 1.0 のまま。
    damage_weight: float = 1.0

    # 幸運の一撃が発生しうるか。ゲームでは**プレイヤーが押すスキルにしか**幸運の一撃が
    # 出ず、発動効果（フレイムスピン・炎舞エリア・幻夢の断罪）には出ない（3分間の実測で
    # 幸運7回がすべて特殊/クロス/ラーヴァ/クリムゾン）。発動効果のスキルは False にする。
    # 押して出す派生スキル（クリムゾンインパクト）は True のまま。
    can_be_lucky: bool = True
    # ダメージ型のマスタリースキルを「使った」と数えるか（心相晶の固有効果のきっかけ）。`skill_type` が
    # マスタリーでないのに、マスタリーのボタンで出る派生スキル（最後の一撃）だけが True にする
    used_as_mastery: bool = False
    # 召喚物の攻撃か。特殊攻撃のスタック（敵が受ける**自身の**ダメージアップ）が乗らない
    by_summon: bool = False

    # 複数の敵に当たるときの扱い。"single"（単体タグ。主対象100%・2体目以降は 1.9÷体数、下限20%）か
    # "area"（範囲タグ。当たった体数の表で全員が同率に減衰）。ツインストライカーの
    # バフ以外のスキルは単体。"full" は当たった全員に減衰なし（100%）で、実ダメージの決まった
    # 追加発動（flat_damage）も全員に同じ値で当たる（イラプション・幻夢の断罪の追加発動。
    # 5体のかかしの1分間の実測）。max_targets は当たる敵の数の上限（None なら全員。
    # ブレイズスイング・ブレイズアクス・ツインラッシュ・ラースアクスは配置によらず約3体）
    target_tag: str = "single"
    max_targets: int | None = None
    # 当たる敵の番号が決まっている攻撃（`TargetState.hps` の位置。None なら生きている先頭から）。
    # 敵ごとに抽選したイラプションが、抽選した敵に当たるため（`abilities/twin_striker_crimson.trigger_eruptions`）
    target_indices: tuple | None = None
    # 1つの攻撃が敵ごとに別々のヒット（敵ごとに抽選されたイラプションをまとめたもの）。
    # 主対象へのダメージだけを見る効果（炎舞ゲージへの変換）が全員分を数える
    separate_target_hits: bool = False
    # 単体タグの体数ごとの減衰をこのスキルだけ変えるとき（当たった体数 → (100%の体数, 残りの倍率)）。
    # None なら `engine/battle/target.py` の `single_falloff_rate`（実測の式）
    single_target_falloff: dict | None = None

    # 会心の判定。always_crit なら必ず会心（イマジン「ムークウォーリアー」）、can_crit=False なら
    # 会心しない（「悪しき癒し手」の追加ダメージ）。DamageCalculator が判定の前に見る
    always_crit: bool = False
    can_crit: bool = True

    # 攻撃の属性。None ならジョブの属性（Job.element）。イマジンの「氷属性物理ダメージ」
    # 「雷属性の落雷」のように、ジョブと違う属性の攻撃だけ書く。属性攻撃力と属性ボーナスは
    # この属性のもの（火/氷以外は属性攻撃力が無く、ボーナスは FinalStat.<属性>_element_bonus）
    element: str | None = None

    # ダメージの基準。"atk"（既定）は攻撃力、"defense" は自分の防御力（FinalStat.defense）、
    # "hp" は自分の最大HP（FinalStat.hp。防御係数を通らない「固定ダメージ」）、
    # "season_strength" は自分の祈り強度（S4。DamageCalculator._season_strength_damage）。
    # 倍率（Attack.ratio）はこの基準に掛かる
    scaling: str = "atk"

    # 幸運の一撃を契機に出る「幸運効果」の攻撃か（イマジンの流星・矢・燃焼など）。
    # 「幸運効果のダメージ+X%」系の効果がこれを見る
    luck_effect: bool = False

    def attacks_for(self, simulator):
        """この発動で実際に出す攻撃。発動時のゲーム状態で変わるスキル用のフック。

        既定は静的な `attacks`。実例は BlazingSwing（使用のたびに段が進む）。
        """
        return self.attacks

    def hit_is_live(self, simulator, attack):
        """予約済みのヒットが、命中の時点でまだ有効か。偽なら黙って捨てる（AttackEvent）。

        予約の後で取り消されうる発動効果用。既定は常に True。実例は FlameArea
        （新しいエリアが張られると、前のエリアの残りの tick は出ない）。
        """
        return True

    def activation_length(self, simulator, timing):
        """発動（Activity）の長さ＝発動の開始から `on_finish` まで。既定は発動時間（`timing.activation_time`）。

        ヒットの位置（`Attack.at`）は発動時間に対する割合のまま。使用のたびに長さの変わるスキル（ブレイズスイングの段）が
        上書きし、発動中は中止（`cancelable_by`）でまだ出ていないヒットを捨てられる。
        """
        return timing.activation_time

    def cancelable_by(self, simulator, activity, other):
        """発動中（継続なし）に別のスキル `other` を使ったとき、この発動を中止してそちらを出せるか。

        既定は False（発動中は他の操作は禁止）。真なら `SkillUseEvent` は `other` の使用が受理できるときだけ
        この発動を中止し、発動の開始で予約したヒット（`Attack.at`）と発動の終わり（`on_finish`）は出ない。
        使用（`on_use`/`on_cast`）は済んでいるので「使った」ことにはなる。実例は BlazingSwing（通常攻撃キャンセル）。
        """
        return False

    # 発動の継続中も、`cancelable_by` が許すスキルでしか中止できないか（既定は継続中ならどのスキルでも中止できる）。
    # 中止できないスキルをローテーションで押すと、継続が終わるまで待つ。実例は AxeSpiral
    channel_cancel_restricted = False

    def derived_ready(self, simulator):
        """ボタンが派生スキルに変わっていて、押すと代わりに派生スキルが出るか（実例は BurningRush → 最後の一撃）。"""
        return False

    def press_derived(self, simulator):
        """`derived_ready` の間に押されたとき、派生スキルを出して、元のスキルをもう一度押せる時刻を返す。

        `SkillUseEvent` は派生スキルを出した後、その時刻に元のスキルを押し直す（「押す」は出るまで押し続ける操作なので）。
        None を返すと押し直さない（ボタンを1回押す操作。スパイラルブロウ → クリムゾンブロウ）。
        """
        raise NotImplementedError

    def costs_for(self, simulator):
        """この発動で実際に支払うコスト。発動時のゲーム状態で変わるスキル用のフック。

        既定は静的な `costs`。実例は BurningCross（アビリティ「バーニングチャージ」が
        立てたフラグがあれば、次の1回だけ霊火を消費しない）。
        **副作用を持たせないこと**——SkillUseEvent が支払い可否の確認と実際の支払いで
        2回呼ぶため（消し込みは on_use で行う）。
        """
        return self.costs

    def can_use(self, simulator):
        """リキャスト/コスト以外の追加の使用条件。False なら使用は受理されない。

        実例は BurningRush（現在HPが最大HPの50%未満だと発動できない）。
        """
        return True

    def usable_by_waiting(self, simulator):
        """待つだけで `can_use` が真になるか（リキャストは別）。**副作用を持たせないこと**。

        ローテーションの「押す」は、これが偽なら待たずに飛ばす（`rotation_script.skip_reason`）。
        既定は「今使えるか」（使えない理由は待っても解けないとみなす）。時間で解ける使用条件を持つ
        スキル（ラッシュのロック・スタミナ）は上書きする。
        """
        return self.can_use(simulator)

    def on_use(self, simulator):
        """使用が受理された直後（コスト消費/リキャスト開始の直後）に1回だけ呼ばれる"""
        pass

    def on_activate(self, simulator):
        """発動/詠唱が始まった時に呼ばれる"""
        pass

    def on_finish(self, simulator):
        """発動終了/詠唱完了（＝攻撃が発生する瞬間）に呼ばれる"""
        pass

    def on_channel_tick(self, simulator, index):
        """発動の継続中、attackが発生するたびに呼ばれる（index は0始まり）。

        継続の終わり方を制御したい場合は Activity.end_time を直接動かす
        （BurningRush は「支払い済みの期限」としてこれを使っている）。
        """
        pass

    def on_cancel(self, simulator, reason):
        """詠唱/発動の継続が中止された時に呼ばれる"""
        pass

    def on_channel_end(self, simulator):
        """発動の継続が中止されずに終わった時（期限切れ）に呼ばれる"""
        pass
