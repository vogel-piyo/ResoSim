class Modifier:
    """バフ関連"""
    name: str = None

    # True なら「modify_raw が戦闘中ずっと同じ値を WorkingStat へ**足すだけ**」の印
    # （スキル・戦闘状態・他のステータスを見ない、掛け算をしない）。StatCalculator が
    # キャラクターごとに1度だけ足して、攻撃のたびには呼ばない。足す順が変わるので、
    # 条件や掛け算がある効果には付けないこと。modify_raw を書いたクラス自身で宣言した
    # ときだけ効く（継承して modify_raw を書き換えたサブクラスには引き継がれない）。
    constant_raw: bool = False

    # False なら「バフとして付いても外れても、どのスキルのリキャスト速度も変えない」の印
    # （自分のフックが recast_speed やそれに効くステータス——ファスト・一番高い生ステータスの
    # 行き先など——に触れず、かつ自分の有無を読んでリキャスト速度を変える効果も無い）。
    # BuffManager はこの印のバフの増減では BattleState.modifier_version を進めず、
    # 求めたリキャスト速度を使い回す（ダメージ系のスタックの増減で組み直さないため）。
    # 迷ったら付けないこと（既定の True は常に正しい）。宣言の誤りは不変条件テスト
    # RecastNeutralBuffTest が「宣言を無視した実行と結果が同じか」で検出する。
    affects_recast_speed: bool = True

    # True なら「通常攻撃を押したこと」そのものに効果がある（ステータスハーモニーの通常攻撃のスタック）。
    # 最適化は、この印の Modifier を持つビルドでだけ通常攻撃キャンセル（`("basic_cancel", ...)`）の手を試す
    # （ほかのビルドでは通常攻撃を押す分だけ遅れる手で、近傍を増やすだけなので）
    rewards_basic_use: bool = False

    def modify_raw(self, context):
        pass

    def modify_final(self, context):
        pass

    def modify_settled(self, context):
        """率が決まった後（`modify_active_final`・「最も高い率に+X」・会心率に掛かる割合まで済んだ後）に呼ばれる。

        「会心1%につき〜」「器用さ1%につき〜」のように率を**読む**効果はここに書く（`modify_final` で読むと、後から足される
        バフの分が入らない）。ここで率（会心・ファスト・幸運・器用・万能）を足しても、速度・属性ボーナスへの換算には届かない。
        リキャスト速度もここで足さない（`RecastManager` はバフの増減でしか速度を求め直さない）。
        """
        pass

    def modify_active_raw(self, context):
        pass

    def modify_active_final(self, context):
        pass

    def on_hit(self, context, result, simulator):
        """攻撃のダメージが解決された後に呼ばれる（発動効果などに使う）"""
        pass

    def on_cast(self, skill, simulator):
        """スキルが実際に発動した直後（コスト消費/CD開始後、Attack予約前）に1回だけ呼ばれる。"""
        pass

    def on_kill(self, context, simulator):
        """この攻撃で敵を1体撃破するたびに呼ばれる（`Target.mortal` のときだけ起きる）。

        `context` は撃破した攻撃のもの。撃破した体数ぶん、`on_hit` の後で呼ばれる。
        """
        pass

    def on_resource_gain(self, name, gained, simulator):
        """リソースが実際に入った直後に呼ばれる（gained は上限で切られた後の増分）。

        「あるリソースをN獲得するたびに別のリソースを得る」ような連鎖に使う。
        自分の見ているリソース以外は名前で弾くこと（弾かないと、ハンドラ内の
        gain_resource が自分自身を再入させる）。
        """
        pass

    def on_resource_spend(self, name, spent, simulator):
        """リソースが実際に減った直後に呼ばれる（spent は0で切られた後の減少量）。

        on_resource_gain と対。「HPまたは炎舞ゲージを10%失うごとに」のような、
        消費に反応する効果に使う。獲得側と同じく**自分の見ているリソース以外は
        名前で弾くこと**（ハンドラ内で消費すると自分自身を再入させる）。
        """
        pass

    def on_battle_start(self, simulator):
        """戦闘開始時（Simulator の生成が終わった直後）に1回だけ呼ばれる。

        「最大チャージ数+1」のように、戦闘中に変化せず開始時点で1度だけ
        反映すればよい効果に使う（実例: アビリティ「クロスラッシュ」）。
        リソースの上限のように BattleState.from_character が先に確定させるものは
        ここではなく FinalStat 経由で渡すこと（このフックはもう間に合わない）。
        """
        pass


