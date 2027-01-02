# services/bot_commands.py と bot.py のテスト
# 実行：python -m unittest tests.test_bot_commands -v
# Discordにはつながず、コマンドの中身（DBへの記録と返事の文章）を確認する。

import contextlib
import os
import tempfile
import unittest
from pathlib import Path

import bot
from prototypes.sqlite import database as store
from services import bot_commands
from services import hobby_registration as hobbies

USERS = ["1001", "1002", "1003", "1004"]


class BotCommandsTest(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.db = stack.enter_context(store.open_database(":memory:"))
        hobbies.initialize_hobbies(self.db)
        self.game = next(i.id for i in store.list_interests(self.db) if i.name == "ゲーム")

    def test_趣味一覧に初期の10個が出る(self):
        text = bot_commands.hobby_list_message(self.db)
        for name in hobbies.INITIAL_HOBBIES:
            self.assertIn(name, text)

    def test_趣味登録すると自分の趣味に出る(self):
        text = bot_commands.select_hobby_message(self.db, "1001", self.game)
        self.assertIn("「ゲーム」を登録しました", text)
        self.assertIn("ゲーム", bot_commands.my_hobbies_message(self.db, "1001"))

    def test_存在しない趣味は登録できない(self):
        text = bot_commands.select_hobby_message(self.db, "1001", 9999)
        self.assertIn("登録できませんでした", text)

    def test_趣味追加は1人1つまで(self):  # AC-02
        self.assertIn("新しい趣味「将棋」", bot_commands.add_hobby_message(self.db, "1001", "将棋"))
        text = bot_commands.add_hobby_message(self.db, "1001", "囲碁")
        self.assertIn("追加できませんでした", text)

    def test_既にある趣味名を追加すると既存のものを登録する(self):
        text = bot_commands.add_hobby_message(self.db, "1001", "ゲーム")
        self.assertIn("すでにあった", text)

    def test_21文字以上の趣味は追加できない(self):
        text = bot_commands.add_hobby_message(self.db, "1001", "あ" * 21)
        self.assertIn("追加できませんでした", text)

    def test_登録していない趣味では参加できない(self):
        text = bot_commands.join_message(self.db, "1001", self.game)
        self.assertIn("先に /趣味登録", text)
        self.assertEqual(store.waiting_users(self.db, self.game), [])

    def test_参加すると待機人数が返る(self):
        for count, user_id in enumerate(USERS[:3], start=1):
            bot_commands.select_hobby_message(self.db, user_id, self.game)
            text = bot_commands.join_message(self.db, user_id, self.game)
            self.assertIn(f"今の待機人数は{count}人", text)
        self.assertEqual(store.waiting_users(self.db, self.game), USERS[:3])  # AC-03：3人は待機

    def test_参加していない人は待機に入らない(self):  # AC-01
        bot_commands.select_hobby_message(self.db, "1001", self.game)
        bot_commands.select_hobby_message(self.db, "1002", self.game)
        bot_commands.join_message(self.db, "1001", self.game)
        self.assertEqual(store.waiting_users(self.db, self.game), ["1001"])

    def test_参加の入力候補は本人が登録した趣味だけ(self):
        bot_commands.select_hobby_message(self.db, "1001", self.game)
        self.assertEqual([i.name for i in bot_commands.user_hobby_choices(self.db, "1001", "")], ["ゲーム"])
        self.assertEqual(bot_commands.user_hobby_choices(self.db, "1002", ""), [])

    def test_趣味登録の入力候補は入力中の文字で絞り込む(self):
        names = [i.name for i in bot_commands.hobby_choices(self.db, "スポーツ")]
        self.assertEqual(names, ["スポーツ観戦", "スポーツ・筋トレ・運動"])


class BotSetupTest(unittest.TestCase):
    def test_スラッシュコマンドが5つ登録される(self):
        with store.open_database(":memory:") as db:
            client = bot.build_bot(db, guild_id=None)
            names = sorted(command.name for command in client.tree.get_commands())
        self.assertEqual(names, sorted(["趣味一覧", "趣味登録", "趣味追加", "自分の趣味", "参加"]))

    def test_envファイルから設定を読む_既存の環境変数は上書きしない(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text(
                "# コメント\nTEST_BOT_A=abc\nTEST_BOT_B='xyz'\nTEST_BOT_C=new\n", encoding="utf-8"
            )
            os.environ["TEST_BOT_C"] = "old"
            for key in ("TEST_BOT_A", "TEST_BOT_B", "TEST_BOT_C"):
                self.addCleanup(os.environ.pop, key, None)
            bot.load_env_file(path)
        self.assertEqual(os.environ["TEST_BOT_A"], "abc")
        self.assertEqual(os.environ["TEST_BOT_B"], "xyz")
        self.assertEqual(os.environ["TEST_BOT_C"], "old")


if __name__ == "__main__":
    unittest.main()
