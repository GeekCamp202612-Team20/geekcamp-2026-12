import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from prototypes.sqlite import database as store
from services import hobby_registration as hobbies


EXPECTED_NAMES = [
    "テレビ・映画・動画鑑賞",
    "旅行・グルメ",
    "ゲーム",
    "漫画",
    "ショッピング",
    "音楽・ライブ鑑賞",
    "読書",
    "スポーツ観戦",
    "スポーツ・筋トレ・運動",
    "プログラミング",
]


class HobbyRegistrationTests(unittest.TestCase):
    def setUp(self):
        context = store.open_database(":memory:")
        self.db = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        hobbies.initialize_hobbies(self.db)

    def test_reinitialize_on_same_connection(self):
        initial = hobbies.list_hobbies(self.db)
        hobbies.initialize_hobbies(self.db)
        self.assertEqual(hobbies.list_hobbies(self.db), initial)

    def test_initial_hobbies_survive_reopening(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite"
            with store.open_database(path) as db:
                hobbies.initialize_hobbies(db)
                initial = hobbies.list_hobbies(db)
                self.assertEqual([item.name for item in initial], EXPECTED_NAMES)
                self.assertEqual(
                    db.execute("SELECT COUNT(created_by_user_id) FROM interests").fetchone(),
                    (0,),
                )
                added = hobbies.add_hobby(db, "1", "将棋")
                custom = store.Interest(added.interest_id, "将棋")
            with store.open_database(path) as db:
                hobbies.initialize_hobbies(db)
                self.assertEqual(hobbies.list_hobbies(db), initial + [custom])
                self.assertEqual(store.list_user_interests(db, "1"), [custom])
                with self.assertRaisesRegex(ValueError, "1人につき1つ"):
                    hobbies.add_hobby(db, "1", "囲碁")

    def test_existing_user_created_default_keeps_its_owner(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "existing.sqlite"
            with store.open_database(path) as db:
                original = hobbies.add_hobby(db, "1", "読書")
            with store.open_database(path) as db:
                hobbies.initialize_hobbies(db)
                self.assertCountEqual([item.name for item in hobbies.list_hobbies(db)], EXPECTED_NAMES)
                self.assertEqual(
                    store.list_user_interests(db, "1"), [store.Interest(original.interest_id, "読書")]
                )
                with self.assertRaisesRegex(ValueError, "1人につき1つ"):
                    hobbies.add_hobby(db, "1", "囲碁")

    def test_select_existing_and_added_hobbies(self):
        default = next(item for item in hobbies.list_hobbies(self.db) if item.name == "読書")
        hobbies.select_hobby(self.db, "1", default.id)
        added = hobbies.add_hobby(self.db, "1", "将棋")
        self.assertTrue(added.created)
        custom = store.Interest(added.interest_id, "将棋")
        self.assertEqual(store.list_user_interests(self.db, "1"), [default, custom])
        hobbies.select_hobby(self.db, "2", added.interest_id)
        self.assertEqual(store.list_user_interests(self.db, "2"), [custom])
        store.request_participation(self.db, "2", added.interest_id)
        self.assertEqual(store.waiting_users(self.db, added.interest_id), ["2"])

    def test_limit_applies_only_to_new_choices_per_user(self):
        first = hobbies.add_hobby(self.db, "1", "将棋")
        reused = hobbies.add_hobby(self.db, "2", " 将棋 ")
        self.assertEqual(reused, store.InterestRegistration(first.interest_id, False))
        hobbies.add_hobby(self.db, "2", "囲碁")
        with self.assertRaisesRegex(ValueError, "1人につき1つ"):
            hobbies.add_hobby(self.db, "2", "チェス")
        self.assertEqual(
            [item.name for item in hobbies.list_hobbies(self.db)], EXPECTED_NAMES + ["将棋", "囲碁"]
        )

    def test_invalid_choice_and_blank_name(self):
        with self.assertRaises(ValueError):
            hobbies.select_hobby(self.db, "1", 999)
        with self.assertRaises(ValueError):
            hobbies.add_hobby(self.db, "1", "  ")
        self.assertEqual([item.name for item in hobbies.list_hobbies(self.db)], EXPECTED_NAMES)
