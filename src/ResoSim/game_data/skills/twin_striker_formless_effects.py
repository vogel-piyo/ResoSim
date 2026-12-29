"""双炎型の対象に付く効果と、アビリティ/因子が出す追加の攻撃（鬼火・狂炎・フレアバースト・流星火）。

出典はゲーム内の表示（S3。S4 の予告に変更は無いので同じとした。仮）:

- **鬼火**（燃焼）: 2秒ごとに攻撃力の35%×スタック数の物理ダメージ。持続10秒・10スタックまで。上限のときに
  新たに付くと、直ちに攻撃力の35%の物理ダメージ。S4 の実測では、
  - 直ちに出るのは**付与1回につき1回**（付いたスタック数によらない）で、9スタックから10になった付与でも出る
  - 2秒ごとのダメージの1回目は、付いた瞬間に出る（付いていないところへ付けた8つの測定すべて）
- **狂炎**: 10秒間更新が無いとすべて消える（実測）。12スタックでフレアバーストを発動してスタックを消す。
  フレアバーストの後1.5秒はクールダウンで、その間に12スタックに達しても発動せず、明けた後の次の付与で発動した（実測）
- **フレアバースト**: 攻撃力の800%の物理ダメージ＋霊火10
- **流星火**: 攻撃力の500%の物理ダメージ

仮に決めたこと:

- 鬼火・狂炎は対象のモデルが無くても BattleState に持つ（鬼火のダメージはメイン対象の1体だけに出る——かかし5体の実測）
- 鬼火は付くたびに全スタックの期限を10秒に更新する。期限ちょうどの回は出さない（1回付けて放っておくと
  0・2・4・6・8秒の5回）
- クールダウン中に12を超えて付いた分は持ち越し、フレアバーストは12だけ消費する（頭打ちにすると1分間の実測の
  フレアバースト18回に対して計算が13.6回で、付いた狂炎の約1/4が捨てられていた。持ち越すと付いた数÷12にほぼなる）
- どれも発動効果なので幸運の一撃は出ない（アビリティ「フレアバースト[幸運]」で鬼火に出るようになる。
  流星火はクラス因子X5で出るようになる）。固定値は持たない（炎舞のフレイムスピン「倍率800%」が固定値0で
  実測に合うのと同じ扱い）
- 「鬼火が付与されたとき」の効果（フレアバースト[烈焔]）は、付与1回につき1回（スタック数によらない。S4 の6分間の実測2つの
  フレアバースト 91・76回が、アクススパイラルの1ヒットに二重烈焔と烈焔で2回と数えた見込み 92・79回と合う）

アビリティ・因子は次の属性/フックで関わる（ここから読む）:

| 属性/フック | 意味 |
|---|---|
| `on_oni_bi_applied(simulator, stacks)` | 鬼火が付与されたとき（アビリティ。`stacks` は付いた数） |
| `ONI_BI_CAN_BE_LUCKY` | 鬼火に幸運の一撃が出る（アビリティ） |
| `FLARE_BURST_DMG_PER_ONI_BI` | フレアバーストのダメージ+X%（その時点の鬼火1スタックごと。アビリティ） |
| `METEOR_CAN_BE_LUCKY` / `METEOR_GENMOU` | 流星火に幸運の一撃が出る／滅妄ダメージ（因子） |
"""

from game_data.battle_helpers import state_of
from game_data.skills.skill import Attack, Skill
from game_data.skills.twin_striker_common import gain_frame_energy


ONI_BI_RATIO = 0.35
ONI_BI_MAX_STACKS = 10
ONI_BI_DURATION = 10
# 鬼火のダメージの基準の間隔。ファストで縮む（2÷(1＋ファスト)。S4 の実測）
ONI_BI_INTERVAL = 2

KYOUEN_DURATION = 10
KYOUEN_TRIGGER_STACKS = 12
# フレアバーストの後、次のフレアバーストが出ない時間（実測）
FLARE_BURST_COOLDOWN = 1.5

FLARE_BURST_RATIO = 8.00
FLARE_BURST_FRAME_ENERGY = 10
METEOR_RATIO = 5.00


def _abilities(simulator):
    return simulator.character.abilities or ()


def _any(sources, attribute):
    return any(getattr(source, attribute, False) for source in sources)


def _total(sources, attribute):
    return sum(getattr(source, attribute, 0.0) for source in sources)


# --------------------------------------------------------------------------
# 攻撃
# --------------------------------------------------------------------------

class OniBi(Skill):
    """鬼火のダメージ（2秒ごとの1回、または上限のときの追加の1回）。"""

    max_targets = 1     # 付くのはメイン対象だけ（かかし5体の実測2つで、どのダメージも同じ1体に出ている）

    name = "oni_bi"
    skill_type = None
    can_be_lucky = False

    def __init__(self, stacks=1, can_be_lucky=False):
        self.attacks = (Attack(delay=0, ratio=ONI_BI_RATIO * stacks, fixed=0),)
        self.can_be_lucky = can_be_lucky


class FlareBurst(Skill):
    """フレアバースト: 攻撃力の800%の物理ダメージ＋霊火10。`damage_up` は鬼火のスタックで増えるぶん。"""

    name = "flare_burst"
    skill_type = None
    can_be_lucky = False
    attacks = (Attack(delay=0, ratio=FLARE_BURST_RATIO, fixed=0),)

    def __init__(self, damage_up=0.0):
        self.damage_up = damage_up

    def on_finish(self, simulator):
        gain_frame_energy(simulator, FLARE_BURST_FRAME_ENERGY, self)

    def modify_final(self, context):
        if context.skill is self:
            context.final_stat.skill_dmg_bonus += self.damage_up

    def adjust_target_bonuses(self, context, bonuses, indices):
        """鬼火が付いているのは主対象だけなので、ほかの敵へのダメージからは上乗せを引く。"""
        lead = context.battle_state.target.alive_indices()[0]
        for position, index in enumerate(indices):
            if index != lead:
                bonuses[position] -= self.damage_up


class HellfireMeteorStrike(Skill):
    """流星火: 攻撃力の500%の物理ダメージ。

    召喚物（流星）の攻撃で、特殊攻撃のスタック（敵が受ける自分のダメージアップ）は乗らない（`Skill.by_summon`。
    S4双炎型の3分間の実測で、乗せた計算はほかのスキルより約11%高く、スタックの分＝汎用の区分の+15%と合う）。
    """

    name = "hellfire_meteor"
    skill_type = None
    can_be_lucky = False
    by_summon = True
    attacks = (Attack(delay=0, ratio=METEOR_RATIO, fixed=0),)

    def __init__(self, can_be_lucky=False, genmou=0.0):
        self.can_be_lucky = can_be_lucky
        self.genmou = genmou

    def modify_final(self, context):
        if context.skill is self:
            context.final_stat.dmg_genmou += self.genmou


def summon_meteor(simulator):
    factors = simulator.character.factors or ()
    simulator.trigger_skill(HellfireMeteorStrike(
        can_be_lucky=_any(factors, "METEOR_CAN_BE_LUCKY"),
        genmou=_total(factors, "METEOR_GENMOU"),
    ))


# --------------------------------------------------------------------------
# 鬼火
# --------------------------------------------------------------------------

class _OniBiState:
    def __init__(self):
        self.stacks = 0
        self.expire = float("-inf")
        self.ticking = False


def _oni_bi_state(battle_state):
    return state_of(battle_state, "_formless_oni_bi", _OniBiState)


def oni_bi_stacks(battle_state):
    state = _oni_bi_state(battle_state)
    return state.stacks if battle_state.time < state.expire else 0


def apply_oni_bi(simulator, stacks=1):
    """対象に鬼火を `stacks` スタック付ける。"""
    battle_state = simulator.state
    state = _oni_bi_state(battle_state)
    if battle_state.time >= state.expire:
        state.stacks = 0
    lucky = _any(_abilities(simulator), "ONI_BI_CAN_BE_LUCKY")
    state.stacks = min(ONI_BI_MAX_STACKS, state.stacks + stacks)
    if state.stacks >= ONI_BI_MAX_STACKS:
        simulator.trigger_skill(OniBi(1, can_be_lucky=lucky))
    state.expire = battle_state.time + ONI_BI_DURATION
    if not state.ticking:
        state.ticking = True
        _oni_bi_tick(simulator)   # 1回目は付いた瞬間に出る
    for ability in _abilities(simulator):
        hook = getattr(ability, "on_oni_bi_applied", None)
        if hook is not None:
            hook(simulator, stacks)


def oni_bi_interval(simulator):
    """鬼火のダメージの間隔: 2秒÷(1＋ファスト)。

    S4双炎型の3分間の実測で、ダメージの間隔がバーニングギアの外で約1.67秒・中で約1.54秒だった
    （ステータスのファスト 19.8%・29.75% で 2÷(1＋ファスト) と一致）。詠唱速度もこのジョブでは同じ値なので、
    どちらで縮むかは分からない（ファストとした。仮）。間隔はダメージを出した時点のファストで決める（仮）。
    """
    return ONI_BI_INTERVAL / (1 + simulator.final_stat().fast)


def _schedule_oni_bi_tick(simulator):
    simulator.schedule_periodic(oni_bi_interval(simulator), _oni_bi_tick)


def _oni_bi_tick(simulator):
    state = _oni_bi_state(simulator.state)
    # 期限ちょうどのダメージは出さない（仮）
    if simulator.state.time >= state.expire - 1e-9 or state.stacks <= 0:
        state.ticking = False
        state.stacks = 0
        return False
    lucky = _any(_abilities(simulator), "ONI_BI_CAN_BE_LUCKY")
    simulator.trigger_skill(OniBi(state.stacks, can_be_lucky=lucky))
    # 間隔がファストで変わるので、1回ごとに次を積み直す
    _schedule_oni_bi_tick(simulator)
    return False


# --------------------------------------------------------------------------
# 狂炎とフレアバースト
# --------------------------------------------------------------------------

class _KyouenState:
    def __init__(self):
        self.stacks = 0
        self.expire = float("-inf")
        self.cooldown_until = float("-inf")


def _kyouen_state(battle_state):
    return state_of(battle_state, "_formless_kyouen", _KyouenState)


def kyouen_stacks(battle_state):
    state = _kyouen_state(battle_state)
    return state.stacks if battle_state.time < state.expire else 0


def add_kyouen(simulator, stacks=1):
    """狂炎を足す（期限を10秒に更新）。12スタックでフレアバーストを発動して12を消費する（クールダウン中は待ち、超えた分は持ち越す）。"""
    battle_state = simulator.state
    now = battle_state.time
    state = _kyouen_state(battle_state)
    if now >= state.expire:
        state.stacks = 0
    state.stacks += stacks
    state.expire = now + KYOUEN_DURATION
    if state.stacks >= KYOUEN_TRIGGER_STACKS and now >= state.cooldown_until - 1e-9:
        state.stacks -= KYOUEN_TRIGGER_STACKS
        state.cooldown_until = now + FLARE_BURST_COOLDOWN
        trigger_flare_burst(simulator)


def trigger_flare_burst(simulator):
    per_stack = _total(_abilities(simulator), "FLARE_BURST_DMG_PER_ONI_BI")
    simulator.trigger_skill(FlareBurst(per_stack * oni_bi_stacks(simulator.state)))
