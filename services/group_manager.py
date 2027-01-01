import asyncio  # asyncの関数を動かすための標準ライブラリ
from typing import NamedTuple  # 名前つきの小さなデータを作る道具

from prototypes.sqlite import database as store  # だいさんの共通DB
from services.conversation import send_question  # 質問を投稿する関数


# チャンネル作成の結果（Kaitoさんの ChannelResult と同じ形）
class ChannelResult(NamedTuple):
    status: str                    # "created" / "failed" / "unknown"
    channel_id: str | None = None  # created の時だけ入る


# チャンネルを作成している最中のグループID（復旧処理で触らないためのメモ）
creating_group_ids = set()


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
    creating_group_ids.add(group_id)  # 「作成中」とメモする
    try:
        result = await create_channel(group_id)
    finally:  # 成功でもエラーでも、必ずメモを消す
        creating_group_ids.discard(group_id)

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


# 仮確保のまま残ったグループを確認して、片付ける
async def recover_pending_groups(db, check_channel, post_recovered=None):
    for group in store.pending_groups(db):
        if group.id in creating_group_ids:  # 作成中のグループは飛ばす
            continue
        # 待っている間に処理が終わったグループは飛ばす
        if group.id not in [g.id for g in store.pending_groups(db)]:
            continue
        try:
            result = await check_channel(group.id)
            if result.status == "created":  # チャンネルがあった → 確定
                finish_group(db, group.id, result.channel_id)
                if post_recovered is not None:  # 復旧できたグループにも質問を投稿
                    names = {i.id: i.name for i in store.list_interests(db)}  # ID→趣味名
                    await post_recovered(result.channel_id, names[group.interest_id])
            elif result.status == "failed":  # なかった → 解除
                finish_group(db, group.id, None)
            # unknown は仮確保のまま。次の回でまた確認する
        except Exception as error:  # 1つ失敗しても、次のグループへ進む
            print(f"復旧に失敗しました（group_id={group.id}）: {error}")


# 一定の時間ごとに、復旧処理を繰り返す（300秒＝5分）
async def recovery_loop(db, check_channel, post_recovered=None, interval_seconds=300):
    while True:
        await recover_pending_groups(db, check_channel, post_recovered)
        await asyncio.sleep(interval_seconds)  # 待つ間も、Botは他の処理ができる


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

        if status == "unknown":  # 残った仮確保を復旧してみる
            async def fake_check(group_id):  # 偽物の確認：チャンネルはなかった
                return ChannelResult("failed")

            creating_group_ids.add(result[0])  # 作成中のふりをする
            await recover_pending_groups(db, fake_check)
            print("作成中は残る:", len(store.pending_groups(db)))

            creating_group_ids.discard(result[0])  # 作成が終わった
            await recover_pending_groups(db, fake_check)
            print("復旧後の待機中:", store.waiting_users(db, interest_id))
            print("復旧後の仮確保:", len(store.pending_groups(db)))

            async def found(group_id):  # 偽物の確認：チャンネルがあった
                return ChannelResult("created", "9002")

            async def fake_post(channel_id, interest_name):  # 偽物の投稿
                print(f"復旧後の投稿: {channel_id} {interest_name}")

            for user_id in users:  # もう一度、参加希望を出す
                store.request_participation(db, user_id, interest_id)
            await create_group(db, interest_id, users, fake_create)  # unknown になる
            await recover_pending_groups(db, found, fake_post)
            print("確定後の仮確保:", len(store.pending_groups(db)))


async def main():
    for status in ["created", "failed", "unknown"]:
        print(f"--- {status} ---")
        await test(status)


if __name__ == "__main__":
    asyncio.run(main())