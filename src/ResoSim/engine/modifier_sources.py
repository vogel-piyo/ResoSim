from functools import lru_cache

from model.modifier import Modifier


class CharacterModifiers:
    """キャラクターが持つ（戦闘中に変わらない）Modifier 発生源の一覧と、その索引。

    `gather_modifiers` は攻撃のたびに何度も呼ばれるので、キャラクター側の並びは
    1度だけ作って使い回す。あわせて「modify_raw / modify_final を実際に上書きしているもの」
    だけの並びも持つ（既定の何もしないフックを呼ばずに済ませるため。呼ぶ順は変えない）。

    `constant_raw` の Modifier（`Modifier.constant_raw`）は `raw` から外し、`constant_raw` に
    分けて持つ。`StatCalculator` がキャラクターごとに1度だけ足した `WorkingStat` の
    ひな形（`working_template`）を作り、以後は攻撃のたびにそれを写して使う。
    """

    def __init__(self, character):
        c = character
        self.sources = (
            c.stat, c.job, c.abilities, c.modules, c.factors, c.factor_modifiers,
            c.imprints, c.equipment_modifiers, c.consumables, c.allies, c.skills,
        )
        self.modifiers = (
            # ジョブ（型）固有の常在機構。選択の余地が無く、その型なら常に働く（Job.passives）
            *c.job.passives,
            *(c.abilities or []),
            *(c.modules or []),
            *(c.factors or []),
            *(c.factor_modifiers or []),
            # 映痕（S4。幻影因子の回路に着けたもの）
            *(c.imprints or []),
            # 装備のセット効果（部位数の集計はビルド時に済んでいる）
            *(c.equipment_modifiers or []),
            # 料理と薬（常時効果）
            *(c.consumables or []),
            # 味方から受けるバフ（ずっと効く分。時限の分は味方の行動でバフとして付く）
            *(c.allies or []),
            *(c.skills or []),
        )
        self.ids = frozenset(id(m) for m in self.modifiers)
        raw = [m for m in self.modifiers if overrides(m, "modify_raw")]
        self.constant_raw = tuple(m for m in raw if is_constant_raw(m))
        self.raw = tuple(m for m in raw if not is_constant_raw(m))
        # constant_raw を足し終えた WorkingStat（StatCalculator が遅延で作る）
        self.working_template = None
        self.final = tuple(m for m in self.modifiers if overrides(m, "modify_final"))
        # そのほかのフック（on_hit・on_cast・on_resource_gain など）を上書きしているものの並び
        # （hook_modifiers が遅延で作る）
        self._by_hook = {"modify_raw": self.raw, "modify_final": self.final}

    def hook_modifiers(self, hook):
        """キャラクター側の Modifier のうち `hook` を上書きしているもの（同じ順）。
        `modify_raw` は constant_raw を除いた並び。"""
        found = self._by_hook.get(hook)
        if found is None:
            found = self._by_hook[hook] = tuple(m for m in self.modifiers if overrides(m, hook))
        return found

    def is_current(self, character):
        # 攻撃のたびに何度も呼ばれるので、並びを作らずに1つずつ比べる
        c = character
        s = self.sources
        return (
            c.stat is s[0] and c.job is s[1] and c.abilities is s[2] and c.modules is s[3]
            and c.factors is s[4] and c.factor_modifiers is s[5] and c.imprints is s[6]
            and c.equipment_modifiers is s[7] and c.consumables is s[8] and c.allies is s[9]
            and c.skills is s[10]
        )

    def contains(self, modifier):
        return id(modifier) in self.ids


def overrides(modifier, hook):
    """その Modifier が既定（何もしない）のフックを上書きしているか。"""
    return _overrides(type(modifier), hook)


@lru_cache(maxsize=None)
def _overrides(cls, hook):
    return getattr(cls, hook, None) is not getattr(Modifier, hook)


def is_constant_raw(modifier):
    """`modify_raw` が戦闘中ずっと同じ値を足すだけのものか（`Modifier.constant_raw`）。"""
    return _is_constant_raw(type(modifier))


@lru_cache(maxsize=None)
def _is_constant_raw(cls):
    # modify_raw を定義しているクラス自身が constant_raw を宣言しているときだけ認める。
    # 宣言したクラスを継承して modify_raw を書き換えたサブクラス（条件付きの効果を
    # 足したもの）が、黙って定数扱いを受け継がないように。
    for klass in cls.__mro__:
        if "modify_raw" in klass.__dict__:
            return bool(klass.__dict__.get("constant_raw", False))
    return False


def character_modifiers(character):
    """キャラクターごとに1度だけ作った `CharacterModifiers` を返す。

    キャッシュはキャラクター自身に持たせる（`Character` は「変更しない」約束の値で、
    `dataclasses.replace` で作った別のキャラクターはキャッシュを引き継がない）。
    発生源のフィールド（と、ひな形の元になる `stat`）が差し替えられていたら作り直す。
    """
    cached = character.__dict__.get("_character_modifiers")
    if cached is None or not cached.is_current(character):
        cached = CharacterModifiers(character)
        character.__dict__["_character_modifiers"] = cached
    return cached


def gather_modifiers(character, skill, battle_state):
    """キャラクター/スキルに関わる全ての Modifier 発生源を返す。

    StatCalculator（ステータス計算）、AttackResolver（on_hit ディスパッチ）、
    SkillUseEvent（on_cast ディスパッチ）の全てから使われる共通の一覧。
    """
    index = character_modifiers(character)
    modifiers = list(index.modifiers)

    # 使用中のスキル。ローテーションの文字列は装備済みインスタンスに解決されるので、
    # 装備済みスキルを使ったときは同じオブジェクトが既に c.skills に入っている。
    # 無条件に足すと、パッシブ（modify_raw/modify_final）を持つスキルが自分自身で
    # 攻撃した瞬間だけ効果が2重に効いてしまう。
    if not index.contains(skill):
        modifiers.append(skill)

    # バフ側は重複排除しない。バフは毎回 self.Buff() のように新しいインスタンスを作って
    # 登録しているので今は重複しないが、将来スタックするバフが同一インスタンスを積む
    # 形になったときに黙って潰さないため。
    modifiers.extend(active.modifier for active in battle_state.active_modifiers)
    return modifiers


def gather_stat_modifiers(character, skill, battle_state, hook, index=None):
    """`gather_modifiers` のうち、フック `hook`（`"modify_raw"` / `"modify_final"` /
    `"on_hit"` など）を実際に上書きしているものだけを、同じ順で返す。

    既定の何もしないフックを飛ばすだけなので、呼ばれる効果とその順は
    `gather_modifiers` を回したときと変わらない。**ただし `modify_raw` では、キャラクターが
    持つ `constant_raw` の Modifier を含まない**（`StatCalculator` が `WorkingStat` の
    ひな形へ先に足してあるため。`CharacterModifiers` 参照）。
    `index` には同じキャラクターの `character_modifiers(character)` を渡してよい（引き直しを省く）。
    """
    if index is None:
        index = character_modifiers(character)
    modifiers = list(index.hook_modifiers(hook))
    if not index.contains(skill) and _overrides(type(skill), hook):
        modifiers.append(skill)
    for active in battle_state.active_modifiers:
        modifier = active.modifier
        if _overrides(type(modifier), hook):
            modifiers.append(modifier)
    return modifiers


# ステータス以外のフックにも使う（名前は以前のまま）
gather_hook_modifiers = gather_stat_modifiers
