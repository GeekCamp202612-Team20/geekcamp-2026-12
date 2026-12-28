import argparse
import sqlite3
from pathlib import Path

if __package__:
    from . import database as store
else:
    import database as store

USER_IDS = ("1001", "1002", "1003", "1004", "1005")

# DBの状態を読み取って表示する。title引数は、今どの段階を表示しているかを表す見出しが格納される。
def show_state(database, title, interest_id):
    waiting = store.waiting_users(database, interest_id)
    groups = database.execute(
        """
        SELECT g.id, g.discord_channel_id, COUNT(m.user_id)
        FROM exchange_groups AS g
        LEFT JOIN group_memberships AS m ON m.group_id = g.id
        WHERE g.status = 'confirmed'
        GROUP BY g.id, g.discord_channel_id
        ORDER BY g.id
        """
    ).fetchall()

    print(title)
    print(f"  待機中 ({len(waiting)} 人): {', '.join(waiting) or 'なし'}")
    print(f"  グループ: {len(groups)} 件")
    for group_id, channel_id, member_count in groups:
        print(f"    グループ {group_id} / 所属 {member_count} 人 / チャンネル {channel_id}")

# 共通DBの関数を呼んで、データを変更する。
def run_demo(database):
    interest_id = store.create_interest(database, "ゲーム").interest_id
    for user_id in USER_IDS:
        store.register_user(database, user_id)
        store.select_interest(database, user_id, interest_id)
    for user_id in USER_IDS[:3]:
        store.request_participation(database, user_id, interest_id)
    show_state(database, "1. 同じ趣味の3人が参加希望を出した状態", interest_id)

    store.request_participation(database, USER_IDS[3], interest_id)
    show_state(database, "2. 4人目が参加希望を出した状態", interest_id)

    members = store.waiting_users(database, interest_id)
    group_id = store.reserve_group(database, interest_id, members)
    # 結合用のデータ例として、Discordチャンネル作成の成功を登録する。
    store.confirm_group(database, group_id, "9001")
    show_state(database, "3. 架空のチャンネルIDで、グループ成立を記録した状態", interest_id)

# 保存に関する処理を行う。メモリ上にDBを開き、run_demoを呼び出したあと、outputを指定された場合保存する。
def main():
    parser = argparse.ArgumentParser(description="交流支援BotのSQLite試作を実行します。")
    parser.add_argument("--output", type=Path, help="成立後の状態を新規SQLiteファイルに保存するパス")
    args = parser.parse_args()

    with store.open_database(":memory:") as database:
        run_demo(database)
        if args.output is not None:
            try:
                with args.output.open("xb"):
                    pass
            except OSError as error:
                parser.error(f"保存先のファイルを作成できませんでした ({error})")
            try:
                database.execute("VACUUM INTO ?", (str(args.output),))
            except sqlite3.Error as error:
                args.output.unlink(missing_ok=True)
                parser.error(f"SQLiteファイルを保存できませんでした ({error})")
            print(f"保存先 {args.output.resolve()}")


if __name__ == "__main__":
    main()
