# 交流チャンネルの作成（Issue #7 / FR-05・AC-04）
#
# 流れ：
#   1. ヨンさんの try_create_group でグループを仮確保する（DB上は pending）
#   2. Discordにメンバー専用のテキストチャンネルを作る
#   3. ヨンさんの finish_group で結果を記録する
#      （チャンネルIDがあれば確定、None なら仮確保を解除して全員を待機に戻す）
#
# チャンネル作成の結果は3通りある：
#   成功           … チャンネルIDを返し、グループを確定する
#   作られていない … 権限不足などで確実に失敗した。仮確保を解除する
#   分からない     … 通信が切れて、作られたか確認できない。仮確保を残し、
#                    次回 recover_pending_groups で確認する

import asyncio
from typing import NamedTuple

import aiohttp
import discord

from prototypes.sqlite import database as store
from services.group_manager import finish_group, try_create_group

# 一時的なエラーのときに作成を試す最大回数（仮の値。Issue #2 で決める）
MAX_ATTEMPTS = 3
# やり直す前に待つ秒数（1回目の後は2秒、2回目の後は4秒）
RETRY_WAIT_SECONDS = 2

# チャンネル名に入れる趣味名の最大文字数（Discordのチャンネル名は100文字まで）
MAX_INTEREST_NAME_LENGTH = 80

# 作成中のグループID。Botの再接続で recover_pending_groups が途中で動いても、
# 作成中のグループを解除しないようにする。
_creating_group_ids: set[int] = set()


class CreatedGroup(NamedTuple):
    """チャンネルまで作れたグループ。会話支援（#8）に渡す。"""
    group_id: int
    channel_id: str
    interest_name: str
    user_ids: tuple[str, ...]


class ChannelResultUnknownError(Exception):
    """チャンネルが作られたかどうか確認できなかったときのエラー。"""


def channel_name(interest_name: str, group_id: int) -> str:
    """例：交流-ゲーム-1"""
    return f"交流-{interest_name[:MAX_INTEREST_NAME_LENGTH]}-{group_id}"


def channel_topic(group_id: int) -> str:
    """チャンネルの説明欄。後でグループIDからチャンネルを探すための目印にする。"""
    return f"交流支援Bot group:{group_id}"


def _interest_name(db, interest_id: int) -> str:
    for interest in store.list_interests(db):
        if interest.id == interest_id:
            return interest.name
    raise ValueError(f"趣味が見つかりません (interest_id={interest_id})")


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


async def create_channel_with_retry(guild: discord.Guild, group_id: int, name: str, members):
    """チャンネルを作る。

    返り値：チャンネルID（成功）／None（作られていないと確認できた）
    例外：ChannelResultUnknownError（作られたか確認できなかった）
    """
    topic = channel_topic(group_id)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return await _create_channel(guild, name, topic, members)
        except Exception as error:
            if not _is_temporary_error(error):
                if isinstance(error, discord.HTTPException):
                    return None  # Discordが断った（権限不足など）→ 作られていない
                raise  # プログラムの不具合などは、そのまま呼び出し元へ

        # 一時的なエラー：実は作られているかもしれないので、やり直す前に確認する。
        # 確認せずにやり直すと、同じグループのチャンネルが2つできることがある。
        try:
            existing = await find_group_channel(guild, group_id)
        except Exception as error:
            if _is_temporary_error(error):
                raise ChannelResultUnknownError(f"group_id={group_id}") from error
            raise
        if existing is not None:
            return str(existing.id)

        if attempt < MAX_ATTEMPTS:
            await asyncio.sleep(RETRY_WAIT_SECONDS * attempt)

    return None  # 最大回数まで試し、作られていないことも確認できた


async def create_group_with_channel(db, guild: discord.Guild, interest_id: int, user_ids):
    """グループを仮確保し、交流チャンネルを作って、結果をDBに記録する。

    返り値：CreatedGroup（成立）／None（成立しなかった、または結果待ち）
    """
    # 1. 仮確保（人数や所属数の条件に合わなければ None）
    group_id = try_create_group(db, interest_id, user_ids)
    if group_id is None:
        return None

    _creating_group_ids.add(group_id)
    try:
        # 2. チャンネルを作る
        try:
            interest_name = _interest_name(db, interest_id)
            members = await _fetch_members(guild, user_ids)
        except Exception:
            # まだチャンネルを作っていないので、解除しても安全
            finish_group(db, group_id, None)
            raise

        try:
            channel_id = await create_channel_with_retry(
                guild, group_id, channel_name(interest_name, group_id), members
            )
        except ChannelResultUnknownError:
            # 作られたか分からないので、仮確保を残す（次回起動時に確認する）
            return None

        # 3. 結果を記録する（IDがあれば確定、None なら解除）
        finish_group(db, group_id, channel_id)
        if channel_id is None:
            return None
        return CreatedGroup(group_id, channel_id, interest_name, tuple(user_ids))
    finally:
        _creating_group_ids.discard(group_id)


async def recover_pending_groups(db, guild: discord.Guild) -> dict[int, str]:
    """仮確保のまま残ったグループを片付ける。Botの起動時（on_ready）に呼ぶ。

    返り値：{グループID: "confirmed"（確定）/ "released"（解除）/ "unknown"（確認できず）}
    """
    results = {}
    for group in store.pending_groups(db):
        if group.id in _creating_group_ids:
            continue  # 今まさに作成中なので触らない
        try:
            channel = await find_group_channel(guild, group.id)
        except Exception as error:
            if _is_temporary_error(error):
                results[group.id] = "unknown"  # 次の起動時にもう一度確認する
                continue
            raise
        if channel is not None:
            store.confirm_group(db, group.id, str(channel.id))
            results[group.id] = "confirmed"
        else:
            store.release_group(db, group.id)  # 全員を待機に戻す
            results[group.id] = "released"
    return results
