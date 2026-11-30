"""ジェム（装備1つにつき1個埋め込める部品）。

「それぞれのジェムは上昇するステータスを持ち、ジェムによって付けられる装備部位が限られている」。
レアステータスと違い、値は**装備レベルに依存しない**——ジェム自身の等級（通常/精/極）で決まる。

1つのジェムは**複数の効果**を持ちうる（例: クロックゲイザー＝器用+1010 かつ 万能+880）ので、
効果は `(フィールド名, 値)` の並びで持つ。`fields.MAIN_STAT` のセンチネルも使える
（ジョブのメインステータスへ振り分けられる。解決するのは `EquipmentSet.contributions(job)`）。

レアリティ（赤/金/紫/青）は現時点で効果を持たず、最適化の絞り込み条件に使う
（`tables.allowed_gems(slot, rarity=...)`）。

**シーズンごとに別のジェム**（S4 の刻印。英語版は Sigil）。`Gem.season` がそのジェムのシーズンで、過去のシーズンの
ジェムも着けられる（値はそのシーズンのまま）。先のシーズンのジェムは着けられない（`CharacterBuilder` が確かめる。
`usable_in(season)`）。S4 のジェムは `S4_GEMS`（名前は `s4_` ＋ 同じ効果の S3 のジェムの名前。下の `S4 の値` の表）。
"""

from dataclasses import dataclass

from game_data.equipment import fields
from game_data.equipment.equipment_slot import EquipmentSlot as S


# 等級。装備種別の「極」（`equipment_kind.KYOKU` ＝ "kyoku"）とは別物なので、
# 混同しないようジェムの「極」は KIWAMI と綴る。
NORMAL = "normal"       # 通常
SEI = "sei"             # 精
KIWAMI = "kiwami"       # 極

GRADES = (NORMAL, SEI, KIWAMI)

# レアリティ（今は保持するだけ。将来の最適化の絞り込み条件）
RED = "red"
GOLD = "gold"
PURPLE = "purple"
BLUE = "blue"

RARITIES = (RED, GOLD, PURPLE, BLUE)

# ジェムのシーズンの順（前のシーズンのジェムは後のシーズンでも着けられる）
SEASON_ORDER = ("s3", "s4")


@dataclass(frozen=True)
class Gem:
    """ジェム1種。等級ごとの効果を全部持つ「カタログ側」のオブジェクト。

    どの等級を埋め込んだかは `Equipment.gem_grade` が持つ（選択と数値の分離）。
    """

    name: str
    display_name: str
    allowed_slots: tuple
    # ((等級, ((フィールド名, 値), ...)), ...)。frozen なので dict ではなくタプルで持つ
    grades: tuple
    rarity: str | None = None    # 数値が仮値のジェムは未設定
    season: str = "s3"           # そのジェムのシーズン（それ以降のシーズンのジョブも着けられる）
    # ゲームに無い、テスト用の仮のジェム（`_provisional`）。名前では引けるが、選択肢の一覧（GUI・最適化）には出さない
    test_only: bool = False

    def allows(self, slot):
        return slot in self.allowed_slots

    def usable_in(self, season):
        """シーズン `season`（id）のジョブが着けられるか（そのシーズンかそれより前のジェム）。"""
        return SEASON_ORDER.index(self.season) <= SEASON_ORDER.index(season)

    def grade_names(self):
        return tuple(grade for grade, _ in self.grades)

    def effects(self, grade=NORMAL):
        """その等級の `(フィールド名, 値)` 一覧。

        未登録の等級は黙って通常値へ落とさずエラーにする（数値がまだ入っていないだけなのか、
        そもそも存在しない等級なのかを取り違えないため）。
        """
        for candidate, effects in self.grades:
            if candidate == grade:
                return effects
        raise ValueError(
            f"ジェム {self.name} に等級 {grade!r} は無い。 "
            f"available: {list(self.grade_names())}"
        )


_ARMOR_SLOTS = (S.HEAD, S.BODY, S.ARMS, S.LEGS)
_ACCESSORY_SLOTS = (S.EARRING, S.NECKLACE, S.RING)

_ATK_SLOTS = (S.WEAPON, S.EARRING, S.NECKLACE, S.RING)
_SUB_SLOTS = (S.BRACELET_LEFT, S.BRACELET_RIGHT, S.CHARM)


def _grades(name, effect_fields, normal, sei, kiwami):
    grades = []
    for grade, values in ((NORMAL, normal), (SEI, sei), (KIWAMI, kiwami)):
        if len(values) != len(effect_fields):
            raise ValueError(
                f"{name} の等級 {grade}: 値が {len(values)} 個だが "
                f"フィールドは {len(effect_fields)} 個 {list(effect_fields)}"
            )
        grades.append((grade, tuple(zip(effect_fields, values))))
    return tuple(grades)


def _gem(name, display_name, rarity, allowed_slots, effect_fields, normal, sei, kiwami, s4=None):
    """等級ごとの「値の組」だけを並べてジェムを定義する。

    出典（下のコメント）が「名前 / 通常 / 精 / 極」の表なので、フィールド名は1度だけ書き、
    等級ごとには `effect_fields` と同じ順の値の組を渡す。こうしておくと、転記時に
    フィールド名が等級間でずれることが無い。`s4` は同じ効果の S4 のジェムの値
    （`normal`/`sei`/`kiwami` と、分かっていれば `display_name`）で、`_S4_SOURCES` に控えて `S4_GEMS` が作る。
    """
    if s4 is not None:
        _S4_SOURCES.append((name, display_name, rarity, tuple(allowed_slots), tuple(effect_fields), dict(s4)))
    return Gem(
        name=name,
        display_name=display_name,
        allowed_slots=tuple(allowed_slots),
        grades=_grades(name, effect_fields, normal, sei, kiwami),
        rarity=rarity,
    )


_S4_SOURCES = []


def _s4_gem(name, display_name, rarity, allowed_slots, effect_fields, values):
    values = dict(values)
    s4_display = values.pop("display_name", f"{display_name}相当（S4）")
    return Gem(
        name=f"s4_{name}",
        display_name=s4_display,
        allowed_slots=allowed_slots,
        grades=_grades(f"s4_{name}", effect_fields, **values),
        rarity=rarity,
        season="s4",
    )


def _provisional(name, display_name, field, value, allowed_slots):
    """ゲームに無い、テスト用の仮のジェム（通常だけを持つ）。

    テストが名前で使っているので残してあるが、
    `tables.allowed_gems` は返さない（GUI で選べず、最適化の候補にもならない）。
    """
    return Gem(
        name=name,
        display_name=f"{display_name}（テスト用）",
        allowed_slots=tuple(allowed_slots),
        grades=((NORMAL, ((field, value),)),),
        test_only=True,
    )


# 値は各ジェムの定義に書いてある。S4 の値のうち確かめていないものは、S3 の値から推定した（仮）:
# 率になるステータス（会心・ファスト・幸運・器用さ・万能）は S3 の4倍、それ以外は S3 の1.4倍の四捨五入。
# 耐久力は装備由来なので `endurance_gear` へ入れる（HP 計算には使われない）。

GEMS = (
    # ------------------------------------------------------------------
    # ゲームに無い、テスト用の仮のジェム（通常だけを持つ。選択肢の一覧には出さない）
    # ------------------------------------------------------------------
    _provisional("crit_gem", "会心のジェム", "crit_raw", 180, _ARMOR_SLOTS),
    _provisional("fast_gem", "ファストのジェム", "fast_raw", 180, _ARMOR_SLOTS),
    _provisional("luck_gem", "幸運のジェム", "luck_raw", 180, _ARMOR_SLOTS),
    _provisional("mastery_gem", "器用のジェム", "mastery_raw", 180, _ARMOR_SLOTS),
    _provisional("versatility_gem", "万能のジェム", "versatility_raw", 120, _ARMOR_SLOTS),
    _provisional("element_gem", "属性強度のジェム", "all_element_strength", 60,
                 _ACCESSORY_SLOTS),
    _provisional("main_stat_gem", "主能力のジェム", fields.MAIN_STAT, 100,
                 (S.WEAPON, S.CHARM)),

    # ------------------------------------------------------------------
    # 武器・アクセサリー（_ATK_SLOTS）
    # ------------------------------------------------------------------
    _gem("owari", "終", RED, _ATK_SLOTS,
         ("agility", "atk_all_element"),
         normal=(95, 72), sei=(100, 80), kiwami=(105, 88),
         s4=dict(normal=(133, 101), sei=(140, 112), kiwami=(147, 123),
                 display_name="敏捷・全属性(ラプシス・極夜)")),
    _gem("tsugi", "継", RED, _ATK_SLOTS,
         ("intellect", "atk_all_element"),
         normal=(95, 72), sei=(100, 80), kiwami=(105, 88),
         s4=dict(normal=(133, 101), sei=(140, 112), kiwami=(147, 123),
                 display_name="知力・全属性(ラプシス・白夜)")),
    _gem("hajime", "始", RED, _ATK_SLOTS,
         ("strength", "atk_all_element"),
         normal=(95, 72), sei=(100, 80), kiwami=(105, 88),
         s4=dict(normal=(133, 101), sei=(140, 112), kiwami=(147, 123),
                 display_name="筋力・全属性(ラプシス)")),

    _gem("predator", "プレデター", GOLD, _ATK_SLOTS,
         ("atk_all_element",),
         normal=(66,), sei=(72,), kiwami=(80,),
         s4=dict(normal=(92,), sei=(101,), kiwami=(112,),
                 display_name="全属性(夢現の宿主)")),

    _gem("killer_kanikumo", "キラーカニクモ", PURPLE, (S.WEAPON,),
         (fields.MAIN_STAT, "endurance_gear"),
         normal=(70, 235), sei=(75, 255), kiwami=(80, 275),
         s4=dict(normal=(98, 329), sei=(105, 357), kiwami=(112, 385),
                 display_name="筋力/知力/敏捷(エビキノコパライズ)")),

    _gem("fire_kanikumo", "火炎カニクモ", BLUE, _ATK_SLOTS,
         ("atk",),
         normal=(38,), sei=(45,), kiwami=(55,),
         s4=dict(normal=(53,), sei=(63,), kiwami=(77,),
                 display_name="物理攻撃力(エビキノコ)")),
    _gem("kouya_kanikumo", "荒野カニクモ", BLUE, _ATK_SLOTS,
         ("atk_magic",),
         normal=(38,), sei=(45,), kiwami=(55,),
         s4=dict(normal=(53,), sei=(63,), kiwami=(77,),
                 display_name="魔法攻撃力(エビキノコポイズン)")),

    # ------------------------------------------------------------------
    # 防具（_ARMOR_SLOTS）
    # ------------------------------------------------------------------
    _gem("clock_gazer", "クロックゲイザー", GOLD, _ARMOR_SLOTS,
         ("mastery_raw", "versatility_raw"),
         normal=(1010, 880), sei=(1075, 945), kiwami=(1140, 1010),
         s4=dict(normal=(4040, 3520), sei=(4300, 3785), kiwami=(4560, 4050),
                 display_name="器用(渓流の異影)")),
    _gem("blood_bowl", "ブラッドバウル", GOLD, _ARMOR_SLOTS,
         ("luck_raw", "versatility_raw"),
         normal=(1010, 880), sei=(1075, 945), kiwami=(1140, 1010),
         s4=dict(normal=(4040, 3520), sei=(4300, 3785), kiwami=(4560, 4050),
                 display_name="幸運(流浪の旅人)")),
    _gem("touge_fang", "峠の牙", GOLD, _ARMOR_SLOTS,
         ("fast_raw", "versatility_raw"),
         normal=(1010, 880), sei=(1075, 945), kiwami=(1140, 1010),
         s4=dict(normal=(4040, 3520), sei=(4300, 3785), kiwami=(4560, 4050),
                 display_name="ファスト(貝を集めし邪教徒)")),
    _gem("kyouritsu_fang", "狂慄の牙", GOLD, _ARMOR_SLOTS,
         ("crit_raw", "versatility_raw"),
         normal=(1010, 880), sei=(1075, 945), kiwami=(1140, 1010),
         s4=dict(normal=(4040, 3520), sei=(4300, 3785), kiwami=(4560, 4050),
                 display_name="会心(渓谷の尖兵)")),

    _gem("laser_gazer", "レーザーゲイザー", BLUE, _ARMOR_SLOTS,
         ("versatility_raw",),
         normal=(620,), sei=(685,), kiwami=(750,),
         s4=dict(normal=(2480,), sei=(2740,), kiwami=(3000,),
                 display_name="万能(渓岸の魚人)")),
    _gem("patrol_eye", "パトロールアイ", BLUE, _ARMOR_SLOTS,
         ("mastery_raw",),
         normal=(620,), sei=(685,), kiwami=(750,),
         s4=dict(normal=(2480,), sei=(2740,), kiwami=(3000,),
                 display_name="器用(深谷の魚人)")),
    _gem("needle_bowl", "ニードルバウル", BLUE, _ARMOR_SLOTS,
         ("luck_raw",),
         normal=(620,), sei=(685,), kiwami=(750,),
         s4=dict(normal=(2480,), sei=(2740,), kiwami=(3000,),
                 display_name="幸運(渓谷の弩兵)")),
    _gem("fang_bowl", "ファングバウル", BLUE, _ARMOR_SLOTS,
         ("fast_raw",),
         normal=(620,), sei=(685,), kiwami=(750,),
         s4=dict(normal=(2480,), sei=(2740,), kiwami=(3000,),
                 display_name="ファスト(渓谷の斥候)")),
    _gem("karizi_wildboar", "狩道ワイルドボア", BLUE, _ARMOR_SLOTS,
         ("crit_raw",),
         normal=(620,), sei=(685,), kiwami=(750,),
         s4=dict(normal=(2480,), sei=(2740,), kiwami=(3000,),
                 display_name="会心(黒羽ゴブリン)")),

    # ------------------------------------------------------------------
    # 腕輪・護符（_SUB_SLOTS）
    # ------------------------------------------------------------------
    _gem("providence_eye", "プロビデンスアイ", PURPLE, _SUB_SLOTS,
         ("mastery_raw", "versatility_raw"),
         normal=(750, 620), sei=(815, 685), kiwami=(880, 750),
         s4=dict(normal=(3000, 2480), sei=(3260, 2740), kiwami=(3520, 3000),
                 display_name="器用(ダークリバーフィン)")),
    _gem("cannibal_bowl", "カニバルバウル", PURPLE, _SUB_SLOTS,
         ("luck_raw", "versatility_raw"),
         normal=(750, 620), sei=(815, 685), kiwami=(880, 750),
         s4=dict(normal=(3000, 2480), sei=(3260, 2740), kiwami=(3520, 3000),
                 display_name="幸運(渓谷の遊猟者)")),
    _gem("shinryoku_fang", "深緑の牙", PURPLE, _SUB_SLOTS,
         ("fast_raw", "versatility_raw"),
         normal=(750, 620), sei=(815, 685), kiwami=(880, 750),
         s4=dict(normal=(3000, 2480), sei=(3260, 2740), kiwami=(3520, 3000),
                 display_name="ファスト(ゴブリンセージ)")),
    _gem("dogolman", "ドゴルマン", PURPLE, _SUB_SLOTS,
         ("crit_raw", "versatility_raw"),
         normal=(750, 620), sei=(815, 685), kiwami=(880, 750),
         s4=dict(normal=(3000, 2480), sei=(3260, 2740), kiwami=(3520, 3000),
                 display_name="会心(渓谷の闘技者)")),

    _gem("wildboar", "ワイルドボア", BLUE, _SUB_SLOTS,
         ("agility", "endurance_gear"),
         normal=(60, 195), sei=(65, 215), kiwami=(70, 235),
         s4=dict(normal=(84, 273), sei=(91, 301), kiwami=(98, 329),
                 display_name="敏捷(白羽ゴブリン)")),
    _gem("gray_fatman", "グレイファットマン", BLUE, _SUB_SLOTS,
         ("intellect", "endurance_gear"),
         normal=(60, 195), sei=(65, 215), kiwami=(70, 235),
         s4=dict(normal=(84, 273), sei=(91, 301), kiwami=(98, 329),
                 display_name="知力(渓谷の先鋒)")),
    _gem("sand_fatman", "サンドファットマン", BLUE, _SUB_SLOTS,
         ("strength", "endurance_gear"),
         normal=(60, 195), sei=(65, 215), kiwami=(70, 235),
         s4=dict(normal=(84, 273), sei=(91, 301), kiwami=(98, 329),
                 display_name="筋力(渓谷の勇士)")),
)


# S4 の刻印（同じ効果の S3 のジェムの定義に添えた `s4=` から作る）
S4_GEMS = tuple(_s4_gem(*source) for source in _S4_SOURCES)

# S3 のジェムだけ（S3 で着けられるもの）
S3_GEMS = GEMS
GEMS = S3_GEMS + S4_GEMS


def gem(spec, grade=None):
    """ジェムの指定を `(Gem, 等級)` に解決する。

    受け取れる形:

        gem("clock_gazer")             # 通常
        gem("clock_gazer:kiwami")      # 名前に等級を添える
        gem("clock_gazer", "kiwami")   # 第2引数で渡す
        gem(("clock_gazer", "sei"))    # タプル
        gem(some_gem_instance)

    等級が存在しなければここで `ValueError` になる（`Gem.effects`）。
    """
    if isinstance(spec, (tuple, list)):
        if len(spec) != 2:
            raise ValueError(f"ジェムの指定は (名前, 等級) の2要素。 given: {spec!r}")
        spec, spec_grade = spec
        grade = spec_grade if grade is None else grade

    if isinstance(spec, str) and ":" in spec:
        name, _, spec_grade = spec.partition(":")
        spec = name
        grade = spec_grade if grade is None else grade

    if grade is None:
        grade = NORMAL

    resolved = spec if isinstance(spec, Gem) else _find(spec)
    resolved.effects(grade)     # 等級の妥当性をここで確定させる
    return resolved, grade


def _find(name):
    for candidate in GEMS:
        if candidate.name == name:
            return candidate
    raise ValueError(
        f"Unknown gem: {name!r}. available: {sorted(g.name for g in GEMS)}"
    )
