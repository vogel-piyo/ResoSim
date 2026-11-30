"""現在のシナリオ出力を GOLDEN の形で出力する（手で書き写さないため）。

ゲームデータを意図的に変えてゴールデン値テストが落ちたら、差分の原因を確認したうえで
これを実行し、test_golden_scenarios.py の GOLDEN を丸ごと置き換える。

    python tests/dump_golden.py
"""

import _bootstrap  # noqa: F401  (sys.path 設定)

from main import SCENARIOS


def main():
    print("GOLDEN = {")
    for scenario in SCENARIOS.values():
        result = scenario.run(expected_damage=True).result
        print(f'    "{scenario.id}": {{')
        print(f'        "total_damage": {result.total_damage!r},')
        print(f'        "attack_count": {result.attack_count},')
        print('        "skill_damage": {')
        for name, damage in result.skill_damage.items():
            print(f'            "{name}": {damage!r},')
        print("        },")
        print("    },")
    print("}")


if __name__ == "__main__":
    main()
