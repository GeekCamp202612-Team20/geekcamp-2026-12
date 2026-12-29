# --- 読み込み：だいさんの共通DB（prototypes/sqlite）を store という名前で使う ---
from prototypes.sqlite import database as store

# グループの仮確保（予約）をする。成功：グループID／失敗：None
def try_create_group(db, interest_id, members):
    try:
        # 人数や所属数のチェックは reserve_group がやってくれる
        return store.reserve_group(db, interest_id, members)
    except ValueError:           # 条件に合わない時のエラーを受け止める
        return None


# チャンネル作成の結果を記録する
def finish_group(db, group_id, channel_id):
    if channel_id is None:       # 作成に失敗 → 予約を取り消す
        store.release_group(db, group_id)
    else:                        # 作成に成功 → 予約を確定する
        store.confirm_group(db, group_id, channel_id)

# チャンネル作成まで含めて、グループを作る
# 成功：グループIDを返す / 作れない：None を返す / 例外：予約を取り消してエラーを伝える
def create_group(db, interest_id, members, create_channel):
    # 1. グループを仮確保する
    group_id = try_create_group(db, interest_id, members)
    if group_id is None:  # 条件に合わないので、チャンネルは作らずに終了
        return None

    # 2. チャンネルを作る（create_channel は外から渡される処理）
    try:
        channel_id = create_channel()
    except Exception:     # 通信エラー、権限不足などが起きた場合
        store.release_group(db, group_id)  # 仮確保を取り消す
        raise             # 同じエラーを呼び出し元に伝える

    # 3. 結果を記録する（IDがあれば確定、None なら取り消し）
    finish_group(db, group_id, channel_id)
    if channel_id is None:  # 取り消したので、グループIDは返さない
        return None
    return group_id

# --- ここから下はテスト（直接実行した時だけ動く） ---
if __name__ == "__main__":
    with store.open_database(":memory:") as db:   # テスト用の一時DB
        interest_id = store.create_interest(db, "ゲーム").interest_id
        users = ["1001", "1002", "1003", "1004"]

        # 4人の登録・趣味の選択・参加希望
        for user_id in users:
            store.register_user(db, user_id)
            store.select_interest(db, user_id, interest_id)
            store.request_participation(db, user_id, interest_id)

                # テスト用：チャンネル作成に「失敗する」偽物の処理
        def fail():
            raise ConnectionError("通信エラー")

        # テスト用：チャンネル作成に「成功する」偽物の処理（9001は仮のID）
        def success():
            return "9001"

        # テスト1：失敗したら、4人が待機に戻るか確認
        try:
            create_group(db, interest_id, users, fail)
        except ConnectionError:
            print("エラー発生")
        print(store.waiting_users(db, interest_id))  # 期待：4人のID

        # テスト2：成功したら、4人が待機から外れるか確認
        create_group(db, interest_id, users, success)
        print(store.waiting_users(db, interest_id))  # 期待：[]