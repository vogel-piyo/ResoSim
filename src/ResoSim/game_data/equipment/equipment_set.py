"""装備一式。装備の選択 → `CharacterStat` への集約を担う。

集約は**純粋な足し算**（副作用なし・シミュレータ不要）。おかげでステータス配分の
最適化ループは、DPS を測る前に「この組み合わせで合計ステータスがどうなるか」だけを
安く求められる。
"""

from dataclasses import dataclass, replace

from game_data.equipment import fields, tables
from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS


@dataclass(frozen=True)
class EquipmentSet:
    """部位ごとに最大1点の `Equipment` を持つ一式。

    `pieces` は装備部位の表示順に正規化して保持するので、同じ内容の一式は
    必ず同じタプルになる（比較・キャッシュのキーに使える）。
    """

    pieces: tuple = ()

    # ----------------------------------------------------------------
    # 組み立て
    # ----------------------------------------------------------------

    def with_piece(self, equipment):
        """1部位を差し替えた新しい一式を返す（同じ部位が既にあれば置き換える）。

        最適化が「1部位だけ変えた変種」を安く作るための入口。
        """
        remaining = [p for p in self.pieces if p.slot is not equipment.slot]
        return EquipmentSet(pieces=_normalize(remaining + [equipment]))

    def without_slot(self, slot):
        return EquipmentSet(pieces=tuple(p for p in self.pieces if p.slot is not slot))

    def piece(self, slot):
        for piece in self.pieces:
            if piece.slot is slot:
                return piece
        return None

    def validate(self, main_stat, job_id=None):
        for piece in self.pieces:
            piece.validate(main_stat, job_id)
        return self

    # ----------------------------------------------------------------
    # セット効果
    # ----------------------------------------------------------------

    def set_modifiers(self, job_id=None):
        """揃っている部位数で発動するセット効果と、武器改造の効果（`Equipment.mod_modifiers`）の `Modifier` を返す。

        セット効果は「スキルXのダメージ+Y%」のような条件付きの効果なので、
        下の `contributions`（純粋な足し算）には混ぜられない。`CharacterBuilder.build`
        がこれを1度だけ評価して `Character.equipment_modifiers` へ入れ、
        `gather_modifiers` が拾う（攻撃のたびに数え直さないため）。
        `job_id` を渡すと、セット効果はそのジョブ（型）で働くものだけ（`SetBonus.job`）。
        """
        counts = {}
        for piece in self.pieces:
            if piece.series is not None:
                counts[piece.series] = counts.get(piece.series, 0) + 1

        modifiers = []
        for series, count in counts.items():
            modifiers.extend(series.active_bonuses(count, job_id))
        # 蒼海・暁光の武器改造の効果（率・条件つき）も同じ経路で流す
        for piece in self.pieces:
            modifiers.extend(piece.mod_modifiers())
        return tuple(modifiers)

    # ----------------------------------------------------------------
    # 数値への変換
    # ----------------------------------------------------------------

    def contributions(self, job):
        """全部位を合算した フィールド名 → 加算値 を返す。

        `Equipment.contributions()` が返すセンチネル（武器攻撃力・メインステータス・
        虚妄/レイド武器の固定サブステータス）を、ジョブを見て実フィールドへ振り分けるのが
        ここ。
        """
        attack_field = "atk" if job.damage_type == "physical" else "atk_magic"

        # 固定サブステータスを持つ種別（虚妄・レイド武器）が含まれるときだけ引く
        # （未登録の型でも、それらを着けなければ組める）
        fixed = None
        if any(piece.kind.fixed_stages for piece in self.pieces):
            fixed = tables.fixed_sub_stats(job.id)

        total = {}
        season = job.season.id
        for piece in self.pieces:
            piece_season = tables.level_values(piece.kind, piece.level).season
            for field, value in piece.contributions(job.main_stat).items():
                if field == "season_strength" and piece_season != season:
                    continue        # ほかのシーズンの装備のシーズン強度は数えない（S4 で S3 の強度は無効）
                if field == fields.ATTACK:
                    field = attack_field
                elif field == fields.MAIN_STAT:
                    if not job.main_stat:
                        continue        # main_stat 未設定のジョブでは加算しない
                    field = job.main_stat
                elif field == fields.FIXED_SUB_STAT_1:
                    field = fixed[0].field
                elif field == fields.FIXED_SUB_STAT_2:
                    field = fixed[1].field
                total[field] = total.get(field, 0) + value

        return total

    def apply_to(self, stat, job):
        """`CharacterStat` に装備の寄与を足した**新しいインスタンス**を返す。

        渡された `stat` は決して書き換えない。`scenarios/base_stat.py` の `BASE_STAT` の
        ようなモジュールレベルの共有インスタンスを壊さないため（同一プロセスで複数の
        Character を組むと汚染が漏れる）。
        """
        result = replace(stat)

        for field, value in self.contributions(job).items():
            if not hasattr(result, field):
                raise ValueError(
                    f"CharacterStat に {field!r} というフィールドが無い"
                    "（レアステータス/ジェムの field 指定を確認すること）"
                )
            setattr(result, field, getattr(result, field) + value)

        return result


def _normalize(pieces):
    order = {slot: index for index, slot in enumerate(EQUIPMENT_SLOTS)}
    return tuple(sorted(pieces, key=lambda p: order[p.slot]))


def equipment_set(*pieces):
    """`Equipment` を並べて一式を作る。同じ部位が2つあればエラー。"""
    result = EquipmentSet()
    for piece in pieces:
        if result.piece(piece.slot) is not None:
            raise ValueError(
                f"{piece.slot.display_name} には既に装備がある"
            )
        result = result.with_piece(piece)
    return result
