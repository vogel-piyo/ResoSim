"""炎舞（Twin Striker Crimson）のスキル。

クラスに書いてある倍率・固定値は G6・Lv30 のもの。ランク・レベルは選べる（`skill_grades.GradedSkill`。
クリムゾンインパクト・炎舞エリアはラーヴァインパクトのランク・レベルに従う）。

前半は装備できるスキル、後半はアビリティによって派生・追加発動するスキル。
後半のスキルは装備できないので Job.available_skills には載せない
（載せるとビルダーの候補一覧に現れてしまう）。ただし `name` は
SimulationResult.skill_damage のキーになるので必ず一意に付ける。

未確定の数値には `# 仮` を付けてある。
"""

from dataclasses import replace

from game_data.battle_helpers import count_active, counter, factor_product, state_of
from game_data.skills.skill import Attack, ResourceCost, Skill
from game_data.skills.skill_grades import GradedSkill, derived_class
from game_data.skills.skill_rank_tables import value
from game_data.skills.twin_striker_common import BUFF_SKILL_CAST_TIME, gain_frame_energy
from model.modifier import Modifier


# 時刻の比較用（engine/events/event.py と同じ値）
EPSILON = 1e-9

# 発動時間とヒットの位置の実測は炎魂0（攻撃速度 0.7698）で取っているので、
# 秒数にこれを掛けて攻撃速度で縮む前の基準時間に戻す（SpeedModel: 時間 ÷ (1 + 速度)）。
# 命中の表示を基準にしている（ダメージの表示は0.03〜0.1秒遅れる）。
MEASURED_AT = 1 + 0.7698


def measured(cast, *hits):
    """炎魂0での実測（発動→次のスキルまでの秒、発動→各ヒットの秒）を
    (基準の発動時間, ヒットの位置の割合) に直す。"""
    return cast * MEASURED_AT, tuple(hit / cast for hit in hits)


# ---------------------------------------------------------------------------
# 炎舞エリア
# ---------------------------------------------------------------------------

# 実測（炎魂0・ゲージ100%。ラーヴァインパクトの命中を0秒として
# 0.5625 / 1.6079 / 2.5638 / 3.6004 / 4.5664 秒）:
# **1秒間隔で5回**というのは仕様メモの推測どおりで、最初の1発だけ 0.56秒後に来る。
FLAME_AREA_DURATION = 5
FLAME_AREA_INTERVAL = 1
FLAME_AREA_FIRST_DELAY = 0.5625
FLAME_AREA_TICKS = 5
# 1tickの倍率。ゲーム内の説明どおり「28%物理攻撃力+80」（G6・Lv30）
FLAME_AREA_RATIO = 0.28
FLAME_AREA_FIXED = 80


def _flame_area_attacks(ratio, fixed):
    return tuple(
        Attack(delay=FLAME_AREA_FIRST_DELAY + FLAME_AREA_INTERVAL * i, ratio=ratio, fixed=fixed)
        for i in range(FLAME_AREA_TICKS)
    )


class FlameArea(GradedSkill, Skill):
    """炎舞エリアの追加ダメージ。

    5回の tick を「1回の攻撃発生＋Attack.delay」で表す（Attack.delay は攻撃発生からの
    オフセットなので、1度 trigger_skill すれば1秒間隔で5発が予約される）。
    ダメージはヒット時点のステータスで解決されるので、途中でバフが付いても反映される。
    """

    name = "flame_area"
    can_be_lucky = False     # 発動効果には幸運の一撃が出ない（Skill.can_be_lucky）
    # **マスタースキル扱い**。発生元のラーヴァインパクト／クリムゾンインパクトに
    # 乗る効果が、エリアのダメージにも乗る（下の倍率の話を参照）。
    skill_type = "mastery"
    is_melee = True
    # 倍率はゲーム内の説明どおり 28%+80。エリアのダメージは**発生元スキルの一部として**、
    # ラーヴァ/クリムゾンに向けた効果のうち一部が乗る（因子あり/なしの実測2件から決めた）:
    #   - 乗る: マスタースキル扱い（炎舞［集中］・筋力500・極性X10）、虚蝕2部位（ダメージ+25%）、
    #     クラス因子X8（ラーヴァ/クリムゾンの滅妄+29.16%）
    #   - 乗らない: 墜炎ノ舞・弐式（火属性ボーナス+15%、エリア内で+15%）
    # 因子なしでは弐式を乗せると ×1.247 多すぎ、因子ありでは X8 を乗せないと ×1.28 足りない。
    attacks = _flame_area_attacks(FLAME_AREA_RATIO, FLAME_AREA_FIXED)
    RANK_SOURCE = "lava_impact"

    @classmethod
    def rank_props(cls, grade, level):
        return dict(attacks=_flame_area_attacks(*value("flame_area", grade, level)))

    def hit_is_live(self, simulator, attack):
        # エリアは1つだけで、新しく張られると前のエリアの残りの tick は出ない
        # （5体のかかしの1分間の実測: クリムゾンのエリアの1発目の後にラーヴァで張り直すと、
        # 以後はラーヴァのエリアの5発だけが1秒間隔で続く。8回の張り直しで計41発）
        return getattr(simulator.state, "_current_flame_area", self) is self


class FlameAreaZone(Modifier):
    """炎舞エリアが張られている状態そのもの（ダメージは FlameArea が持つ）。

    「炎舞エリア内では〜」のアビリティ（炎舞エリア・迅速／墜炎ノ舞・弐式／
    炎舞エリア・霊火）が in_flame_area() で参照するための印。
    それらのアビリティはまだ未実装なので、現時点では誰も読んでいない。
    """

    affects_recast_speed = False


def in_flame_area(battle_state):
    """今、炎舞エリアの中にいるか。"""
    return any(
        isinstance(active.modifier, FlameAreaZone)
        for active in battle_state.active_modifiers
    )


def create_flame_area(simulator, source):
    """炎舞エリアを生成する（領域の印＋1秒ごとの追加ダメージ）。"""
    simulator.buff_manager.refresh(FlameAreaZone(), FLAME_AREA_DURATION)
    area = derived_class(simulator.character, FlameArea)()
    simulator.state._current_flame_area = area
    simulator.trigger_skill(area)


def is_own_first_hit(skill, context, first_attacks):
    """この攻撃が、そのスキル自身の1ヒット目か。

    `first_attacks` はそのスキルの「1ヒット目になりうる Attack」の並び
    （`attacks_for` で形態が変わるスキルは形態ごとの先頭を渡す）。値ではなく
    **同一性**で比べる——同じ倍率の Attack が並ぶ多段ヒットでも取り違えないため。

    `on_hit` は装備中の全スキルに全攻撃ぶん呼ばれるので、自分の攻撃かどうかも見る。
    """
    return context.skill is skill and any(context.attack is a for a in first_attacks)


# ---------------------------------------------------------------------------
# 状態の問い合わせ（アビリティ側から使う）
# ---------------------------------------------------------------------------

def ignition_active(battle_state):
    """イグニッションのバフが有効か（アビリティ「炎の契約」「業炎の極意」用）。"""
    return any(
        isinstance(active.modifier, Ignition.Buff)
        for active in battle_state.active_modifiers
    )


def grant_free_burning_cross(battle_state):
    """次のバーニングクロス1回を霊火消費なしにする（アビリティ「バーニングチャージ」）。

    可変状態は Modifier ではなく BattleState の動的属性に持たせる
    （アビリティノードはモジュールレベルのシングルトン）。
    """
    battle_state._crimson_free_burning_cross = True


def has_free_burning_cross(battle_state):
    return getattr(battle_state, "_crimson_free_burning_cross", False)


# ---------------------------------------------------------------------------
# 装備スキル
# ---------------------------------------------------------------------------

# ブレイズアクスのヒット→次の手（後隙）の基準の長さ（`BlazeAxe`）
AXE_RECOVERY = 0.366

# バーニングクロスの1ヒット目→次の手（後隙）の基準の長さ（`BurningCross`）
CROSS_RECOVERY = 0.115

class BlazeAxe(GradedSkill, Skill):
    """ブレイズアクス（炎舞専用・特殊攻撃）

    物理ダメージを与え、霊火を25pt回復する。
    攻撃が命中すると、直ちにHPを自身の最大HPの5%分回復する。

    後隙（ヒット→次の手）の基準の長さは0.366秒（`AXE_RECOVERY`）。S4 のアクス→スイングの実測:
    アクスのヒット→スイング（1段目）のヒットの最小は攻撃速度30.2%で0.553秒・ギア（約46%）で0.482秒・エメラルドホーン（53.6%）で0.473秒。
    後隙もスイングも攻撃速度で縮む。0.366秒で 0.560/0.498/0.474秒になり、S4炎舞3分320紫のアクス→クロス（実測の最小0.900秒）も0.906秒になる。
    以前の実測（攻撃速度76.98%で 0.60−0.32＝0.28秒＝基準0.496秒）では3条件とも約0.1秒長かった。
    """

    # 届く範囲が狭い。当たる数は敵の配置で変わり（かかし5体は約3体・最大4体、密集した実戦では11体まで確認）、
    # 戦闘の条件（`Target.skill_reach`）で変えられる
    max_targets = 3

    name = "blaze_axe"
    skill_type = "special"
    recast = 2
    is_melee = True
    # 使用→ヒットは実測（炎魂0）: 発動→次のスキルまで0.60秒、ヒットは発動の0.32秒後
    _MEASURED_CAST, _MEASURED_HITS = measured(0.60, 0.32)
    _HIT_TIME = _MEASURED_HITS[0] * _MEASURED_CAST   # 使用→ヒットの基準の長さ
    # ヒット→次の手（後隙）の基準の長さは AXE_RECOVERY
    cast_time = _HIT_TIME + AXE_RECOVERY
    # 固定値は炎舞の他のスキルと同じく倍率×2000/7（以前の1400では単発の実測より0.17%低かった）
    attacks = (Attack(at=_HIT_TIME / cast_time, ratio=5.04, fixed=1440),)

    FRAME_ENERGY = 25
    HEAL_RATE = 0.05

    @classmethod
    def rank_props(cls, grade, level):
        ratio, fixed = value("blaze_axe", grade, level)
        return dict(attacks=(replace(cls.attacks[0], ratio=ratio, fixed=fixed),))

    def on_hit(self, context, result, simulator):
        # 装備しているスキルの on_hit は gather_modifiers 経由で「全ての攻撃」に対して
        # 呼ばれるので、自分の攻撃かどうかを必ず確かめる。
        if context.skill is not self:
            return
        hp = simulator.state.resources.get("hp")
        simulator.gain_resource("hp", hp.maximum * self.HEAL_RATE, source=self)
        # 霊火+25 は発動の終わりではなく**ヒットの時点**で入る（HPの回復と同じ）。S4炎舞3分320紫の実測で、134.41秒に押したアクスは
        # 134.84秒に当たり（HPの回復の記録も同じ時刻）、イグニッション（134.92秒に消えた）の霊火2倍を受けて次のクロス（135.83秒）を霊火で払えている。
        # 発動の終わり（ヒットの0.28秒後）に入れると2倍が切れた後になり、計算はそのクロスが毎回霊火不足で出なかった
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)


# ヴォルテクスインパクト。発動時間（発動→次のスキルを使えるまで）は 3.05秒で、
# 4ヒットの位置はその割合。実測（発動→1ヒット目1.09秒、2〜4ヒット目は1ヒット目から
# 1.2632/1.3568/1.4809秒＝炎魂0と炎魂5の平均、最後のヒット→次のスキルまで0.48秒）を
# 割合に直したもの。合計が倍率1400%+4000で、配分は 25/20/20/35%。
VORTEX_IMPACT_CAST_TIME = 1.09 + 1.4809 + 0.48
VORTEX_IMPACT_HITS = tuple(
    ((1.09 + offset) / VORTEX_IMPACT_CAST_TIME, share)
    for offset, share in ((0.0, 0.25), (1.2632, 0.20), (1.3568, 0.20), (1.4809, 0.35))
)


def _vortex_attacks(ratio, fixed):
    return tuple(Attack(at=at, ratio=ratio * share, fixed=fixed * share) for at, share in VORTEX_IMPACT_HITS)


class VortexImpact(GradedSkill, Skill):
    """ヴォルテクスインパクト（究極スキル）

    物理ダメージを与える。「奮迅」効果を獲得し、霊火を直ちに全回復する。
    有効中はマスタースキルのリキャスト加速+10%。

    **4ヒット**で、合計が仕様の倍率1400%+4000、配分は 25% / 20% / 20% / 35%（実測。
    1発として計算した合計とは 0.2% しか違わない）。発動時間（発動→次のスキルを使えるまで）
    3.05秒の中に4ヒットが入る（位置は VORTEX_IMPACT_HITS の割合）。究極スキルなので攻撃速度で
    縮まない（fixed_cast_time）。2〜4ヒット目の時刻は炎魂0と炎魂5で最大0.13秒ずれていたので
    平均を置いた。
    """

    name = "vortex_impact"
    skill_type = "ultimate"
    recast = 60
    duration = 10       # 「奮迅」の持続時間
    is_melee = True
    cast_time = VORTEX_IMPACT_CAST_TIME
    fixed_cast_time = True
    attacks = _vortex_attacks(14.00, 4000)

    RECAST_SPEED = 0.10     # ランクで変わらない

    @classmethod
    def rank_props(cls, grade, level):
        return dict(attacks=_vortex_attacks(*value("vortex_impact", grade, level)))

    class Buff(Modifier):
        """「奮迅」。有効中はマスタースキルのリキャスト加速+10%。

        FinalStat.recast_speed は RecastManager が毎時刻引くので、
        進行中のリキャストにも遡って効く。
        """

        def modify_active_final(self, context):
            if context.skill.skill_type == "mastery":
                context.final_stat.recast_speed += VortexImpact.RECAST_SPEED

    def on_use(self, simulator):
        simulator.buff_manager.add(self.Buff(), self.duration)
        # 「霊火を直ちに全回復」。上限まで満たすだけなので、生成量の増加率は掛けない。
        energy = simulator.state.resources.get("frame_energy")
        simulator.gain_resource("frame_energy", energy.maximum, source=self)


class BurningRush(GradedSkill, Skill):
    """バーニングラッシュ（マスタースキル）

    発動が継続され、霊火を50pt、または最大HPの15%を消費し物理ダメージを与える（炎舞ゲージは払わない）。
    優先度は霊火、HPの順。現在HPが50%未満だった場合は発動できない。
    霊火は50以上あるときだけ払えるが、**実際に減る量は 50 ÷ (1 + 共通の攻撃速度)**
    （実測。`_pay`）。台湾版の表示の「50點炎魂」はこのシミュレーターの霊火（`frame_energy`）とした（仮）。

    間隔は S4 の実測に合わせた:

    - **1ヒット目→2ヒット目は続きの間隔より長い**（最初のヒットと続きのヒットでモーションが違う）:
      基準の間隔＋0.13 秒（`channel_first_delay`）。S4炎舞3分320紫の実測の 1ヒット目→2ヒット目は 0.23〜0.35秒（基準に直して中央0.52秒）
    - **続きの間隔の基準は0.397秒**で、0.397÷(1＋ラッシュの攻撃速度)（炎魂1つ6.25%・炎舞加速+20%を足した攻撃速度）。
      かかし1体に押し続けた実測で、ラッシュの攻撃速度が 0.61〜1.77 と変わっても、間隔×(1＋攻撃速度) は ±0.1% でそろう（式の形は合っている）。
      ただし基準の値は測定ごとに 0.391〜0.402 と動き（S4炎舞3分320紫 0.391・S4炎舞3分5体 0.397・S4炎舞3分320金 0.397）、
      動く理由は分かっていない。0.397 はその中ほど。支払いは同じく2ヒットぶん（基準の間隔の2倍）
    - **払いは2ヒット目から**（1ヒット目は払わない）: 発動がただで買う最初の窓は1ヒット目だけで、
      2・4・6…ヒット目で払い、1回の払いが2ヒットを買う（`on_channel_tick`）。S4炎舞3分5体の録画の霊火で、
      20秒のラッシュが 85 → 60 → 31（1回目の払い25はヘヴンスカイの効果中＝2ヒット目、2回目の29は消えた後）。
      3ヒット目からとすると、2回ともヘヴンスカイが消えた後になり 85 → 22 で、次のクロスが霊火不足になっていた

    以下はそれより前（S3）の実測から決めたことで、今も同じとしている。

    **時間で切れる上限は無い**。1回の支払いが PAYMENT_INTERVAL ぶんの継続を買い、
    次のぶんを払えなくなった時点で（買ってある分を使い切ってから）終わる。
    支払いの間隔（0.8秒）はダメージの間隔（0.4秒）と**同じ攻撃速度で縮む**ので、
    1回の支払いはいつでも**ちょうど2ヒット**を買う。攻撃速度が上がると単位時間あたりの
    ダメージは増えるが、同じリソースで出せるヒット数は変わらない。

    100フレーム/秒で録った実測（炎魂0、ラッシュの攻撃速度 0.9522）:

    - 発動から1ヒット目まで5フレーム（cast_time 0.1 ÷ 1.9522 = 0.0512）。
      炎魂5（攻撃速度 1.3272）では4フレームに縮み、速度で縮むことも確かめられている
    - 1ヒット目は約0.05秒で出るが、開始から 0.234÷(1＋攻撃速度) 秒より前に別のスキルを
      出すと消える（`HIT_KEEP_TIME`。炎魂0で0.12秒・炎魂5で0.10秒）

    これは Activity.end_time を「支払い済みの期限」として使うことで表している
    （engine 側に専用の仕組みは要らない）。HP の回復が無ければ HP が尽きて止まる。
    逆に言うと、**回復が1回の支払い（最大HPの15%）を上回るビルドでは継続が
    終わらない**。

    発動の継続中に再度使用するか、別スキルを発動すると継続が終わる挙動は、
    既定の SelfUsePolicy.CANCEL と SkillUseEvent._resolve_activity が既に持っている。

    **リキャストは使用した時点ではなく、継続が終わった時点から入る**（ゲームの仕様）。
    再度使用・別スキルの発動で中止したときも、払えなくなって自然に終わったときも、
    **縮まないラグ0.535秒＋攻撃速度で縮む1秒**はラッシュを使えない（`END_LOCKOUT_LAG` +
    `END_LOCKOUT`）。ゲームのロック表示は1.0秒から始まるが、中断からロックの開始まで・ロックの
    終わりから発動までにラグがある。実測（共通の攻撃速度71.55%、他のスキルで中断してから
    再び使えるまで）: 炎魂0で1.04〜1.08秒、炎魂5で0.98秒。1÷(1＋ラッシュの攻撃速度)を引くと
    0.538/0.531秒でそろう（ラグも縮むとすると合わない）。縮める攻撃速度はラッシュ自身のもの
    （炎魂・炎舞加速のスキル種別ごとの分を含む）。リキャスト速度ではないので
    `RecastManager` は通さず、明ける時刻を `BattleState` に持って `can_use` で見る。
    """

    name = "burning_rush"
    skill_type = "mastery"
    recast = 0
    END_LOCKOUT = 1.0
    END_LOCKOUT_LAG = 0.535
    _LOCKED_UNTIL = "_burning_rush_locked_until"
    # 開始からこの時間（基準時間。ラッシュ自身の攻撃速度で縮む）が経つ前に別のスキルを出すと、
    # 1ヒット目（cast_time の後に出る）が消える（実測: 炎魂0で0.12秒・炎魂5で0.10秒。
    # 実測時のラッシュの攻撃速度 0.9522/1.3272 で割り戻すと 0.234/0.233）。早く出して
    # ヒットを消す得は無いので、次の手はこの時間まで待たせる（on_use）
    HIT_KEEP_TIME = 0.234
    is_melee = True
    # 発動から1ヒット目までの5フレーム。攻撃速度で縮むので use_delay/hit_delay ではなく
    # 発動時間として持つ（TimingCalculator が攻撃速度を掛ける唯一の枠）。
    cast_time = 0.1

    channel = True
    channel_interval = 0.397    # 続きのダメージの間隔（実測）
    channel_first_delay = 0.13  # 1ヒット目→2ヒット目に足す長さ（実測）
    # **例外**: 継続の間隔を詠唱速度ではなく攻撃速度で短縮する。engine の既定規則は
    # 「継続＝詠唱速度」だが、このスキルは発動時間0の発動（CHANT ではない）なので
    # 詠唱速度が意味を持たない。アビリティ「炎舞加速」（バーニングラッシュの
    # 攻撃速度+20%）もこのフラグがあって初めて間隔に効く。
    channel_uses_attack_speed = True

    # 1回の支払いが買う継続時間（2ヒットぶん）。
    # channel_duration は「時間で切れる上限」ではなく、発動がただで買う最初の窓（1ヒット目だけ）。
    # どちらも TimingCalculator が攻撃速度で縮める。
    PAYMENT_INTERVAL = 2 * channel_interval
    channel_duration = channel_interval

    # 発動の1ヒット目は主対象にだけ当たり、継続のヒットは5体全部に当たる（5体のかかしの実測）
    attacks = (Attack(delay=0, ratio=2.10, fixed=600, max_targets=1),)
    channel_attacks = (Attack(delay=0, ratio=2.10, fixed=600),)

    FRAME_ENERGY_COST = 50
    COST_RATE = 0.15     # HPで払うときの最大HPに対する割合
    HP_GATE = 0.5

    @classmethod
    def rank_props(cls, grade, level):
        ratio, fixed = value("burning_rush", grade, level)
        return dict(
            attacks=(replace(cls.attacks[0], ratio=ratio, fixed=fixed),),
            channel_attacks=(replace(cls.channel_attacks[0], ratio=ratio, fixed=fixed),),
        )

    def on_use(self, simulator):
        # 1ヒット目が確定するまで次の手を出さない（ローテーションは busy_until を見て待つ）。
        # 継続そのものは busy_until を見ないので、押しっぱなしのラッシュには影響しない
        state = simulator.state
        keep = simulator.timing.by_attack_speed(simulator, self, self.HIT_KEEP_TIME)
        state.busy_until = max(state.busy_until, state.time + keep)

    def derived_ready(self, simulator):
        # 最後の一撃へ派生している間は、ラッシュのボタンで最後の一撃が出る
        from game_data.abilities.twin_striker_crimson import final_strike_ready
        return final_strike_ready(simulator.state)

    def press_derived(self, simulator):
        """最後の一撃を出し、ラッシュを押せるようになる時刻（発動の終わりとロックの遅い方）を返す。"""
        from game_data.abilities.twin_striker_crimson import use_final_strike
        use_final_strike(simulator)
        state = simulator.state
        return max(state.busy_until, getattr(state, self._LOCKED_UNTIL, float("-inf")))

    def can_use(self, simulator):
        state = simulator.state
        if self.derived_ready(simulator):
            return True     # ロックの間・HPが足りなくても最後の一撃は押せる
        if state.time < getattr(state, self._LOCKED_UNTIL, float("-inf")) - EPSILON:
            return False
        hp = state.resources.get("hp")
        return hp.current >= hp.maximum * self.HP_GATE

    def usable_by_waiting(self, simulator):
        # ロックは待てば明ける。HPが足りないのは待っても解けない
        if self.derived_ready(simulator):
            return True
        hp = simulator.state.resources.get("hp")
        return hp.current >= hp.maximum * self.HP_GATE

    def on_cancel(self, simulator, reason):
        self._lock(simulator)

    def on_channel_end(self, simulator):
        self._lock(simulator)

    def _lock(self, simulator):
        # 継続が終わった時点から、縮まないラグ＋攻撃速度で縮む END_LOCKOUT 秒は使えない
        state = simulator.state
        setattr(state, self._LOCKED_UNTIL, state.time + self.lockout(simulator))

    def lockout(self, simulator):
        """継続が終わってから再び使えるまでの実時間（今のステータスで）。"""
        return self.END_LOCKOUT_LAG + simulator.timing.by_attack_speed(
            simulator, self, self.END_LOCKOUT,
        )

    # 発動そのものは支払わない（engine が張る最初の窓 channel_duration がそのまま
    # 「ただで貰える1ヒットぶん」になる）。

    def on_channel_tick(self, simulator, index):
        # 次のダメージまで期限が届くように払う。払えなければ延ばさないので、
        # 買ってある期限が切れた時点で ChannelTickEvent が継続を終了する。1回の払いが買うのは2ヒット。
        #
        # ChannelTickEvent が同じ時刻・同じ状態で組んだ SkillTiming を使う（Activity.tick_timing）
        state = simulator.state
        activity = state.activity
        timing = activity.current_tick_timing(state.time) if activity is not None else None
        if timing is None:
            timing = simulator.timing.for_skill(simulator, self)
        self._fund(
            simulator,
            simulator.state.time + timing.channel_interval,
            timing.channel_interval * (self.PAYMENT_INTERVAL / self.channel_interval),
            stat=timing.final_stat,
        )

    def _fund(self, simulator, horizon, payment, stat=None):
        """horizon の時刻まで継続を賄えるように支払う。

        `payment` は1回の支払いが買う時間（＝攻撃速度で縮んだ後の PAYMENT_INTERVAL）。
        `stat` は今の状態で組んだこのスキルのステータス（あれば最初の支払いで使う。払うと
        状態が変わるので、2回目からは組み直す）。
        """
        activity = simulator.state.activity
        if activity is None or activity.end_time is None:
            return
        while activity.end_time < horizon - EPSILON:
            if not self._pay(simulator, stat):
                return
            stat = None
            activity.end_time += payment

    def _pay(self, simulator, stat=None):
        """霊火 → HP の順に1回ぶん払う。払えなければ False。

        `stat` は今の状態で組んだこのスキルのステータス（無ければ組む）。
        """
        state = simulator.state
        energy = state.resources.get("frame_energy")
        hp = state.resources.get("hp")
        # 霊火は50以上あるときだけ払えるが、実際に減るのは 50 ÷ (1 + 攻撃速度)。
        # 攻撃速度はスキル種別に依らない共通のもの（general_attack_speed）。実測で確認。
        # ラッシュだけの挙動で、クロスの霊火50はそのまま減る。
        if energy.current >= self.FRAME_ENERGY_COST:
            if stat is None:
                stat = simulator.final_stat(self)
            simulator.spend_resource(
                "frame_energy",
                self.FRAME_ENERGY_COST / (1 + stat.general_attack_speed),
                source=self,
            )
        elif hp.current >= hp.maximum * self.HP_GATE:
            # HPで払えるのはHPが50%以上のときだけ（発動の条件と同じ。ゲームの仕様）
            simulator.spend_resource("hp", hp.maximum * self.COST_RATE, source=self)
        else:
            return False
        return True


class LifestealBuff(Modifier):
    """HP吸収。有効な間、与えたダメージの一定割合をHPへ還元する。"""

    affects_recast_speed = False

    def __init__(self, rate):
        self.rate = rate

    def on_hit(self, context, result, simulator):
        simulator.gain_resource("hp", result.damage * self.rate, source=self)


class LavaImpact(GradedSkill, Skill):
    """ラーヴァインパクト（マスタースキル）

    物理ダメージを与える。霊火を15pt回復する。
    5秒間炎舞エリアを生成し、物理ダメージを追加する。
    """

    name = "lava_impact"
    skill_type = "mastery"
    recast = 10
    is_melee = True
    # 実測（炎魂0）: 発動→次のスキルまで0.73秒、ヒットは発動の0.38秒後
    cast_time, _HITS = measured(0.73, 0.38)
    attacks = (Attack(at=_HITS[0], ratio=6.72, fixed=1920),)

    FRAME_ENERGY = 15

    @classmethod
    def rank_props(cls, grade, level):
        ratio, fixed = value("lava_impact", grade, level)
        return dict(attacks=(replace(cls.attacks[0], ratio=ratio, fixed=fixed),))

    def can_use(self, simulator):
        """クリムゾンインパクトへ派生している間は使えない（ボタンがクリムゾンインパクトに変わる。ゲーム内で確認）。

        派生はアビリティ「墜炎ノ舞・初式」を取っているときだけ起きる。
        """
        from game_data.abilities.twin_striker_crimson import crimson_impact_ready
        return not crimson_impact_ready(simulator.state)

    def on_finish(self, simulator):
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)

    def on_hit(self, context, result, simulator):
        # 炎舞エリアは自分の命中の後に張る（自分の攻撃はエリアの外。is_own_first_hit）
        if is_own_first_hit(self, context, self.attacks[:1]):
            create_flame_area(simulator, self)


class BurningCross(GradedSkill, Skill):
    """バーニングクロス（マスタースキル）

    霊火を50pt消費し、物理ダメージを与える。ダメージを与えると100%HPに変換し、
    12秒間自身が50%のHP吸収を獲得する。

    1回の発動で**独立した2ヒット**（会心の判定もヒットごと）。倍率840%・固定値2400を
    2等分している（等分は仮。単発の実測値の1ヒット目と一致する）。2ヒット目は1ヒット目より
    後に解決される（同時刻のイベントは投入順）ので、1ヒット目で減った対象のHPを見る
    ——幻夢2部位の「対象の失ったHPに応じて」が2ヒット目にだけ強く乗るのはこのため。

    チャージは**素で1つ**で、アビリティ「クロスラッシュ」の+1で2つになる（実測: クロスラッシュを
    取ったビルドで満タンが2つ。以前は素を2つにしていて、3分間の終盤にチャージ切れの待ちが
    出なかった）。連続して使えない時間は実測で0.5秒（ファスト47.91%）だが、発動時間（約0.6秒）より
    短いので経過には効かない。チャージの回復は実測9.71秒で、怒炎狂鋭・二の加速
    （12÷(1+0.5×ファスト)＝9.68秒）と合う。

    1ヒット目から次の手まで（後隙）の基準の長さは0.115秒（`CROSS_RECOVERY`）。S4炎舞3分320紫の実測
    （攻撃速度は主に30.7%、ギアの間は約47%）: クロスの1ヒット目→2ヒット目は中央0.081秒（0.04〜0.17秒）、
    1ヒット目→次のラッシュの1ヒット目は中央0.16秒（0.12〜0.18秒）。0.115秒で2ヒット目が0.088秒後、
    ラッシュの1ヒット目が約0.15秒後になる（0.10〜0.13秒のどれでもこの測定の結果は同じ）。以前の長さ（0.230秒）では
    ラッシュの1ヒット目が約0.24秒後になっていた。後隙が攻撃速度で縮むのかは見分けられていない（アクスに合わせて縮むとした）。
    """

    name = "burning_cross"
    skill_type = "mastery"
    recast = 0.5
    max_charges = 1
    charge_time = 12
    is_melee = True
    # 当たる敵の数の上限なし（5体まで全員）。基本は5体に当たるものとする（S4炎舞3分5体の実測は5体）。
    # S3 の1分間の測定の5体のかかしの配置では毎回4体だったが、配置のモデルは持たない
    max_targets = None
    # 減り方は標準の式（`target.single_falloff_rate`）。1分間の測定の4体のヒットも、残りの敵は会心でも会心でなくても
    # 主対象の約47%だった（以前「会心でないときは39%」としていたのは、会心でない主対象を残りの敵と読み違えていた）
    # 使用→1ヒット目は実測（炎魂0）: 発動→次のスキルまで0.73秒、ヒットは発動の0.60秒後と0.73秒後。
    # 1ヒット目→次の手（後隙）の基準の長さは CROSS_RECOVERY で、2ヒット目は発動時間の終わり
    _MEASURED_CAST, _MEASURED_HITS = measured(0.73, 0.60, 0.73)
    _HIT_TIME = _MEASURED_HITS[0] * _MEASURED_CAST   # 使用→1ヒット目の基準の長さ
    cast_time = _HIT_TIME + CROSS_RECOVERY
    attacks = (
        Attack(at=_HIT_TIME / cast_time, ratio=4.20, fixed=1200),
        Attack(at=1.0, ratio=4.20, fixed=1200),
    )

    FRAME_ENERGY_COST = 50
    costs = (ResourceCost(resource="frame_energy", amount=FRAME_ENERGY_COST),)

    HP_CONVERSION = 1.0
    LIFESTEAL = 0.5
    LIFESTEAL_DURATION = 12

    @classmethod
    def rank_props(cls, grade, level):
        ratio, fixed = value("burning_cross", grade, level)
        return dict(attacks=tuple(replace(a, ratio=ratio / 2, fixed=fixed / 2) for a in cls.attacks))

    def costs_for(self, simulator):
        # アビリティ「バーニングチャージ」が立てたフラグがあれば、この1回は霊火を消費しない。
        # 副作用は持たせない（SkillUseEvent が可否確認と支払いで2回呼ぶ）ので、
        # フラグの消し込みは on_use で行う。
        if has_free_burning_cross(simulator.state):
            return ()
        return self.costs

    def on_use(self, simulator):
        simulator.state._crimson_free_burning_cross = False

    def on_hit(self, context, result, simulator):
        if context.skill is not self:
            return
        # 与ダメージのHP変換はヒットごと（＝発動全体の与ダメージの100%）
        simulator.gain_resource(
            "hp", result.damage * self.HP_CONVERSION, source=self
        )
        # HP吸収は1回の発動につき1つ。ヒットごとに積むと2ヒットで吸収率が倍になる。
        if is_own_first_hit(self, context, self.attacks[:1]):
            # 重ならない（効果時間の更新）。12秒の間にクロスを重ねても吸収率は倍にならない
            simulator.buff_manager.refresh(
                LifestealBuff(self.LIFESTEAL), self.LIFESTEAL_DURATION
            )


class Ignition(GradedSkill, Skill):
    """イグニッション（マスタースキル）

    一定時間、生成される霊火+100%。かつ、自身の会心がアップする。

    発動時間は攻撃速度で縮む（実測: 攻撃速度76.78%で0.38秒・22.49%で0.5秒。
    `BUFF_SKILL_CAST_TIME`。バーニングギアと同じ）。

    バフは使用の時点ではなく、**発動の終わりの0.70秒後**に付く（S4炎舞3分320紫の実測: バフ（Endless Hellfire）は
    業炎の極意（Infernal Combo (Ultimate Hellfire)）の 0.683〜0.740秒後・平均0.70秒に付いた。業炎の極意は発動の終わりとみた——
    始まりとすると直後に押したブレイズアクスのヒットが0.4秒ほど遅れる）。効果時間は発動の終わりから数える。
    **霊火2倍だけは発動の終わり（業炎の極意）から付く**（録画で確認: イグニッションの直後のアクスは、Endless Hellfire が付く前に
    当たっても霊火+50）。発動の終わりからバフが付くまでの0.70秒は、霊火2倍だけの短いバフ（`FrameEnergyLead`）で埋める。
    """

    name = "ignition"
    duration = 15
    recast = 45
    skill_type = "mastery"
    cast_time = BUFF_SKILL_CAST_TIME

    FRAME_ENERGY_UP = 1.0
    BUFF_DELAY = 0.70
    CRIT = 0.196
    CRIT_RAW = 1040

    @classmethod
    def rank_props(cls, grade, level):
        crit, crit_raw = value("ignition", grade, level)
        return dict(CRIT=crit, CRIT_RAW=crit_raw)

    class Buff(Modifier):
        def __init__(self, ignition=None):
            ignition = ignition if ignition is not None else Ignition
            self.crit = ignition.CRIT
            self.crit_raw = ignition.CRIT_RAW

        def modify_active_raw(self, context):
            context.working_stat.crit_raw += self.crit_raw
            context.working_stat.frame_energy_up += Ignition.FRAME_ENERGY_UP

        def modify_active_final(self, context):
            context.final_stat.crit += self.crit

    class FrameEnergyLead(Modifier):
        """発動の終わりからバフが付くまでの霊火2倍（業炎の極意が付いた時点から霊火は2倍になる）。"""

        def modify_active_raw(self, context):
            context.working_stat.frame_energy_up += Ignition.FRAME_ENERGY_UP

    @staticmethod
    def _notify_equipment(simulator, hook_name):
        # 関数の中で import する（job_passives との循環を避ける）
        from game_data.job_passives.twin_striker_crimson import notify_equipment
        notify_equipment(simulator, hook_name)

    def on_use(self, simulator):
        self._notify_equipment(simulator, "on_ignition_use")

    def on_finish(self, simulator):
        # 前のバフがまだ付いていれば霊火はもう2倍なので、重ねない
        if not count_active(simulator.state, self.Buff):
            simulator.buff_manager.refresh(self.FrameEnergyLead(), self.BUFF_DELAY)

        def apply(simulator):
            # 重ならない（効果時間の更新）。火焔奥義の短縮でリキャストが効果時間より先に
            # 明けるので、add だと前のバフが残ったまま2重に乗る。
            # 効果時間は発動の終わりから数える（付くのは BUFF_DELAY 秒後でも、消えるのは発動の終わり＋効果時間＋延長）。
            # 320紫 の記録では Endless Hellfire の効果時間（DurationMs 17000〜18500）が業炎の極意（発動の終わり）から消えるまでと一致し、
            # バフの付いた時刻からでは0.4〜0.7秒短い。5体 の記録（発動の終わりに付き 19.5秒）でも同じ
            simulator.buff_manager.refresh(self.Buff(self), self.duration - self.BUFF_DELAY)
            self._notify_equipment(simulator, "on_ignition_buff")
            return False   # 1回だけ
        simulator.schedule_periodic(self.BUFF_DELAY, apply, delay=self.BUFF_DELAY)


# ---------------------------------------------------------------------------
# アビリティによって派生・追加発動するスキル
#
# どれもリキャストを持たず、派生元のスキルを使ったときに Simulator.trigger_skill
# （＝SkillUseEvent(free=True)：リキャスト・コスト・実行中の占有をすべて迂回）で
# 撃たれる。派生元のリキャストはそのまま進み続ける。
# 発動条件は game_data/abilities/twin_striker_crimson.py 側にある。
# ---------------------------------------------------------------------------

# クリムゾンインパクトの連撃形態（アビリティ「クリムゾンインパクト［連撃］」）。
# 3連撃で、1ヒットあたりの倍率は単発時と同じ（アビリティの効果文にも倍率の変更は無い）。
#
# **段ごとに攻撃モーションが違うので間隔も違う**。実測（炎魂0、命中の表示を基準）は
# 発動→次のスキルまで1.80秒、ヒットは発動の0.72/1.06/1.65秒後。
CRIMSON_IMPACT_CAST_TIME, CRIMSON_IMPACT_HIT_FRACTIONS = measured(1.80, 0.72, 1.06, 1.65)
CRIMSON_IMPACT_HITS = len(CRIMSON_IMPACT_HIT_FRACTIONS)
CRIMSON_IMPACT_RATIO = 13.44
CRIMSON_IMPACT_FIXED = 3840


def _crimson_impact_combo(ratio, fixed):
    return tuple(Attack(at=at, ratio=ratio, fixed=fixed) for at in CRIMSON_IMPACT_HIT_FRACTIONS)


CRIMSON_IMPACT_COMBO_ATTACKS = _crimson_impact_combo(CRIMSON_IMPACT_RATIO, CRIMSON_IMPACT_FIXED)


class CrimsonImpact(GradedSkill, Skill):
    """クリムゾンインパクト（アビリティ「墜炎ノ舞・初式」による派生）

    物理ダメージを与え、霊火を15pt回復し、炎舞エリアを生成する。

    **倍率は 1344%＋固定値3840＝ラーヴァインパクト（G6: 672%＋1920）のちょうど2倍**
    で、ランク・レベルもラーヴァに従う（ゲーム内の説明は「攻撃力の1200%（威力はラーヴァインパクトのレベル/ランクアップに応じてアップ）」）。
    炎舞のスキルは固定値がどれも倍率×2000/7 になっている（ラッシュ600・クロス1200・
    ラーヴァ1920・ヴォルテクス4000・エリア80）。以前は固定値0の 1428% で、通常のヒットは
    合うが会心だけ実測より0.35%高かった（固定値には会心時の防御無視の上乗せが効かないので、
    倍率と固定値の配分が違うと会心と通常の比がずれる）。この形で単発の実測8件がすべて
    1.0003（同じ時期に測ったラーヴァと同じ水準）にそろう。

    以前は因子なしとして 2000% を当てていたが、同じ時期に測ったラーヴァインパクトが
    **因子ありでしか合わない**（5件すべて 1.0003〜1.0004）ことが分かったので改めた。
    ラーヴァ自身は G6 = 672% のまま据え置きでよい。

    発動時間（発動→次のスキルまで）は炎魂0で1.80秒、ヒットはその割合の位置
    （CRIMSON_IMPACT_HIT_FRACTIONS）。マスタースキルの攻撃速度で縮む——以前ダメージの表示で
    測った「発動→1ヒット目」が炎魂0で0.83秒・炎魂5で0.65秒と速度どおり縮んでいたのと整合する。
    派生スキルなので占有機構は迂回して撃ち、次の操作を待たせるのは `use_crimson_impact` が
    発動時間ぶん busy_until を伸ばして行う。

    アビリティ「クリムゾンインパクト［連撃］」を取っていると**3連撃のコンボ形態**になる。
    1ヒットあたりの倍率は据え置きで、ヒット数と段ごとの間隔だけが変わる。
    「炎舞ゲージ1%につきダメージ+1%」の方はアビリティ側が持つ。
    """

    name = "crimson_impact"
    skill_type = "mastery"
    is_melee = True
    cast_time = CRIMSON_IMPACT_CAST_TIME
    attacks = (
        Attack(at=CRIMSON_IMPACT_HIT_FRACTIONS[0], ratio=CRIMSON_IMPACT_RATIO,
               fixed=CRIMSON_IMPACT_FIXED),
    )

    FRAME_ENERGY = 15

    COMBO_ATTACKS = CRIMSON_IMPACT_COMBO_ATTACKS
    RANK_SOURCE = "lava_impact"

    @classmethod
    def rank_props(cls, grade, level):
        # ラーヴァインパクトの2倍
        ratio, fixed = value("lava_impact", grade, level)
        combo = _crimson_impact_combo(2 * ratio, 2 * fixed)
        return dict(COMBO_ATTACKS=combo, attacks=(replace(cls.attacks[0], ratio=2 * ratio, fixed=2 * fixed),))

    def attacks_for(self, simulator):
        # 連撃化はアビリティの有無で決まるので、静的な attacks ではなくここで選ぶ。
        # import はアビリティ→スキルの向きに揃えるため関数内で行う（循環参照の回避）。
        from game_data.abilities.twin_striker_crimson import CrimsonImpactCombo

        abilities = simulator.character.abilities or ()
        if any(isinstance(a, CrimsonImpactCombo) for a in abilities):
            return self.COMBO_ATTACKS
        return self.attacks

    def on_finish(self, simulator):
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)

    def on_hit(self, context, result, simulator):
        # 炎舞エリアは1ヒット目の後に張る（連撃形態なら2・3ヒット目はエリアの中）
        if is_own_first_hit(
            self, context, (self.attacks[0], self.COMBO_ATTACKS[0])
        ):
            create_flame_area(simulator, self)


class FinalStrike(Skill):
    """最後の一撃（アビリティ「炎舞一閃」でラッシュのボタンが派生したもの）

    倍率500%・固定値なし。`crits`（直前の1回のラッシュの会心の数）1回につき最終ダメージ+3%（最大+100%）。
    会心の数は発動側（`abilities.twin_striker_crimson.use_final_strike`）が渡す。

    S4炎舞の極320・3分間の実測の20回から:
    - 会心の数は前の最後の一撃からの累計ではなく、**直前の1回のラッシュ**の分（炎舞連撃と同じ数え方）
    - クロスラッシュの「バーニングラッシュのダメージ+50%」は乗る
    - マスタリースキルに乗る効果（心相晶の特化の矢の最終ダメージ・筋力の+5%）と、特異点X4 の
      「バーニングラッシュの祈願ダメージ+20%」は乗らない
    - それでも心相晶の固有効果（夢幻の矢）は最後の一撃の使用で発動する（`used_as_mastery`）
    - 発動時間と命中の位置は、押した時点→命中（約0.33秒）と命中→次の手から逆算した基準の長さ
    """

    name = "final_strike"
    skill_type = None
    used_as_mastery = True
    is_melee = True
    cast_time = 1.0
    attacks = (Attack(at=0.58, ratio=5.00, fixed=0),)

    FINAL_DMG_PER_CRIT = 0.03
    FINAL_DMG_CAP = 1.0

    def __init__(self, crits=0):
        self.crits = crits

    def modify_final(self, context):
        if context.skill is not self:
            return
        character = context.character
        # 第六感X5 は会心1回ごとにたまる量を6倍にし（上限はそのまま）、特異点X3 は上限を撤廃する
        bonus = self.FINAL_DMG_PER_CRIT * self.crits * factor_product(character, "FINAL_STRIKE_BONUS_MULTIPLIER")
        if factor_product(character, "FINAL_STRIKE_CAPPED"):
            bonus = min(self.FINAL_DMG_CAP, bonus)
        context.final_stat.add_final_dmg(bonus)


class Eruption(Skill):
    """イラプション（アビリティ「イラプション［炎舞］」による追加段）

    倍率は発動側が計算して渡す（アビリティ有りなら「発動元スキル倍率×[30%+会心確率]」）。
    「幸運の一撃は発生しなくなる」の方は、発動元のバーニングラッシュにも掛かるので
    アビリティ側（EruptionFlameDance.modify_final）が持っている。
    """

    name = "eruption"
    skill_type = None
    is_melee = True
    source_skill = None     # 発動元のスキルの名前（双炎型の真実X2が見る）
    # 複数の敵へは全員に減衰なしで当たる（5体のかかしの1分間の実測で、1ヒットあたりが
    # 単体タグの主対象の値とほぼ同じだった。双炎型にも同じクラスを使っている——双炎型では未確認）。
    # 抽選は発動元のヒットが当たった敵ごとで、同じ段数になった敵をまとめて1つにする
    # （`abilities/twin_striker_crimson.trigger_eruptions`。当たる体数は `max_targets`）
    target_tag = "full"
    separate_target_hits = True

    def __init__(self, ratio=0.0, count=1, fixed=0.0, max_targets=None):
        self.attacks = tuple(
            Attack(delay=0, ratio=ratio, fixed=fixed) for _ in range(count)
        )
        self.max_targets = max_targets


# 「仮に、1回の発動につき、0.5秒に1回、合計6回ダメージが与えられるとする」（因子の説明）
# → **実測で確認済み**。バーニングクロス由来のフレイムスピンの実測は6ヒットで、
# 間隔は 0.479 / 0.472 / 0.574 / 0.450 / 0.503 秒（平均 0.495）。
FLAME_SPIN_HITS = 6
FLAME_SPIN_INTERVAL = 0.5


# 発動から1ヒット目まで。ラーヴァインパクトの発動（クラス因子X9の抽選）から
# 0.54秒、実像因子X4の発動（フレイムスピンの4ヒット目）からも 0.54秒で、発動元に依らない。
FLAME_SPIN_HIT_DELAY = 0.54

# 最初のヒットから最後のヒットまで
FLAME_SPIN_DURATION = FLAME_SPIN_INTERVAL * (FLAME_SPIN_HITS - 1)


class FlameSpin(Skill):
    """フレイムスピン（アビリティ「炎舞奥義」／クラス因子X9／実像因子X4による発動）

    倍率800%の物理ダメージを与える。800%は**1ヒットあたり**と解釈している。

    **実測6発すべてと 0.03% で一致**（クロス由来・クラス因子X9 G10 の滅妄+11.66%）。
    合わせるのに要ったのは開始時の状態だけで、モデルには手を入れていない:

    - 会心/通常の並び（会心・通常・会心・通常・会心・会心）を実測に揃える。炎舞ゲージへの
      変換量が会心かどうかで倍違うので、魂焔（ゲージ10%ごとに攻撃力+2%）の段の位置が変わる
    - 極ダメージ増強のスタック（1→2→3）
    - 魂焔の進捗が 9.5〜10% ぶん繰り越されていた（発動元のクロスなどで溜まっていた端数）。
      これで段が2・3・5発目に来て、実測の +1.5% の階段と一致する

    `genmou_bonus` は「その回のフレイムスピンの滅妄ダメージ+X%」（実像X4）で、
    発動側が渡す。倍率と違ってスキルの静的な属性ではないので、発動ごとの値として持つ。
    クラス因子X9 の滅妄ダメージはすべてのスピンに乗るので、因子の modify_final が足す。
    """

    name = "flame_spin"
    can_be_lucky = False     # 発動効果には幸運の一撃が出ない（Skill.can_be_lucky）
    skill_type = None
    is_melee = True
    hit_delay = FLAME_SPIN_HIT_DELAY
    attacks = tuple(
        Attack(delay=FLAME_SPIN_INTERVAL * i, ratio=8.00, fixed=0)
        for i in range(FLAME_SPIN_HITS)
    )

    def __init__(self, genmou_bonus=0.0):
        self.genmou_bonus = genmou_bonus

    def attacks_for(self, simulator):
        """**重なった発動のダメージは二重に出ない**。先に始まった発動の最後のヒットまでに
        来るヒットを落とし、残りだけを撃つ。

        2つ目の発動は裏で進んでいて、1つ目が終わったあとの残り時間だけダメージが出る
        （ラーヴァインパクト→X9 のフレイムスピンの4ヒット目で実像X4 が2つ目を発動した実測:
        2つ目の1ヒット目は1つ目の最中で出ず、2〜6ヒット目の5発が1つ目の後に続いて計11発）。
        落ちたヒットはダメージを与えないので、ヒットごとの虚妄エネルギー（クラス因子X9）も入らない。

        S4 は「複数同時に発動したときダメージが正常に発生しない問題を修正」で、落とさない
        （`Season.flame_spin_overlap_drops`。仮の読み）。ただし**同時に存在できるのは
        `Season.flame_spin_max_active` 個まで**で、発動から `flame_spin_lifetime` 秒は残る。
        上限に達しているときの発動は何も出さず、数にも入らない（S4炎舞3分320金の実測）。
        """
        season = getattr(simulator.character.job, "season", None)
        if season is not None and not season.flame_spin_overlap_drops:
            if not season.flame_spin_max_active:
                return self.attacks
            now = simulator.state.time
            spins = state_of(simulator.state, "_flame_spins", list)
            spins[:] = [t for t in spins if t + season.flame_spin_lifetime > now + EPSILON]
            if len(spins) >= season.flame_spin_max_active:
                return ()
            spins.append(now)
            return self.attacks
        state = simulator.state
        until = counter(state, "_flame_spin_until")
        start = state.time + self.hit_delay
        kept = tuple(
            attack for attack in self.attacks
            if start + attack.delay > until.value + EPSILON
        )
        if kept:
            until.value = max(until.value, start + kept[-1].delay)
        return kept

    def modify_final(self, context):
        if context.skill is not self:
            return
        context.final_stat.dmg_genmou += self.genmou_bonus


def try_trigger_flame_spin(simulator, skill=None):
    """フレイムスピンを発動する。発動元が3つ（アビリティ「炎舞奥義」・クラス因子X9・
    実像因子X4）あるので、新しい発動元もここを通すこと。

    以前は「発動中なら不発」としていたが、実測では**不発にはならず、重なった分の
    ダメージが二重に出ないだけ**だった（FlameSpin.attacks_for）。呼び出し側のリソース
    （炎舞血脈のスタック／虚妄エネルギーのゲージ）はどちらにしても消費される。
    常に True を返す（戻り値を見ている呼び出し元のための互換）。
    """
    simulator.trigger_skill(skill if skill is not None else FlameSpin())
    return True


def is_flame_spin_hit(context):
    """その攻撃がフレイムスピンのヒットか（因子X9の虚妄エネルギー獲得用）。"""
    return isinstance(context.skill, FlameSpin)
