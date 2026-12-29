# --- 読み込み：だいさんの共通DBを store という名前で使う ---
if __package__:                  # Botの一部として読み込まれた場合
    from . import database as store
else:                            # このファイルを直接実行した場合
    import database as store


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

        # テスト1：チャンネル作成に失敗 → 4人は待機に戻る
        group_id = try_create_group(db, interest_id, users)
        finish_group(db, group_id, None)
        print(store.waiting_users(db, interest_id))

        # テスト2：チャンネル作成に成功 → 待機する人はいなくなる
        group_id = try_create_group(db, interest_id, users)
        finish_group(db, group_id, "9001")        # 9001は架空のID
        print(store.waiting_users(db, interest_id))