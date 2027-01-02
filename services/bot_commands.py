# Discordのコマンドから呼ぶ処理（Issue #3 / FR-01・FR-02）
#
# Discordとのやり取り（bot.py）と分けて、ここでは
#   ・たくさんの趣味登録（hobby_registration.py）と、だいさんの共通DBを呼ぶ
#   ・利用者に返す文章を作る
# だけを行う。Discordにつながなくてもテストできるようにするため。

import sqlite3

from prototypes.sqlite import database as store
from services import hobby_registration as hobbies


def hobby_list_message(db: sqlite3.Connection) -> str:
    """/趣味一覧：選べる趣味を番号付きで返す。"""
    items = hobbies.list_hobbies(db)
    if not items:
        return "まだ趣味が登録されていません。"
    lines = ["選べる趣味です。/趣味登録 で選んでください。"]
    lines += [f"・{item.name}" for item in items]
    return "\n".join(lines)


def select_hobby_message(db: sqlite3.Connection, user_id: str, interest_id: int) -> str:
    """/趣味登録：一覧から選んだ趣味を登録する。"""
    try:
        hobbies.select_hobby(db, user_id, interest_id)
    except ValueError as error:
        return f"登録できませんでした：{error}"
    return f"「{_name(db, interest_id)}」を登録しました。交流したいときは /参加 を使ってください。"


def add_hobby_message(db: sqlite3.Connection, user_id: str, name: str) -> str:
    """/趣味追加：一覧にない趣味を自分で追加する（1人1つまで、20文字以内）。"""
    try:
        result = hobbies.add_hobby(db, user_id, name)
    except ValueError as error:
        return f"追加できませんでした：{error}"
    if result.created:
        return f"新しい趣味「{_name(db, result.interest_id)}」を追加して、登録しました。"
    return f"「{_name(db, result.interest_id)}」はすでにあったので、それを登録しました。"


def my_hobbies_message(db: sqlite3.Connection, user_id: str) -> str:
    """/自分の趣味：登録済みの趣味を返す。"""
    items = store.list_user_interests(db, user_id)
    if not items:
        return "まだ趣味を登録していません。/趣味登録 で選んでください。"
    return "登録している趣味：" + "、".join(item.name for item in items)


def join_message(db: sqlite3.Connection, user_id: str, interest_id: int) -> str:
    """/参加：登録済みの趣味で、交流への参加を希望する。"""
    if not any(item.id == interest_id for item in store.list_user_interests(db, user_id)):
        return "その趣味はまだ登録していません。先に /趣味登録 で選んでください。"
    store.request_participation(db, user_id, interest_id)
    waiting = store.waiting_users(db, interest_id)
    name = _name(db, interest_id)
    if user_id not in waiting:
        # 仮確保中、または所属グループが上限（2つ）に達している
        return f"「{name}」の参加希望を受け付けました。今は新しいグループに入れない状態です。"
    return (
        f"「{name}」の参加希望を受け付けました。"
        f"今の待機人数は{len(waiting)}人です（{store.MIN_GROUP_SIZE}人そろうとグループができます）。"
    )


def user_hobby_choices(db: sqlite3.Connection, user_id: str, current: str) -> list[store.Interest]:
    """/参加 の入力候補：本人が登録した趣味のうち、入力中の文字を含むもの。"""
    return [item for item in store.list_user_interests(db, user_id) if current in item.name][:25]


def hobby_choices(db: sqlite3.Connection, current: str) -> list[store.Interest]:
    """/趣味登録 の入力候補：全員が選べる趣味のうち、入力中の文字を含むもの。"""
    return [item for item in hobbies.list_hobbies(db) if current in item.name][:25]


def _name(db: sqlite3.Connection, interest_id: int) -> str:
    for item in store.list_interests(db):
        if item.id == interest_id:
            return item.name
    return "（不明な趣味）"
