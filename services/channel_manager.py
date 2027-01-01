# 交流チャンネルの作成（Issue #7 / FR-05・AC-04）
#
# このファイルは Discord のチャンネル操作だけを担当する。
#   ・チャンネル名の生成
#   ・メンバー専用チャンネルの作成と権限設定
#   ・一時的なエラーのときの再試行
#   ・グループIDからチャンネルを探す（復旧の確認用）
# DB の仮確保・確定・解除は group_manager.py が担当する。
#
# 作成の結果は ChannelResult で返す。status は次の3通り：
#   "created" … 作成できた。channel_id にチャンネルIDが入る → 確定してよい
#   "failed"  … 作られていないと確認できた                → 解除してよい
#   "unknown" … 作られたか確認できなかった                → 仮確保を残し、後で確認する

import asyncio
from typing import NamedTuple

import aiohttp
import discord

# 共通DBと同じ上限（20文字）を使う
from prototypes.sqlite.database import MAX_INTEREST_NAME_LENGTH

# チャンネル作成を試す回数（初回 + 再試行1回）
MAX_ATTEMPTS = 2
# 再試行の前に待つ秒数
RETRY_WAIT_SECONDS = 2

CREATED = "created"
FAILED = "failed"
UNKNOWN = "unknown"


class ChannelResult(NamedTuple):
    status: str                   # CREATED / FAILED / UNKNOWN
    channel_id: str | None = None # CREATED のときだけ入る


def channel_name(group_id: int, interest_name: str) -> str:
    """例：交流-1-ゲーム（番号はシステム全体の通し番号）"""
    return f"交流-{group_id}-{interest_name[:MAX_INTEREST_NAME_LENGTH]}"


def channel_topic(group_id: int) -> str:
    """チャンネルの説明欄。後でグループIDからチャンネルを探すための目印にする。"""
    return f"交流支援Bot group:{group_id}"


def _is_temporary_error(error: Exception) -> bool:
    """少し待てば直る可能性があるエラーか。

    Discord側の障害（5xx）や通信エラーは、作成できていた可能性もある。
    権限不足（403）などの4xxは、Discordが断ったので作られていない。
    """
    return isinstance(
        error, (discord.DiscordServerError, aiohttp.ClientError, asyncio.TimeoutError)
    )


async def find_group_channel(guild: discord.Guild, group_id: int):
    """説明欄の目印から、このグループのチャンネルを探す。なければ None。

    キャッシュではなく Discord に問い合わせるので、作成直後でも見つかる。
    """
    topic = channel_topic(group_id)
    for channel in await guild.fetch_channels():
        if isinstance(channel, discord.TextChannel) and channel.topic == topic:
            return channel
    return None


async def check_group_channel(guild: discord.Guild, group_id: int) -> ChannelResult:
    """仮確保のまま残ったグループの、チャンネルの有無を確認する（復旧用）。

    あれば CREATED、なければ FAILED、確認できなければ UNKNOWN を返す。
    権限不足（403）や Discord の障害・通信エラーで一覧を見られないときも、
    チャンネルの有無が分からないので UNKNOWN にする（呼び出し元は仮確保を維持する）。
    例外として投げるのは、予期しない不具合だけ。
    """
    try:
        channel = await find_group_channel(guild, group_id)
    except (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError):
        return ChannelResult(UNKNOWN)
    if channel is None:
        return ChannelResult(FAILED)
    return ChannelResult(CREATED, str(channel.id))


async def _fetch_members(guild: discord.Guild, user_ids) -> list:
    """ユーザーID（文字列）から、サーバーのメンバーを取り出す。"""
    members = []
    for user_id in user_ids:
        member = guild.get_member(int(user_id))
        if member is None:  # キャッシュにいなければ Discord に問い合わせる
            member = await guild.fetch_member(int(user_id))
        members.append(member)
    return members


async def _create_channel(guild: discord.Guild, name: str, topic: str, members) -> str:
    """メンバーとBotだけが見て書き込めるチャンネルを作り、チャンネルIDを返す。"""
    can_talk = discord.PermissionOverwrite(
        view_channel=True, send_messages=True, read_message_history=True
    )
    overwrites = {
        # @everyone（サーバーの全員）からは見えないようにする
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        # Bot自身：投稿と、後でチャンネルを片付けるための管理権限
        guild.me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True,
            manage_channels=True,
        ),
    }
    for member in members:
        overwrites[member] = can_talk

    channel = await guild.create_text_channel(
        name, topic=topic, overwrites=overwrites, reason="交流支援Bot：グループ成立"
    )
    return str(channel.id)


async def create_group_channel(
    guild: discord.Guild, group_id: int, interest_name: str, user_ids
) -> ChannelResult:
    """仮確保したグループの交流チャンネルを作る。group_manager.py から呼ぶ。"""
    try:
        members = await _fetch_members(guild, user_ids)
    except (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError):
        # サーバーを抜けたメンバーがいる、通信エラー、など。
        # まだチャンネルを作る前なので、作られていないことは確か
        return ChannelResult(FAILED)

    name = channel_name(group_id, interest_name)
    topic = channel_topic(group_id)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return ChannelResult(CREATED, await _create_channel(guild, name, topic, members))
        except Exception as error:
            if not _is_temporary_error(error):
                if isinstance(error, discord.HTTPException):
                    return ChannelResult(FAILED)  # Discordが断った（権限不足など）
                raise  # プログラムの不具合などは、そのまま呼び出し元へ

        # 一時的なエラー：実は作られているかもしれないので、やり直す前に確認する。
        # 確認せずにやり直すと、同じグループのチャンネルが2つできることがある。
        checked = await check_group_channel(guild, group_id)
        if checked.status != FAILED:
            return checked  # 見つかった（CREATED）か、確認できなかった（UNKNOWN）

        if attempt < MAX_ATTEMPTS:
            await asyncio.sleep(RETRY_WAIT_SECONDS)

    return ChannelResult(FAILED)  # 再試行しても作れず、作られていないことも確認できた
