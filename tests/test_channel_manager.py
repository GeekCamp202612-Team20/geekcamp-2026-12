# services/channel_manager.py のテスト
# 実行：python -m unittest tests.test_channel_manager -v
# 本物のDiscordにはつながず、偽物のサーバー（FakeGuild）で確認する。

import contextlib
import types
import unittest

import aiohttp
import discord

from prototypes.sqlite import database as store
from services import channel_manager

USERS = ["1001", "1002", "1003", "1004"]


def server_error():
    """Discord側の障害（503）"""
    return discord.DiscordServerError(
        types.SimpleNamespace(status=503, reason="Service Unavailable"), "障害"
    )


def forbidden():
    """権限不足（403）"""
    return discord.Forbidden(types.SimpleNamespace(status=403, reason="Forbidden"), "権限なし")


class FakeTextChannel(discord.TextChannel):
    # 本物と同じ isinstance 判定になるよう TextChannel を継承し、中身は最小限にする
    def __init__(self, channel_id, name, topic, overwrites):
        self.id = channel_id
        self.name = name
        self.topic = topic
        self.given_overwrites = overwrites


class FakeGuild:
    def __init__(self, member_ids=USERS):
        self.default_role = "@everyone"
        self.me = "bot"
        self.members = {int(user_id): f"member-{user_id}" for user_id in member_ids}
        self.channels = []
        self.create_calls = 0
        # create_errors：作成時に順番に起こすエラー。("created", エラー) は「作れたのにエラー」
        self.create_errors = []
        self.fetch_errors = []

    def get_member(self, user_id):
        return None  # キャッシュにはいない想定。fetch_member で取る

    async def fetch_member(self, user_id):
        if user_id not in self.members:
            raise discord.NotFound(types.SimpleNamespace(status=404, reason="Not Found"), "いない")
        return self.members[user_id]

    async def create_text_channel(self, name, *, topic, overwrites, reason):
        self.create_calls += 1
        error = self.create_errors.pop(0) if self.create_errors else None
        if error is not None and not isinstance(error, tuple):
            raise error
        channel = FakeTextChannel(9000 + len(self.channels) + 1, name, topic, overwrites)
        self.channels.append(channel)
        if isinstance(error, tuple):
            raise error[1]  # チャンネルはできたが、返事が届かなかった
        return channel

    async def fetch_channels(self):
        if self.fetch_errors:
            raise self.fetch_errors.pop(0)
        return list(self.channels)


class ChannelManagerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.db = stack.enter_context(store.open_database(":memory:"))
        self.interest_id = store.create_interest(self.db, "ゲーム").interest_id
        for user_id in USERS + ["1005"]:
            store.register_user(self.db, user_id)
            store.select_interest(self.db, user_id, self.interest_id)
        for user_id in USERS:  # 1005 は参加希望を出していない（AC-01）
            store.request_participation(self.db, user_id, self.interest_id)

        original_wait = channel_manager.RETRY_WAIT_SECONDS
        channel_manager.RETRY_WAIT_SECONDS = 0  # テストでは待たない
        self.addCleanup(setattr, channel_manager, "RETRY_WAIT_SECONDS", original_wait)

        self.guild = FakeGuild()

    async def create(self, user_ids=USERS):
        return await channel_manager.create_group_with_channel(
            self.db, self.guild, self.interest_id, user_ids
        )

    def waiting(self):
        return store.waiting_users(self.db, self.interest_id)

    # --- 成功 ---

    async def test_成功するとチャンネルができてグループが確定する(self):
        group = await self.create()

        self.assertIsNotNone(group)
        self.assertEqual(group.channel_id, "9001")
        self.assertEqual(group.interest_name, "ゲーム")
        self.assertEqual(group.user_ids, tuple(USERS))
        self.assertEqual(self.waiting(), [])  # 4人とも待機から外れる
        self.assertEqual(store.pending_groups(self.db), [])

    async def test_チャンネル名と説明欄にグループIDが入る(self):
        group = await self.create()
        channel = self.guild.channels[0]
        self.assertEqual(channel.name, f"交流-ゲーム-{group.group_id}")
        self.assertEqual(channel.topic, f"交流支援Bot group:{group.group_id}")

    async def test_メンバーとBotだけが見られる(self):
        await self.create()
        overwrites = self.guild.channels[0].given_overwrites

        self.assertFalse(overwrites["@everyone"].view_channel)
        for user_id in USERS:
            member = overwrites[f"member-{user_id}"]
            self.assertTrue(member.view_channel)
            self.assertTrue(member.send_messages)
            self.assertTrue(member.read_message_history)
        self.assertTrue(overwrites["bot"].view_channel)
        self.assertTrue(overwrites["bot"].manage_channels)
        self.assertNotIn("member-1005", overwrites)

    # --- 成立しない ---

    async def test_3人ではチャンネルを作らない(self):
        group = await self.create(USERS[:3])  # AC-03
        self.assertIsNone(group)
        self.assertEqual(self.guild.create_calls, 0)
        self.assertEqual(len(self.waiting()), 4)

    # --- 失敗 ---

    async def test_権限不足ならやり直さずに全員を待機に戻す(self):
        self.guild.create_errors = [forbidden()]
        group = await self.create()

        self.assertIsNone(group)
        self.assertEqual(self.guild.create_calls, 1)
        self.assertEqual(self.waiting(), USERS)
        self.assertEqual(store.pending_groups(self.db), [])

    async def test_一時的なエラーの後はやり直して成功する(self):
        self.guild.create_errors = [server_error()]
        group = await self.create()

        self.assertIsNotNone(group)
        self.assertEqual(self.guild.create_calls, 2)
        self.assertEqual(len(self.guild.channels), 1)

    async def test_通信エラーの後もやり直して成功する(self):
        self.guild.create_errors = [aiohttp.ClientConnectionError()]
        group = await self.create()
        self.assertIsNotNone(group)
        self.assertEqual(self.guild.create_calls, 2)

    async def test_作れていたのにエラーになった場合は作り直さない(self):
        self.guild.create_errors = [("created", server_error())]
        group = await self.create()

        self.assertIsNotNone(group)
        self.assertEqual(group.channel_id, "9001")
        self.assertEqual(self.guild.create_calls, 1)  # 2つ目を作っていない
        self.assertEqual(len(self.guild.channels), 1)

    async def test_最大回数まで失敗したら全員を待機に戻す(self):
        self.guild.create_errors = [server_error()] * channel_manager.MAX_ATTEMPTS
        group = await self.create()

        self.assertIsNone(group)
        self.assertEqual(self.guild.create_calls, channel_manager.MAX_ATTEMPTS)
        self.assertEqual(self.waiting(), USERS)

    async def test_作れたか確認できなければ仮確保を残す(self):
        self.guild.create_errors = [server_error()]
        self.guild.fetch_errors = [server_error()]
        group = await self.create()

        self.assertIsNone(group)
        self.assertEqual(len(store.pending_groups(self.db)), 1)
        self.assertEqual(self.waiting(), [])  # 仮確保中は候補に出ない

    async def test_サーバーにいないメンバーがいたら解除する(self):
        self.guild = FakeGuild(member_ids=USERS[:3])
        with self.assertRaises(discord.NotFound):
            await self.create()

        self.assertEqual(self.guild.create_calls, 0)
        self.assertEqual(store.pending_groups(self.db), [])
        self.assertEqual(self.waiting(), USERS)

    # --- 起動時の復旧 ---

    async def test_復旧_チャンネルがあれば確定し_なければ解除する(self):
        group_found = store.reserve_group(self.db, self.interest_id, USERS)
        self.guild.channels.append(
            FakeTextChannel(9100, "交流-ゲーム", channel_manager.channel_topic(group_found), {})
        )
        results = await channel_manager.recover_pending_groups(self.db, self.guild)
        self.assertEqual(results, {group_found: "confirmed"})
        self.assertEqual(self.waiting(), [])

        # もう1グループ：チャンネルがないので解除される
        for user_id in USERS:
            store.request_participation(self.db, user_id, self.interest_id)
        other_interest = store.create_interest(self.db, "音楽").interest_id
        for user_id in USERS:
            store.select_interest(self.db, user_id, other_interest)
            store.request_participation(self.db, user_id, other_interest)
        group_missing = store.reserve_group(self.db, other_interest, USERS)
        results = await channel_manager.recover_pending_groups(self.db, self.guild)
        self.assertEqual(results, {group_missing: "released"})
        self.assertEqual(store.waiting_users(self.db, other_interest), USERS)

    async def test_復旧_確認できなければ残し_作成中のグループには触らない(self):
        group_id = store.reserve_group(self.db, self.interest_id, USERS)

        self.guild.fetch_errors = [server_error()]
        results = await channel_manager.recover_pending_groups(self.db, self.guild)
        self.assertEqual(results, {group_id: "unknown"})
        self.assertEqual(len(store.pending_groups(self.db)), 1)

        channel_manager._creating_group_ids.add(group_id)
        self.addCleanup(channel_manager._creating_group_ids.discard, group_id)
        results = await channel_manager.recover_pending_groups(self.db, self.guild)
        self.assertEqual(results, {})
        self.assertEqual(len(store.pending_groups(self.db)), 1)


if __name__ == "__main__":
    unittest.main()
