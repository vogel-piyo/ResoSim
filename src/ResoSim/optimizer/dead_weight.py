"""スキル構成を変えた後に**効いていない**アビリティ・映痕を見つける（`Optimizer.clear_dead_weight`）。

マスタリースキルを差し替えると、外したスキルのためのアビリティ（ラーヴァなら墜炎ノ舞・初式／弐式）や
映痕（クリムゾンインパクトの映痕）が死んだまま残る。それを残したまま差し替えの組どうしを比べると、
専用のアビリティ・映痕が多いスキルを外す組ほど不利に見える。

効いているかは、そのアビリティ（映痕）だけをキャラクターから抜いて期待値モードの1本道を回し、
合計が**ビット単位で**変わらないかで決める（モジュールの価値表の「効かない効果」と同じ判定。
`optimizer/module_values.expected_total`）。ノードの集合を変えずにキャラクターから抜くので、
空いたポイントの埋め草は入らない。乱数の出来事を確率で積む1本道なので、起きうる出来事に
反応する効果は死んでいるとは判定されない（迷えば効いている側に倒れる）。
"""

from dataclasses import replace

from optimizer.module_values import expected_total
from optimizer.spec import build_character, template


def total_without(spec, ability_ids=(), imprint_index=None):
    """`spec` のキャラクターから、ノード `ability_ids` のアビリティと `imprint_index` 番目の映痕を
    抜いた期待値モードの合計（ワーカーで動く）。何も抜かなければ `expected_total(spec)` と同じ。"""
    character = build_character(spec)
    if ability_ids:
        pattern = template(spec.template).ability_pattern
        dropped = {id(pattern.find_node(node_id).ability) for node_id in ability_ids}
        character = replace(
            character, abilities=[a for a in character.abilities if id(a) not in dropped],
        )
    if imprint_index is not None:
        character = replace(
            character,
            imprints=tuple(i for n, i in enumerate(character.imprints) if n != imprint_index),
        )
    return expected_total(spec, character)


def dead_weight(evaluator, spec, named, imprints=True):
    """`spec` で効いていない名前付きアビリティ（`named` のうち）と映痕の文字列を返す。

    戻り値は `(アビリティのノード id の集合, 映痕の文字列の並び)`。映痕は同じ文字列の1つめだけを
    試す（同じものは同じ効き方をする）。
    """
    named = sorted(named)
    texts = list(dict.fromkeys(spec.imprints)) if imprints else []
    arguments = [(spec, (), None)]
    arguments += [(spec, (node_id,), None) for node_id in named]
    arguments += [(spec, (), spec.imprints.index(text)) for text in texts]
    totals = evaluator.map(total_without, arguments)
    base = totals[0]
    dead_abilities = {
        node_id for node_id, total in zip(named, totals[1:1 + len(named)]) if total == base
    }
    dead_imprints = [text for text, total in zip(texts, totals[1 + len(named):]) if total == base]
    return dead_abilities, dead_imprints
