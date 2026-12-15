# resosim_native（Rust の戦闘）

最適化の評価（`optimizer.evaluator.run_seeds`）と GUI のシミュレーションを速くするための、戦闘シミュレーションの Rust 版。
Python の戦闘（`src/ResoSim/engine/` と `game_data/` の炎舞・双炎型のコンテンツ）を写したもので、**同じビルド・同じ seed なら
合計ダメージがビット単位で同じ**になる（1本あたり Python の約60倍速い）。無くても ResoSim はそのまま動く（Python で回る）。

## ビルド

```
cd native
cargo build --release      # → target/release/resosim_native.dll（Linux は libresosim_native.so）
```

`python build_exe.py` はこの DLL があれば exe に入れる。

**ソースを更新したら（`git pull` の後も）ビルドし直す**。DLL はビルドしたときの `src/` の中身のハッシュを持ち
（`build.rs`）、`native_sim/runner.py` が手元のソースと比べて、違えば古い DLL として使わずに Python で回す
（GUI の上と最適化のログに警告が出る）。古い DLL のまま回すと、Python と違う振る舞いで評価されてしまうため。

## 使われ方

1. Python がビルドを JSON に書き出す（`src/ResoSim/native_sim/export.py`。`WorkingStat` のひな形・Modifier と
   スキルのクラス名と属性・ローテーションの手順・開始状態・対象）
2. `native_sim/runner.py` が ctypes で `resosim_run(json, seeds, ...)` を呼び、seed ごとの合計を受け取る
3. Rust が振る舞いを知らないクラス（まだ写していない効果）や、フックの組が違うクラスがあれば「未対応」を返し、
   `run_seeds` は Python で回す。`RESOSIM_NATIVE=0` で Rust を使わない、`RESOSIM_NATIVE_DLL` で DLL の場所を指定

`resosim_run_ex` は seed ごとの結果を JSON で返す入口で、合計のほかに次も Rust で回す（どれも Python とビット単位で同じ。
Rust が無い・未対応なら Python の版で回る）:

| 使う所 | Python の入口 | 返すもの |
|---|---|---|
| GUI のシミュレーション | `optimizer.evaluator.mean_result` | スキル別のダメージと回数 |
| 一度も出ない手（最適化・GUI） | `optimizer.evaluator.fired_steps` | 使用が受理された押す/即押しの手の番号 |
| ステータスの重み（影の評価） | `optimizer.stat_weights.run_shadow` | 影のキャラクターごとの期待ダメージの合計 |
| 効かない効果の判定・モジュールの価値表 | `optimizer.module_values.expected_total` | 期待値の1本道（出来事も確率を積む）の合計 |

Rust はクラスの「振る舞いのクラス」（MRO で最初に関数を定義しているクラス）の短い名前で振る舞いを選び、
グレード・凸などの数値だけのサブクラスは属性の値として読む。

## Python の効果を変えたら

- 数値だけの変更（倍率・値の表）は何もしなくてよい（書き出しで渡る）
- 振る舞いを変えた・新しい効果を足したときは、Rust にも同じ振る舞いを書く（`src/content/`）。書くまでは
  そのクラスを含むビルドが Python で回るだけで、結果は変わらない。ただし**フックの組が同じまま振る舞いだけを
  変えると Rust が古い振る舞いで回る**ので、突き合わせ（下）で確かめること
- 抽選のある効果は、期待値の1本道の分岐（Python の `simulator.accumulate_events`）も Rust の `self.accumulate` で写す
- 戦闘の中で浮動小数点を足すところは、Python は `model/plain_sum.plain_sum`（左から順に）を使う。組み込みの `sum()` は
  Python 3.12 から誤差を補正して足すので、Python の版で値が変わり Rust とも合わなくなる
- `WorkingStat`/`FinalStat` のフィールドを足したら `python gen_fields.py` で `src/fields.rs` を作り直す

## 突き合わせ

```
cd src/ResoSim
python -m native_sim.verify 200 4                  # ランダムに変えた候補 200 × seed 4本を Python と比べる
python -m native_sim.verify 60 4 --kinds allies    # 種類を絞る（start,abilities,imagines,mastery,patterns,...）
python -m native_sim.verify 60 2 --mode shadow     # 合計の代わりに内訳・出た手・影の評価・1本道を比べる（detail/probe/shadow/expected）
```

`tests/test_native.py` は DLL があるときだけ、いくつかのビルドで Python と同じ値かを確かめる。

## 中身

| ファイル | 中身 |
|---|---|
| `src/lib.rs` | C の入口 `resosim_run`・`resosim_run_ex`・`resosim_free`（0=成功・1=未対応・2=内部エラー） |
| `src/main.rs` | 確かめる用の CLI（合計・トレース・速さ） |
| `src/sim.rs` | エンジン（イベント・リキャスト・バフ・ステータス・ダメージ・対象・ローテーション） |
| `src/rng.rs` | Python の `random.Random(str)` と同じ乱数 |
| `src/data.rs` | JSON の読み出し・クラスの一覧 |
| `src/fields.rs` | `WorkingStat`/`FinalStat`（`gen_fields.py` が作る） |
| `src/content/` | 炎舞・双炎型のコンテンツの振る舞い（`load.rs` が読み込みと振る舞いの対応表、`misc.rs`・`crimson.rs`・`formless.rs`（双炎型）・`patterns.rs`・`imagine.rs`・`allies.rs`） |
