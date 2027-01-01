# services/channel_manager.py のテスト
# 実行：python -m unittest tests.test_channel_manager -v
# 本物のDiscordにはつながず、偽物のサーバー（FakeGuild）で確認する。

import types
import unittest

import aiohttp
import discord

from services import channel_manager
from services.channel_manager import CREATED, FAILED, UNKNOWN

USERS = ["1001", "1002", "1003", "1004"]
GROUP_ID = 1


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


class ChannelNameTest(unittest.TestCase):
    def test_番号が趣味名の前に来る(self):
        self.assertEqual(channel_manager.channel_name(1, "ゲーム"), "交流-1-ゲーム")

    def test_趣味名は共通DBと同じ20文字までにする(self):
        name = channel_manager.channel_name(3, "あ" * 30)
        self.assertEqual(name, "交流-3-" + "あ" * 20)


class CreateGroupChannelTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        original_wait = channel_manager.RETRY_WAIT_SECONDS
        channel_manager.RETRY_WAIT_SECONDS = 0  # テストでは待たない
        self.addCleanup(setattr, channel_manager, "RETRY_WAIT_SECONDS", original_wait)
        self.guild = FakeGuild()

    async def create(self):
        return await channel_manager.create_group_channel(self.guild, GROUP_ID, "ゲーム", USERS)

    # --- 成功 ---

    async def test_成功するとチャンネルIDが返る(self):
        result = await self.create()
        self.assertEqual(result, (CREATED, "9001"))
        channel = self.guild.channels[0]
        self.assertEqual(channel.name, "交流-1-ゲーム")
        self.assertEqual(channel.topic, "交流支援Bot group:1")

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

    # --- 作成失敗（FAILED） ---

    async def test_権限不足ならやり直さずに失敗を返す(self):
        self.guild.create_errors = [forbidden()]
        self.assertEqual(await self.create(), (FAILED, None))
        self.assertEqual(self.guild.create_calls, 1)

    async def test_サーバーにいないメンバーがいたら作らずに失敗を返す(self):
        self.guild = FakeGuild(member_ids=USERS[:3])
        self.assertEqual(await self.create(), (FAILED, None))
        self.assertEqual(self.guild.create_calls, 0)

    async def test_再試行しても作れなければ失敗を返す(self):
        self.guild.create_errors = [server_error()] * channel_manager.MAX_ATTEMPTS
        self.assertEqual(await self.create(), (FAILED, None))
        self.assertEqual(self.guild.create_calls, 2)  # 初回 + 再試行1回

    # --- 再試行 ---

    async def test_一時的なエラーの後は1回やり直して成功する(self):
        self.guild.create_errors = [server_error()]
        result = await self.create()
        self.assertEqual(result.status, CREATED)
        self.assertEqual(self.guild.create_calls, 2)
        self.assertEqual(len(self.guild.channels), 1)

    async def test_通信エラーの後もやり直して成功する(self):
        self.guild.create_errors = [aiohttp.ClientConnectionError()]
        self.assertEqual((await self.create()).status, CREATED)

    async def test_作れていたのにエラーになった場合は作り直さない(self):
        self.guild.create_errors = [("created", server_error())]
        self.assertEqual(await self.create(), (CREATED, "9001"))
        self.assertEqual(self.guild.create_calls, 1)  # 2つ目を作っていない
        self.assertEqual(len(self.guild.channels), 1)

    # --- 結果不明（UNKNOWN） ---

    async def test_作れたか確認できなければ結果不明を返す(self):
        self.guild.create_errors = [server_error()]
        self.guild.fetch_errors = [server_error()]
        self.assertEqual(await self.create(), (UNKNOWN, None))
        self.assertEqual(self.guild.create_calls, 1)  # 分からないまま作り直さない


class CheckGroupChannelTest(unittest.IsolatedAsyncioTestCase):
    async def test_チャンネルがあれば作成済みを返す(self):
        guild = FakeGuild()
        guild.channels.append(
            FakeTextChannel(9100, "交流-1-ゲーム", channel_manager.channel_topic(1), {})
        )
        self.assertEqual(await channel_manager.check_group_channel(guild, 1), (CREATED, "9100"))

    async def test_チャンネルがなければ失敗を返す(self):
        self.assertEqual(await channel_manager.check_group_channel(FakeGuild(), 1), (FAILED, None))

    async def test_確認できなければ結果不明を返す(self):
        guild = FakeGuild()
        guild.fetch_errors = [server_error()]
        self.assertEqual(await channel_manager.check_group_channel(guild, 1), (UNKNOWN, None))

    async def test_一覧を見る権限がなければ結果不明を返す(self):
        guild = FakeGuild()
        guild.fetch_errors = [forbidden()]
        self.assertEqual(await channel_manager.check_group_channel(guild, 1), (UNKNOWN, None))

    async def test_予期しない不具合は例外のまま伝える(self):
        guild = FakeGuild()
        guild.fetch_errors = [TypeError("不具合")]
        with self.assertRaises(TypeError):
            await channel_manager.check_group_channel(guild, 1)


class CreateAfterErrorCheckTest(unittest.IsolatedAsyncioTestCase):
    async def test_作成エラー後の確認で権限不足なら結果不明を返す(self):
        channel_manager_wait = channel_manager.RETRY_WAIT_SECONDS
        channel_manager.RETRY_WAIT_SECONDS = 0
        self.addCleanup(setattr, channel_manager, "RETRY_WAIT_SECONDS", channel_manager_wait)
        guild = FakeGuild()
        guild.create_errors = [server_error()]
        guild.fetch_errors = [forbidden()]
        result = await channel_manager.create_group_channel(guild, 1, "ゲーム", USERS)
        self.assertEqual(result, (UNKNOWN, None))
        self.assertEqual(guild.create_calls, 1)  # 分からないまま作り直さない


if __name__ == "__main__":
    unittest.main()
