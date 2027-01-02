# 交流支援Bot の起動（Issue #3）
#
# 起動：python bot.py
# 設定はリポジトリ直下の .env（GitHubには上げない）か、環境変数から読む。
#   DISCORD_TOKEN … Botのトークン（必須）
#   GUILD_ID      … テストサーバーのID。指定するとコマンドがすぐ反映される（任意）
#   DB_PATH       … SQLiteファイルの場所（任意。既定は communitybot.sqlite）

import os
from pathlib import Path

import discord
from discord import app_commands

from prototypes.sqlite import database as store
from services import bot_commands
from services import hobby_registration as hobbies

ROOT = Path(__file__).resolve().parent


def load_env_file(path: Path) -> None:
    """.env の「名前=値」を環境変数に読み込む。すでに設定されている値は上書きしない。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class CommunityBot(discord.Client):
    def __init__(self, db, guild_id: int | None):
        super().__init__(intents=discord.Intents.default())
        self.db = db
        self.guild_id = guild_id
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        # スラッシュコマンドをDiscordに登録する
        if self.guild_id:
            guild = discord.Object(id=self.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)  # テストサーバーにはすぐ反映される
            # 全サーバー向けに登録したものが残っていると、同じコマンドが2つ表示されるので消す
            self.tree.clear_commands(guild=None)
            await self.tree.sync()
        else:
            await self.tree.sync()  # 全サーバー向け。反映に最大1時間ほどかかる

    async def on_ready(self) -> None:
        print(f"ログインしました：{self.user}（サーバー数：{len(self.guilds)}）")


def build_bot(db, guild_id: int | None) -> CommunityBot:
    bot = CommunityBot(db, guild_id)

    async def reply(interaction: discord.Interaction, text: str) -> None:
        # 本人にだけ見える返事（ephemeral）。人見知りの人が周りを気にせず使えるように
        await interaction.response.send_message(text, ephemeral=True)

    async def all_hobbies(interaction: discord.Interaction, current: str):
        return [
            app_commands.Choice(name=item.name, value=item.id)
            for item in bot_commands.hobby_choices(bot.db, current)
        ]

    async def my_hobbies(interaction: discord.Interaction, current: str):
        return [
            app_commands.Choice(name=item.name, value=item.id)
            for item in bot_commands.user_hobby_choices(bot.db, str(interaction.user.id), current)
        ]

    @bot.tree.command(name="趣味一覧", description="選べる趣味を表示します")
    async def hobby_list(interaction: discord.Interaction):
        await reply(interaction, bot_commands.hobby_list_message(bot.db))

    @bot.tree.command(name="趣味登録", description="一覧から趣味を選んで登録します")
    @app_commands.describe(趣味="登録する趣味")
    @app_commands.autocomplete(趣味=all_hobbies)
    async def select_hobby(interaction: discord.Interaction, 趣味: int):
        await reply(
            interaction, bot_commands.select_hobby_message(bot.db, str(interaction.user.id), 趣味)
        )

    @bot.tree.command(name="趣味追加", description="一覧にない趣味を追加します（1人1つまで）")
    @app_commands.describe(名前="追加する趣味の名前（20文字以内）")
    async def add_hobby(interaction: discord.Interaction, 名前: str):
        await reply(
            interaction, bot_commands.add_hobby_message(bot.db, str(interaction.user.id), 名前)
        )

    @bot.tree.command(name="自分の趣味", description="登録している趣味を表示します")
    async def my_hobby_list(interaction: discord.Interaction):
        await reply(interaction, bot_commands.my_hobbies_message(bot.db, str(interaction.user.id)))

    @bot.tree.command(name="参加", description="登録した趣味で、交流への参加を希望します")
    @app_commands.describe(趣味="参加したい趣味")
    @app_commands.autocomplete(趣味=my_hobbies)
    async def join(interaction: discord.Interaction, 趣味: int):
        await reply(interaction, bot_commands.join_message(bot.db, str(interaction.user.id), 趣味))
        # ここでマッチング（#5）→ グループ作成（group_manager）を呼ぶ予定。結合時に追加する

    return bot


def main() -> None:
    load_env_file(ROOT / ".env")
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("DISCORD_TOKEN が設定されていません。.env.example を参考に .env を作ってください。")
    guild_id = os.environ.get("GUILD_ID")
    db_path = os.environ.get("DB_PATH") or str(ROOT / "communitybot.sqlite")

    with store.open_database(db_path) as db:
        hobbies.initialize_hobbies(db)  # 初期の趣味10個を登録（2回目以降は何もしない）
        build_bot(db, int(guild_id) if guild_id else None).run(token)


if __name__ == "__main__":
    main()
