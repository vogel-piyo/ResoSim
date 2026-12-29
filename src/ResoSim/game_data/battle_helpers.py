"""BattleState に紐づく可変状態と、リソースへの安全なアクセス。

`Modifier`（アビリティノード・因子ノード・`Job.passives`）はモジュールレベルの
シングルトンとして定義され、同じインスタンスがそのまま `Character` に積まれる。
そのため**可変状態を Modifier 自身に持たせてはいけない**（同一プロセスで複数の
`Simulator` を作ると状態が漏れる）。カウンタや累計は `BattleState` の動的属性として
遅延生成で持たせる——生成・破棄が1回のシミュレーション実行のライフサイクルと
一致するので漏れない。

ここに置いてあるのはその定型（カウンタ／繰り上がり累計）と、
リソースがまだ登録されていない瞬間を吸収する読み出しヘルパー。
"""


class Counter:
    """単純な数え上げ（発動回数・会心数・スタック数）。

    期待値モード（`Simulator(expected_damage=True)`）では確率をそのまま積むため、
    整数ではなく float で持つ。
    """

    def __init__(self):
        self.value = 0.0


def counter(battle_state, key):
    """BattleState に紐づく Counter を遅延生成で返す。"""
    state = getattr(battle_state, key, None)
    if state is None:
        state = Counter()
        setattr(battle_state, key, state)
    return state


class Progress:
    """一定量ごとに繰り上がる累計（「N獲得するたびに1回」）。"""

    def __init__(self):
        self.value = 0.0

    def take(self, amount, step):
        """累計に積んで、繰り上がった回数を返す（余りは持ち越す）。"""
        if step <= 0:
            return 0
        self.value += amount
        count = int(self.value // step)
        self.value -= count * step
        return count


def progress(battle_state, key):
    """BattleState に紐づく Progress を遅延生成で返す。"""
    state = getattr(battle_state, key, None)
    if state is None:
        state = Progress()
        setattr(battle_state, key, state)
    return state


class Snapshot:
    """「発動時に決めた値を、その発動の攻撃が読む」ための受け渡し（スキル名→値）。

    `on_cast` はダメージ解決より前に呼ばれるので、発動の瞬間に確定する量
    （蓄積したボーナス、消費したスタック数）はここへ写しておき、
    `modify_final` がスキル名で引く。次に同じスキルを発動すると上書きされる。
    """

    def __init__(self):
        self.values = {}

    def put(self, skill_name, value):
        self.values[skill_name] = value

    def get(self, skill_name):
        return self.values.get(skill_name, 0.0)


def roll_chance(simulator, chance, battle_state, key):
    """確率で1回起きる事象を判定し、起きた回数を返す。

    期待値モード（`Simulator(expected_damage=True)`）では抽選せず**確率をそのまま
    積み、1に届くごとに1回**と数える。ダメージだけを期待値に差し替えるモードなのに
    発動が乱数のままだと、合計ダメージが seed で変わってしまうため
    （tests/test_invariants.py の test_expected_damage_is_seed_independent）。
    端数は戦闘の終わりに落ちる。

    追加のスキルを発動する proc は `game_data/procs.py` の `roll_proc` を使うこと
    （あちらは Skill.damage_weight に確率を載せる）。こちらはバフの付与のように
    「発動したかどうか」だけが要る効果向け。
    """
    if chance <= 0:
        return 0
    if simulator.accumulate_events:
        return progress(battle_state, key).take(chance, 1.0)
    # 乱数の流れも key で分ける（simulator.random。seed を揃えた比較がよく揃うように）
    return 1 if simulator.random(key).random() < chance else 0


def snapshot(battle_state, key):
    """BattleState に紐づく Snapshot を遅延生成で返す。"""
    state = getattr(battle_state, key, None)
    if state is None:
        state = Snapshot()
        setattr(battle_state, key, state)
    return state


def resource(battle_state, name):
    """リソースを返す（まだ登録されていなければ None）。

    `BattleState.from_character` はリソースを登録する**前**に最大HPを求めるため
    StatCalculator を1度回す。その1回だけはどのリソースもまだ存在しない。
    """
    try:
        return battle_state.resources.get(name)
    except KeyError:
        return None


def resource_amount(battle_state, name):
    """リソースの現在値（未登録なら 0）。"""
    found = resource(battle_state, name)
    return 0 if found is None else found.current


def resource_percent(battle_state, name):
    """リソースの現在値の割合（0〜100。未登録なら 0）。"""
    found = resource(battle_state, name)
    return 0.0 if found is None else found.percent


# S4 の炎舞の「熱き戦意」の状態（`job_passives/twin_striker_crimson.py`）を BattleState に持たせる名前
CRIMSON_BOILING = "_crimson_boiling"


def crimson_boiling(battle_state):
    """熱き戦意の最中か（S4。S3 では常に偽）。"""
    boiling = getattr(battle_state, CRIMSON_BOILING, None)
    return boiling is not None and boiling.active


def crimson_gauge_percent(battle_state):
    """効果が読む炎舞ゲージの割合（0〜100）。S4 の熱き戦意の間は100%とみなす（ゲームの説明どおり）。"""
    if crimson_boiling(battle_state):
        return 100.0
    return resource_percent(battle_state, "crimson_gauge")


def resource_is_full(battle_state, name):
    """リソースが上限に達しているか（未登録なら False）。"""
    found = resource(battle_state, name)
    return found is not None and found.maximum > 0 and found.current >= found.maximum


def target_state(battle_state):
    """攻撃する対象のHP（`engine/battle/target.py` の `TargetState`）。無ければ None。

    対象は任意なので、対象のHPを見る効果は None のときの振る舞いを必ず決めること。
    このリポジトリでは「条件が常に最大で成立している」とみなすのが約束
    （対象のモデルを入れる前からの挙動。対象を渡さない既存のシナリオが変わらない）。
    """
    return getattr(battle_state, "target", None)


def target_is_elite(battle_state):
    """攻撃する対象が精鋭以上か（「精鋭以上の対象へ」の効果が乗るか）。対象のモデルが無ければ True。

    ゲームのステータス画面の値を求めるとき（`BattleState.status_screen`。`optimizer.stat_weights.status_screen_final`）は
    False: ステータス画面は「精鋭以上へ」の効果（焚攻の火属性ボーナス+8% など）を含まない。
    """
    if getattr(battle_state, "status_screen", False):
        return False
    target = target_state(battle_state)
    return target is None or target.target.elite


def alive_targets(battle_state, skill=None, attack=None):
    """攻撃が当たる敵の数（生きている敵のうち、スキルの届く範囲・ヒットごとの上限まで。
    対象のモデルが無ければ 1）。"""
    target = target_state(battle_state)
    return 1 if target is None else target.reach(skill, attack)


# 双炎ランクをその戦闘で一度でも獲得したか（双炎型・虚蝕2部位の火属性攻撃力が、ゲームでは
# ランクが消えた後も残り続けるため。equipment と job_passives の両方から読むのでここに置く）
FORMLESS_RANK_EVER_GAINED = "_formless_rank_ever_gained"


def formless_rank_ever_gained(battle_state):
    return getattr(battle_state, FORMLESS_RANK_EVER_GAINED, False)


def mark_formless_rank_gained(battle_state):
    setattr(battle_state, FORMLESS_RANK_EVER_GAINED, True)


def primary_rates(simulator):
    """今の会心/ファスト/幸運/器用さ/万能の率（スキルに依らないステータス。会心は会心率に掛かる割合の後）と `FinalStat`。

    「最も高い率に+X」の行き先を、効果が付いた時点で決めるときに使う。"""
    from model.damage_context import NO_SKILL, DamageContext   # 循環 import を避ける
    stat = simulator.attack_resolver.stat_calculator.build(DamageContext(
        battle_state=simulator.state, character=simulator.character, skill=NO_SKILL, attack=None))
    return {name: getattr(stat, name) for name in stat._primary_names}, stat


def highest_rate(rates):
    """`primary_rates` の率のうち最も高いものの名前。"""
    return max(rates, key=rates.get)


def count_active(battle_state, modifier_type, match=None):
    """有効なバフのうち、その型のスタック数の合計（`stacks` を持たないバフは1つで1）。

    `match`（バフ → 真偽）を渡すと、それに合うものだけを数える（敵ごとのデバフなど）。"""
    return sum(
        getattr(active.modifier, "stacks", 1) for active in battle_state.active_modifiers
        if isinstance(active.modifier, modifier_type)
        and (match is None or match(active.modifier))
    )


def add_stacks(simulator, modifier_type, make, count, cap, duration, match=None):
    """スタックするバフに `count` スタック足す（上限 `cap`）。**タイマーはスタック全体で1つ**で、
    足すたびに（上限でも）効果時間を `duration` に戻す（ゲームの仕様。スタックするバフは基本的にこの形）。

    バフは `make(スタック数)` で作る1つのインスタンス（効果はスタック数を掛けて書く）で、
    今付いている同じもの（`match` に合うもの）を外して付け直す。付けたスタック数を返す。"""
    if count <= 0:
        return count_active(simulator.state, modifier_type, match)
    current = [
        active for active in simulator.state.active_modifiers
        if isinstance(active.modifier, modifier_type)
        and (match is None or match(active.modifier))
    ]
    stacks = min(cap, sum(getattr(a.modifier, "stacks", 1) for a in current) + count)
    for active in current:
        simulator.buff_manager.remove(active)
    simulator.buff_manager.add(make(stacks), duration)
    return stacks


def equipped_skill(character, name):
    """装備済みスキルを名前で引く（無ければ None）。

    リキャストを操作する効果は、**装備しているそのインスタンス**を
    RecastManager へ渡す必要がある（クラスを渡すと RecastManager が保持し、
    リキャスト速度の算出で gather_modifiers にクラスが混ざる）。
    """
    for skill in character.skills or ():
        if skill.name == name:
            return skill
    return None


def outcome_events(simulator, battle_state, happened, probability, key):
    """そのヒットの出来事（会心・幸運の一撃）を「何回ぶん」と数えるか。

    通常モードは実際の判定そのままの 0/1（`happened`）。**期待値モードでは確率を毎ヒット
    積み、1に届くごとに1回**と数える（`crit_events`（`factor_patterns/phantom_execution.py`）と
    同じ形）。期待値モードでも判定自体は乱数で行われているので、`result.critical`/`result.lucky`
    をそのまま見ると合計ダメージが seed 依存になる。
    """
    if not simulator.accumulate_events:
        return 1 if happened else 0
    probability = min(max(probability, 0.0), 1.0)
    return progress(battle_state, key).take(probability, 1)


def lucky_events(context, result, simulator, key):
    """そのヒットを「幸運の一撃 何回ぶん」と数えるか（`outcome_events` の幸運版）。"""
    stat = context.final_stat
    probability = 0.0 if stat.lucky_disabled else stat.luck
    return outcome_events(simulator, context.battle_state, result.lucky, probability, key)


def critical_events(context, result, simulator, key):
    """そのヒットを「会心の一撃 何回ぶん」と数えるか（`outcome_events` の会心版）。

    必ず会心/会心しないスキル（`Skill.always_crit`/`can_crit`）はその確率で積む。
    """
    skill = context.skill
    if skill.always_crit:
        probability = 1.0
    elif not skill.can_crit:
        probability = 0.0
    else:
        probability = context.final_stat.crit
    return outcome_events(simulator, context.battle_state, result.critical, probability, key)


class Cooldown:
    """内部クールダウン（「0.1秒に1回」「1秒に1回」）。次に発動できる時刻を持つ。"""

    def __init__(self):
        self.ready_time = float("-inf")

    def ready(self, now):
        return now + 1e-9 >= self.ready_time

    def trigger(self, now, seconds):
        """発動できれば次の時刻を進めて True、クールダウン中なら False。"""
        if not self.ready(now):
            return False
        self.ready_time = now + seconds
        return True


def cooldown(battle_state, key):
    """BattleState に紐づく Cooldown を遅延生成で返す。"""
    state = getattr(battle_state, key, None)
    if state is None:
        state = Cooldown()
        setattr(battle_state, key, state)
    return state


def factor_product(character, attribute):
    """装備している因子が持つ倍率 `attribute`（クラス属性。無ければ1）の積。

    S4 の幻影因子が既存の仕組みの数だけを変える（「炎舞血脈の獲得数2倍」「スタミナ消費-50%」）ときの
    差し替え口。S3 の因子は持たないので常に1。
    """
    product = 1
    for factor in character.factors or ():
        product *= getattr(factor, attribute, 1)
    return product


def state_of(battle_state, key, factory):
    """BattleState に紐づく任意の状態を遅延生成で返す（`factory()` で作る）。"""
    state = getattr(battle_state, key, None)
    if state is None:
        state = factory()
        setattr(battle_state, key, state)
    return state


def base_skill_name(skill):
    """続きの段を1段目と同じスキルとして扱う名前（ラースアクスの wrath_axe_2〜4、クリムゾンブロウの crimson_blow_2）。

    違う段を続けて撃っても双炎ランクは上がらない（実測）。「前回と異なるスキル」を見るほかの効果も同じとした。
    """
    name = skill.name
    if name and name.startswith("wrath_axe_"):
        return "wrath_axe"
    if name == "crimson_blow_2":
        return "crimson_blow"
    return name
