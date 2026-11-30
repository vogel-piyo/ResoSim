"""公式公示の分布でモジュールを生成して、手持ちの書き出しと同じ形の JSON にする。

python generate_modules.py <個数> <出力> [seed]
- 品質の比は手持ち（金254:紫308）に合わせる
- リンク合計は公示の分布、合計が決まった後の枠への割り振りは「その合計になる組み合わせから一様」（公示に無い仮定）
- 効果: 2/3枠目は攻撃型の9種から重複なし等確率。金の1枠目は通常9種が各10%・極4種が各2.5%
"""
import itertools, json, random, sys
from game_data.modules.inventory import GAME_IDS

NAME_TO_ID = {v: k for k, v in GAME_IDS.items()}
NORMAL = ["strength_boost", "agility_boost", "intellect_boost", "special_damage_boost",
          "elite_strike", "chant_focus", "attack_speed_focus", "crit_focus", "luck_focus"]
KIWAMI = ["kiwami_damage_amp", "kiwami_adaptability", "kiwami_hp_wave", "kiwami_hp_drain"]
PURPLE_P = dict(zip(range(2, 21), [0.0430, 0.1074, 0.2578, 0.6444, 1.0740, 1.7270, 2.1501, 6.4440, 12.8944,
    21.4800, 31.9751, 12.8880, 6.4354, 1.0697, 0.3866, 0.2492, 0.1289, 0.0430, 0.0021]))
GOLD_P = dict(zip(range(3, 26), [0.0006, 0.0035, 0.0277, 0.0692, 0.1824, 0.5252, 0.9844, 1.6140, 2.8642,
    6.9256, 12.1803, 19.4642, 24.1729, 15.8150, 10.0559, 3.5696, 1.4448, 0.0465, 0.0308, 0.0157,
    0.0050, 0.0019, 0.0003]))

def splits(total, caps):
    return [c for c in itertools.product(*(range(1, m + 1) for m in caps)) if sum(c) == total]

def make(rng, gold):
    caps = (10, 10, 5) if gold else (10, 10)
    probs = GOLD_P if gold else PURPLE_P
    total = rng.choices(list(probs), weights=list(probs.values()))[0]
    values = rng.choice(splits(total, caps))
    if gold:
        first = rng.choices(NORMAL + KIWAMI, weights=[10] * 9 + [2.5] * 4)[0]
    else:
        first = rng.choice(NORMAL)
    rest = rng.sample([n for n in NORMAL if n != first], len(caps) - 1)
    return list(zip([first] + rest, values))

def main(count, out, seed):
    rng = random.Random(seed)
    gold_n = round(count * 254 / 562)
    modules = []
    for i in range(count):
        gold = i < gold_n
        attrs = [{"id": NAME_TO_ID[n], "value": v} for n, v in make(rng, gold)]
        modules.append({"uuid": 100000 + i, "quality": 4 if gold else 3, "attributes": attrs})
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"count": count, "modules": modules}, f, ensure_ascii=False)
    print(count, "gold", gold_n)

main(int(sys.argv[1]), sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0)
