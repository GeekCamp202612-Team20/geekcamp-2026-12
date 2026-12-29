# 交流支援BotのSQLite試作

初回の結合確認に向けて、同じ趣味の参加希望者が3人のときと、4人でグループが成立したときに、DBがどんな状態になるかを確認できます。Pythonの標準ライブラリで動きます。

リポジトリのルートで実行します。

```powershell
python prototypes/sqlite/demo.py
```

普段はメモリ上にDBを作ります。成立後の状態をSQLiteファイルで開きたい場合は、`--output` に新規ファイルのパスを指定します。次の例はPowerShellで一時フォルダーに保存します。

```powershell
python prototypes/sqlite/demo.py --output (Join-Path $env:TEMP 'communitybot-demo.sqlite')
```

## テーブルの関係

1. `users` と `interests` に利用者と趣味を登録し、`user_interests` で「誰がどの趣味を選んだか」を記録します。
2. `participation_requests` に参加希望を記録します。デモの5人目は趣味を登録していますが、参加希望がないため待機リストに現れません。
3. `exchange_groups` と `group_memberships` に、できたグループ、DiscordチャンネルID、所属メンバーを記録します。デモでは架空のIDを使い、成立したメンバーの希望を待機リストから外します。

`schema.sql` にテーブル定義、`database.py` に各機能から使う共通処理があります。デモも同じ共通処理を呼びます。

## Botの各機能から呼ぶ

初回結合はDiscordサーバー1つで、趣味登録から随時募集・グループ成立までを対象とします。実行時は同じSQLiteファイルを開きます。下の例では接続と初期化を確認できます。

```python
from prototypes.sqlite import database as store

with store.open_database("communitybot.sqlite") as db:
    store.register_user(db, "1001")
    interest_id, _ = store.create_interest(db, "ゲーム")
    store.select_interest(db, "1001", interest_id)
    store.request_participation(db, "1001", interest_id)
    print(store.waiting_users(db, interest_id))
```

| 機能 | 呼び出す処理 |
| --- | --- |
| 趣味登録 | `register_user` で利用者を登録し、`list_interests` で選択肢を取得します。`select_interest` で趣味を選び、`list_user_interests` で本人の選択を取得します。 |
| 選択肢の追加 | `create_interest(db, name, created_by_user_id=user_id)` は趣味IDと新規作成の有無を返します。前後の空白を除いた名前が既存選択肢と一致すれば既存IDを返し、2つ目の新規作成では `ValueError` が発生します。作成者を省略する形は初期選択肢の登録で使います。 |
| 参加受付 | `request_participation` は初回の受付時刻をUNIX秒で返します。同じ趣味での再送は同じ時刻を返します。`waiting_users` は48時間以内で仮確保・所属の条件を満たす候補のIDを受付順で返し、同じ秒の受付はユーザーID順になります。期限到達後の通知や再受付は [Issue #9](https://github.com/GeekCamp202612-Team20/geekcamp-2026-12/issues/9) の確認事項です。 |
| マッチング | `previous_group_mates` で、同じ成立済みグループにいた相手のユーザーIDを取得できます。候補の選定はマッチング側で行います。 |
| グループ成立 | `reserve_group(db, interest_id, user_ids)` は候補が4〜6人で、全員の参加希望と所属枠が有効であることを確認し、仮確保したグループIDを返します。`confirm_group(db, group_id, channel_id)` はチャンネルID・所属を確定し、その趣味への参加希望を取り下げます。 |

各書き込み関数がトランザクションを管理します。グループの候補条件が変わった場合は `reserve_group` で `ValueError` が発生するので、候補を読み直します。仮確保中も1人最大2グループの枠に数えます。

## チャンネル作成の結果を反映する

1. 仮確保したグループIDをチャンネル作成側に渡します。Discord側でも後からこのIDでチャンネルを照合できるようにします。
2. 成功したら `confirm_group` にチャンネルIDを渡します。同じIDでの再送も受け付けます。
3. チャンネルが作られなかったと確認できたら `release_group(db, group_id)` を呼びます。仮確保が解除され、受付時刻を保った参加希望が残ります。
4. 結果不明の場合は、次回起動時も `pending_groups(db)` からグループIDとメンバーを取得できます。Discordを確認し、作られていれば確定し、作られていなければ解除して再試行できます。照合と再試行の呼び出しはDiscord連携側で行います。

前のデモで保存したSQLiteファイルは、初めて開いたときに更新されます。すでにチャンネルIDがあるグループは成立済みとして扱い、旧形式に参加希望が残っている場合は移行時刻を受付時刻として記録します。
