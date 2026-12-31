import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import NamedTuple

# バージョン管理要定数
SCHEMA_VERSION = 1
# マッチング候補としての待機時間
WAITING_SECONDS = 48 * 60 * 60
# グループメンバーの許容範囲人数
MIN_GROUP_SIZE = 4
MAX_GROUP_SIZE = 6
# 1人につき、グループ所属は2つまで。
MAX_ACTIVE_GROUPS = 2
# チャンネル名の文字数制限
MAX_INTEREST_NAME_LENGTH = 20

class Interest(NamedTuple):
    id: int
    name: str

# 趣味の新規作成において、IDと作成がうまくいったかを表す。
class InterestRegistration(NamedTuple):
    interest_id: int
    created: bool

# 仮確保中のユーザー情報をまとめたもの。
class PendingGroup(NamedTuple):
    id: int
    interest_id: int
    user_ids: tuple[str, ...]


@contextmanager
def _write_transaction(database: sqlite3.Connection) -> Iterator[None]:
    # 候補や空き枠を読み取る前に書き込みを直列化する。
    database.execute("BEGIN IMMEDIATE")
    with database:
        yield


def _initialize(database: sqlite3.Connection) -> None:
    database.execute("PRAGMA foreign_keys = ON")
    version = database.execute("PRAGMA user_version").fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    if version != 0:
        raise ValueError(f"未対応のDBスキーマバージョンです ({version})")

    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    database.executescript(schema)
    with _write_transaction(database):
        request_columns = {
            row[1] for row in database.execute("PRAGMA table_info(participation_requests)")
        }
        if "requested_at" not in request_columns:
            database.execute(
                "ALTER TABLE participation_requests ADD COLUMN requested_at INTEGER NOT NULL DEFAULT 0"
            )
            # 旧試作には受付時刻がないため、移行時刻を記録する。
            database.execute(
                "UPDATE participation_requests SET requested_at = ?", (int(time.time()),)
            )

        group_columns = {row[1] for row in database.execute("PRAGMA table_info(exchange_groups)")}
        if "status" not in group_columns:
            database.execute(
                """
                ALTER TABLE exchange_groups ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'confirmed', 'cancelled'))
                """
            )
            database.execute(
                "UPDATE exchange_groups SET status = 'confirmed' WHERE discord_channel_id IS NOT NULL"
            )

        database.execute("CREATE UNIQUE INDEX IF NOT EXISTS interests_name ON interests (name)")
        database.execute(
            "CREATE INDEX IF NOT EXISTS group_memberships_user ON group_memberships (user_id)"
        )
        database.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


@contextmanager
def open_database(path: str | Path) -> Iterator[sqlite3.Connection]:
    """SQLiteを開き、必要に応じてテーブルを初期化する。"""
    with closing(sqlite3.connect(path)) as database:
        _initialize(database)
        yield database

def register_user(database: sqlite3.Connection, user_id: str) -> None:
    with database:
        database.execute("INSERT INTO users (id) VALUES (?) ON CONFLICT (id) DO NOTHING", (user_id,))


def create_interest(
    database: sqlite3.Connection, name: str, *, created_by_user_id: str | None = None
) -> InterestRegistration:
    name = name.strip()
    if not name:
        raise ValueError("趣味名を入力してください")
    if len(name) > MAX_INTEREST_NAME_LENGTH:
        raise ValueError("20文字以内で入力して下さい。")

    with _write_transaction(database):
        existing = database.execute("SELECT id FROM interests WHERE name = ?", (name,)).fetchone()
        if existing is not None:
            return InterestRegistration(existing[0], False)
        created = database.execute(
            "SELECT id FROM interests WHERE created_by_user_id = ?", (created_by_user_id,)
        ).fetchone()
        if created is not None:
            raise ValueError("新しい趣味の選択肢を作れるのは1人につき1つまでです")
        cursor = database.execute(
            "INSERT INTO interests (name, created_by_user_id) VALUES (?, ?)",
            (name, created_by_user_id),
        )
        interest_id = cursor.lastrowid
        assert interest_id is not None
        return InterestRegistration(interest_id, True)

# 全員向けの選択肢のリストを返す。
def list_interests(database: sqlite3.Connection) -> list[Interest]:
    rows = database.execute("SELECT id, name FROM interests ORDER BY id")
    return [Interest(*row) for row in rows]

# ユーザーと選んだ趣味のペアを保存する。
def select_interest(database: sqlite3.Connection, user_id: str, interest_id: int) -> None:
    with database:
        database.execute(
            """
            INSERT INTO user_interests (user_id, interest_id) VALUES (?, ?)
            ON CONFLICT (user_id, interest_id) DO NOTHING
            """,
            (user_id, interest_id),
        )

# ユーザーが選んだ趣味を読む。
def list_user_interests(database: sqlite3.Connection, user_id: str) -> list[Interest]:
    rows = database.execute(
        """
        SELECT i.id, i.name FROM interests AS i
        JOIN user_interests AS ui ON ui.interest_id = i.id
        WHERE ui.user_id = ? ORDER BY i.id
        """,
        (user_id,),
    )
    return [Interest(*row) for row in rows]

# 受付時刻の保存に加えて、参加希望を保存。
def request_participation(database: sqlite3.Connection, user_id: str, interest_id: int) -> int:
    """初回の受付時刻をUNIX秒で返す。再送時も同じ時刻を返す。"""
    with _write_transaction(database):
        database.execute(
            """
            INSERT INTO participation_requests (user_id, interest_id, requested_at) VALUES (?, ?, ?)
            ON CONFLICT (user_id, interest_id) DO NOTHING
            """,
            (user_id, interest_id, int(time.time())),
        )
        return database.execute(
            "SELECT requested_at FROM participation_requests WHERE user_id = ? AND interest_id = ?",
            (user_id, interest_id),
        ).fetchone()[0]

# まだグループに配属されていない人を返す。
def waiting_users(database: sqlite3.Connection, interest_id: int) -> list[str]:
    """指定された趣味で、候補として扱える利用者を受付順に返す。"""
    rows = database.execute(
        """
        SELECT request.user_id
        FROM participation_requests AS request
        WHERE request.interest_id = ? AND request.requested_at > ?
          AND NOT EXISTS (
              SELECT 1 FROM group_memberships AS member
              JOIN exchange_groups AS grp ON grp.id = member.group_id
              WHERE member.user_id = request.user_id
                AND grp.interest_id = request.interest_id AND grp.status = 'pending'
          )
          AND (
              SELECT COUNT(*) FROM group_memberships AS member
              JOIN exchange_groups AS grp ON grp.id = member.group_id
              WHERE member.user_id = request.user_id AND grp.status IN ('pending', 'confirmed')
          ) < ?
        ORDER BY request.requested_at, request.user_id
        """,
        (interest_id, int(time.time()) - WAITING_SECONDS, MAX_ACTIVE_GROUPS),
    )
    return [user_id for (user_id,) in rows]

# 引数として受け取ったメンバーと同じグループに属したことがあるユーザーIDを返す。交流済みの判定に利用。
def previous_group_mates(database: sqlite3.Connection, user_id: str) -> list[str]:
    rows = database.execute(
        """
        SELECT DISTINCT other.user_id FROM group_memberships AS own
        JOIN exchange_groups AS grp ON grp.id = own.group_id
        JOIN group_memberships AS other ON other.group_id = own.group_id
        WHERE own.user_id = ? AND grp.status = 'confirmed' AND other.user_id != own.user_id
        ORDER BY other.user_id
        """,
        (user_id,),
    )
    return [other_id for (other_id,) in rows]

# グループ候補者全員が、グループ配属に適切かを確認。メンバーをDBに保存。グループIDを返す。
def reserve_group(database: sqlite3.Connection, interest_id: int, user_ids: Sequence[str]) -> int:
    members = tuple(user_ids)
    if not MIN_GROUP_SIZE <= len(members) <= MAX_GROUP_SIZE or len(set(members)) != len(members):
        raise ValueError("新規グループには重複のない4〜6人が必要です")

    with _write_transaction(database):
        eligible = set(waiting_users(database, interest_id))
        if not eligible.issuperset(members):
            raise ValueError("参加希望や所属枠の状態が変わりました。候補を取得し直してください")
        cursor = database.execute(
            "INSERT INTO exchange_groups (interest_id) VALUES (?)", (interest_id,)
        )
        group_id = cursor.lastrowid
        assert group_id is not None
        database.executemany(
            "INSERT INTO group_memberships (group_id, user_id) VALUES (?, ?)",
            [(group_id, user_id) for user_id in members],
        )
        return group_id

# まだ配属が確定されていないメンバーを一覧にする。
def pending_groups(database: sqlite3.Connection) -> list[PendingGroup]:
    rows = database.execute(
        """
        SELECT grp.id, grp.interest_id, member.user_id FROM exchange_groups AS grp
        JOIN group_memberships AS member ON member.group_id = grp.id
        WHERE grp.status = 'pending' ORDER BY grp.id, member.user_id
        """
    )
    members_by_group = {}
    for group_id, interest_id, user_id in rows:
        members_by_group.setdefault((group_id, interest_id), []).append(user_id)
    return [PendingGroup(*group, tuple(members)) for group, members in members_by_group.items()]

# 指定されたグループを探す。
def _group(database: sqlite3.Connection, group_id: int) -> tuple[int, str, str | None]:
    row = database.execute(
        "SELECT interest_id, status, discord_channel_id FROM exchange_groups WHERE id = ?", (group_id,)
    ).fetchone()
    if row is None:
        raise ValueError("指定されたグループがありません")
    return row

# 所属の確定。参加希望の削除を行う。
def confirm_group(database: sqlite3.Connection, group_id: int, channel_id: str) -> None:
    if not channel_id:
        raise ValueError("DiscordチャンネルIDが必要です")

    with _write_transaction(database):
        interest_id, status, existing_channel_id = _group(database, group_id)
        if status == "confirmed" and existing_channel_id == channel_id:
            return
        if status != "pending":
            raise ValueError("仮確保中のグループだけを確定できます")
        database.execute(
            "UPDATE exchange_groups SET status = 'confirmed', discord_channel_id = ? WHERE id = ?",
            (channel_id, group_id),
        )
        database.execute(
            """
            DELETE FROM participation_requests WHERE interest_id = ? AND user_id IN (
                SELECT user_id FROM group_memberships WHERE group_id = ?
            )
            """,
            (interest_id, group_id),
        )


def release_group(database: sqlite3.Connection, group_id: int) -> None:
    """チャンネルが作成されなかったと確認できた場合に仮確保を解除する。"""
    with _write_transaction(database):
        _, status, _ = _group(database, group_id)
        if status == "cancelled":
            return
        if status != "pending":
            raise ValueError("仮確保中のグループだけを解除できます")
        database.execute("DELETE FROM group_memberships WHERE group_id = ?", (group_id,))
        database.execute("UPDATE exchange_groups SET status = 'cancelled' WHERE id = ?", (group_id,))
