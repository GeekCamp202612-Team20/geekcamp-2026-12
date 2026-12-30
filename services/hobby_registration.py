"""趣味の選択と自由入力による登録。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from prototypes.sqlite import database as store


INITIAL_HOBBIES = (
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
)

# DBを開き、初期趣味を登録する
@contextmanager
def open_database(path: str | Path) -> Iterator[sqlite3.Connection]:
    """共通DBを開き、利用者の作成枠を使わずに初期趣味を補う。"""
    with store.open_database(path) as db:
        for name in INITIAL_HOBBIES:
            store.create_interest(db, name)
        yield db

# DBから選択可能な趣味一覧を取得する
def list_hobbies(db: sqlite3.Connection) -> list[store.Interest]:
    """全利用者が選べる趣味を返す。"""
    return store.list_interests(db)

# 利用者が趣味を選択する
def select_hobby(db: sqlite3.Connection, user_id: str, interest_id: int) -> None:
    """一覧から選んだ趣味を利用者に登録する。"""
    if not user_id:
        raise ValueError("利用者IDを指定してください")
    if not any(item.id == interest_id for item in list_hobbies(db)):
        raise ValueError("指定された趣味は存在しません")
    store.register_user(db, user_id)
    store.select_interest(db, user_id, interest_id)

# 利用者が新しい趣味を追加する
def add_hobby(
    db: sqlite3.Connection, user_id: str, name: str
) -> store.InterestRegistration:
    """同名の選択肢があれば再利用し、入力した趣味を選択済みにする。"""
    if not user_id:
        raise ValueError("利用者IDを指定してください")
    store.register_user(db, user_id)
    result = store.create_interest(db, name, created_by_user_id=user_id)
    store.select_interest(db, user_id, result.interest_id)
    return result
