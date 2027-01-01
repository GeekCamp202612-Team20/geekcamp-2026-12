import asyncio  # asyncの関数を動かすための標準ライブラリ
from typing import NamedTuple  # 名前つきの小さなデータを作る道具

from prototypes.sqlite import database as store  # だいさんの共通DB
from services.conversation import send_question  # 質問を投稿する関数


# チャンネル作成の結果（Kaitoさんの ChannelResult と同じ形）
class ChannelResult(NamedTuple):
    status: str                    # "created" / "failed" / "unknown"
    channel_id: str | None = None  # created の時だけ入る


# グループの仮確保（予約）をする。成功：グループID／失敗：None
def try_create_group(db, interest_id, members):
    try:
        # 人数や所属数のチェックは reserve_group がやってくれる
        return store.reserve_group(db, interest_id, members)
    except ValueError:  # 条件に合わない時のエラーを受け止める
        return None


# チャンネル作成の結果を記録する
def finish_group(db, group_id, channel_id):
    if channel_id is None:  # 作成に失敗 → 予約を取り消す
        store.release_group(db, group_id)
    else:  # 作成に成功 → 予約を確定する
        store.confirm_group(db, group_id, channel_id)


# グループを作る
# 返り値：None（条件に合わない）／(グループID, 作成結果の status)
async def create_group(db, interest_id, members, create_channel, post_question=None):
    # 1. 仮確保する
    group_id = try_create_group(db, interest_id, members)
    if group_id is None:
        return None

    # 2. チャンネルを作る。予期しないエラーは呼び出し元へ伝わり、
    #    仮確保は残る（作られたか分からないので、復旧処理で確認する）
    result = await create_channel(group_id)

    # 3. 結果の3種類に応じて処理する
    if result.status == "created":  # 作れた → 確定
        finish_group(db, group_id, result.channel_id)
    elif result.status == "failed":  # 作れていない → 解除
        finish_group(db, group_id, None)
    # unknown の時は何もしない → 仮確保を維持

    # 4. 確定した時だけ、質問を投稿する
    if result.status == "created" and post_question is not None:
        try:
            await post_question(result.channel_id)
        except Exception as error:  # 投稿に失敗しても、グループは解除しない
            print(f"質問の投稿に失敗しました: {error}")

    return group_id, result.status


# --- ここから下はテスト（直接実行した時だけ動く） ---
async def test(status):  # 1つの status を試す
    with store.open_database(":memory:") as db:  # 毎回、新しいテスト用DB
        interest_id = store.create_interest(db, "ゲーム").interest_id
        users = ["1001", "1002", "1003", "1004"]
        for user_id in users:
            store.register_user(db, user_id)
            store.select_interest(db, user_id, interest_id)
            store.request_participation(db, user_id, interest_id)

        async def fake_create(group_id):  # 偽物のチャンネル作成
            channel_id = "9001" if status == "created" else None
            return ChannelResult(status, channel_id)

        result = await create_group(db, interest_id, users, fake_create)
        print("結果:", result)
        print("待機中:", store.waiting_users(db, interest_id))
        print("仮確保:", len(store.pending_groups(db)))


async def main():
    for status in ["created", "failed", "unknown"]:
        print(f"--- {status} ---")
        await test(status)


if __name__ == "__main__":
    asyncio.run(main())