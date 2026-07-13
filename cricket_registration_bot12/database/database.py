"""
SQLite persistence layer for the Cricket Registration Bot.

All functions here are synchronous (sqlite3 is a blocking library).
Handlers call them through `asyncio.to_thread()` so the bot's event loop
is never blocked by disk I/O.
"""

import sqlite3
import logging
import os
from contextlib import contextmanager
from datetime import datetime, timezone

from config import DATABASE_PATH, STARTING_COINS

logger = logging.getLogger(__name__)


@contextmanager
def get_connection():
    """Yield a SQLite connection with sane defaults; commits/closes automatically."""
    db_dir = os.path.dirname(DATABASE_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row["name"] == column for row in rows)


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    """Add a column to an existing table if it isn't there yet (simple migration)."""
    if not _column_exists(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")
        logger.info("Migrated table '%s': added column '%s'.", table, column)


def init_db() -> None:
    """Create tables if they don't exist yet, and run lightweight migrations."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS captains (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id   INTEGER NOT NULL UNIQUE,
                username      TEXT,
                full_name     TEXT NOT NULL,
                team_name     TEXT NOT NULL,
                registered_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS players (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id   INTEGER NOT NULL UNIQUE,
                username      TEXT,
                full_name     TEXT NOT NULL,
                category      TEXT NOT NULL,
                status        TEXT NOT NULL DEFAULT 'Available',
                registered_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auction_results (
                id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                sequence              INTEGER NOT NULL,
                player_telegram_id    INTEGER NOT NULL,
                player_name           TEXT NOT NULL,
                category              TEXT NOT NULL,
                captain_telegram_id   INTEGER,
                team_name             TEXT,
                price                 INTEGER,
                status                TEXT NOT NULL,
                created_at            TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auction_state (
                id                      INTEGER PRIMARY KEY CHECK (id = 1),
                status                  TEXT NOT NULL DEFAULT 'idle',
                current_player_id       INTEGER,
                highest_bid             INTEGER,
                highest_bidder_id       INTEGER,
                remaining_seconds       INTEGER,
                phase_started_at        TEXT,
                chat_id                 INTEGER,
                message_id              INTEGER,
                sequence                INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO auction_state (id, status, sequence) VALUES (1, 'idle', 0)"
        )

        # Bid history log: every bid placed, on every player, in order.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bid_log (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                sequence            INTEGER NOT NULL,
                player_telegram_id  INTEGER NOT NULL,
                captain_telegram_id INTEGER NOT NULL,
                amount              INTEGER NOT NULL,
                is_auto             INTEGER NOT NULL DEFAULT 0,
                created_at          TEXT NOT NULL
            )
            """
        )

        # Auto-bid (proxy bidding): a captain's standing max bid for one
        # specific player. Cleared once that player is resolved.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auto_bids (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                player_telegram_id  INTEGER NOT NULL,
                captain_telegram_id INTEGER NOT NULL,
                max_amount          INTEGER NOT NULL,
                UNIQUE(player_telegram_id, captain_telegram_id)
            )
            """
        )

        # Lightweight migrations for installs created before Feature 10 (approval workflow).
        _ensure_column(conn, "captains", "approval_status", "approval_status TEXT NOT NULL DEFAULT 'Approved'")
        _ensure_column(conn, "players", "approval_status", "approval_status TEXT NOT NULL DEFAULT 'Approved'")

        # Migrations for the auction system.
        _ensure_column(conn, "captains", "coins", f"coins INTEGER NOT NULL DEFAULT {STARTING_COINS}")
        _ensure_column(conn, "players", "auction_status", "auction_status TEXT NOT NULL DEFAULT 'Pending'")

        # Default registration state: open.
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('registration_open', '1')"
        )

    logger.info("Database initialized at '%s'.", DATABASE_PATH)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------
# Registration checks
# ---------------------------------------------------------------------
def is_registered(telegram_id: int) -> bool:
    """Return True if the user already exists as a captain OR a player."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM captains WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if row:
            return True
        row = conn.execute(
            "SELECT 1 FROM players WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        return row is not None


# ---------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------
def add_captain(telegram_id: int, username: str, full_name: str, team_name: str) -> bool:
    """Insert a new captain record. Returns False if telegram_id is already registered."""
    try:
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO captains (telegram_id, username, full_name, team_name, registered_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (telegram_id, username, full_name, team_name, _now_iso()),
            )
        return True
    except sqlite3.IntegrityError:
        logger.warning("Duplicate captain registration attempt for telegram_id=%s.", telegram_id)
        return False
    except sqlite3.Error:
        logger.exception("Database error while adding captain telegram_id=%s.", telegram_id)
        raise


def add_player(telegram_id: int, username: str, full_name: str, category: str) -> bool:
    """Insert a new player record. Returns False if telegram_id is already registered."""
    try:
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO players (telegram_id, username, full_name, category, status, registered_at)
                VALUES (?, ?, ?, ?, 'Available', ?)
                """,
                (telegram_id, username, full_name, category, _now_iso()),
            )
        return True
    except sqlite3.IntegrityError:
        logger.warning("Duplicate player registration attempt for telegram_id=%s.", telegram_id)
        return False
    except sqlite3.Error:
        logger.exception("Database error while adding player telegram_id=%s.", telegram_id)
        raise


# ---------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------
def get_captain(telegram_id: int):
    """Fetch a single captain row by telegram_id, or None."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM captains WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()


def get_player(telegram_id: int):
    """Fetch a single player row by telegram_id, or None."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM players WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()


def get_all_captains():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM captains ORDER BY registered_at").fetchall()


def get_all_players():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM players ORDER BY registered_at").fetchall()


# ---------------------------------------------------------------------
# Update (Feature 2 - Edit Profile)
# ---------------------------------------------------------------------
def update_captain_team_name(telegram_id: int, new_team_name: str) -> bool:
    """Update a captain's team name. Returns False if the captain doesn't exist."""
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE captains SET team_name = ? WHERE telegram_id = ?",
            (new_team_name, telegram_id),
        )
        return cursor.rowcount > 0


def update_player_full_name(telegram_id: int, new_full_name: str) -> bool:
    """Update a player's full name. Returns False if the player doesn't exist."""
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE players SET full_name = ? WHERE telegram_id = ?",
            (new_full_name, telegram_id),
        )
        return cursor.rowcount > 0


def update_player_category(telegram_id: int, new_category: str) -> bool:
    """Update a player's category. Returns False if the player doesn't exist."""
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE players SET category = ? WHERE telegram_id = ?",
            (new_category, telegram_id),
        )
        return cursor.rowcount > 0


# ---------------------------------------------------------------------
# Delete (Feature 10 - Admin Panel)
# ---------------------------------------------------------------------
def delete_captain(telegram_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM captains WHERE telegram_id = ?", (telegram_id,))
        return cursor.rowcount > 0


def delete_player(telegram_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM players WHERE telegram_id = ?", (telegram_id,))
        return cursor.rowcount > 0


def delete_registration(telegram_id: int) -> str | None:
    """Delete a user's registration from whichever table they're in.

    Returns 'captain', 'player', or None if the user wasn't found in either.
    """
    if delete_captain(telegram_id):
        return "captain"
    if delete_player(telegram_id):
        return "player"
    return None


# ---------------------------------------------------------------------
# Approve / Reject (Feature 10 - Admin Panel)
# ---------------------------------------------------------------------
def set_approval_status(telegram_id: int, status: str) -> str | None:
    """Set approval_status ('Approved' or 'Rejected') on whichever table the
    user belongs to. Returns 'captain', 'player', or None if not found.
    """
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE captains SET approval_status = ? WHERE telegram_id = ?",
            (status, telegram_id),
        )
        if cursor.rowcount > 0:
            return "captain"

        cursor = conn.execute(
            "UPDATE players SET approval_status = ? WHERE telegram_id = ?",
            (status, telegram_id),
        )
        if cursor.rowcount > 0:
            return "player"

    return None


# ---------------------------------------------------------------------
# Statistics (Feature 9)
# ---------------------------------------------------------------------
def count_players_by_category() -> dict:
    """Return {category_label: count} for all players."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM players GROUP BY category"
        ).fetchall()
        return {row["category"]: row["cnt"] for row in rows}


def count_captains() -> int:
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM captains").fetchone()
        return row["cnt"] if row else 0


def count_players() -> int:
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM players").fetchone()
        return row["cnt"] if row else 0


# ---------------------------------------------------------------------
# Settings (Feature 4 - Registration Open/Close)
# ---------------------------------------------------------------------
def get_setting(key: str, default: str | None = None) -> str | None:
    with get_connection() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )


def is_registration_open() -> bool:
    return get_setting("registration_open", "1") == "1"


def set_registration_open(is_open: bool) -> None:
    set_setting("registration_open", "1" if is_open else "0")


# ---------------------------------------------------------------------
# Auction: player queue
# ---------------------------------------------------------------------
def get_next_pending_player():
    """Next approved player, in registration order, not yet auctioned."""
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT * FROM players
            WHERE approval_status = 'Approved' AND auction_status = 'Pending'
            ORDER BY registered_at ASC
            LIMIT 1
            """
        ).fetchone()


def count_pending_players() -> int:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM players
            WHERE approval_status = 'Approved' AND auction_status = 'Pending'
            """
        ).fetchone()
        return row["cnt"] if row else 0


def mark_player_auction_status(telegram_id: int, status: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE players SET auction_status = ? WHERE telegram_id = ?",
            (status, telegram_id),
        )


# ---------------------------------------------------------------------
# Auction: captain coins
# ---------------------------------------------------------------------
def get_captain_coins(telegram_id: int):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT coins FROM captains WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        return row["coins"] if row else None


def deduct_captain_coins(telegram_id: int, amount: int) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE captains SET coins = coins - ? WHERE telegram_id = ?",
            (amount, telegram_id),
        )


def get_all_captains_with_coins():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM captains ORDER BY registered_at").fetchall()


# ---------------------------------------------------------------------
# Auction: state (single row, id = 1)
# ---------------------------------------------------------------------
def get_auction_state():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM auction_state WHERE id = 1").fetchone()


def update_auction_state(**fields) -> None:
    """Update arbitrary columns on the single auction_state row."""
    if not fields:
        return
    columns = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values())
    with get_connection() as conn:
        conn.execute(f"UPDATE auction_state SET {columns} WHERE id = 1", values)


def reset_auction_state(status: str = "idle") -> None:
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE auction_state SET
                status = ?,
                current_player_id = NULL,
                highest_bid = NULL,
                highest_bidder_id = NULL,
                remaining_seconds = NULL,
                phase_started_at = NULL,
                chat_id = NULL,
                message_id = NULL
            WHERE id = 1
            """,
            (status,),
        )


# ---------------------------------------------------------------------
# Auction: results / history
# ---------------------------------------------------------------------
def add_auction_result(
    sequence: int,
    player_telegram_id: int,
    player_name: str,
    category: str,
    status: str,
    captain_telegram_id=None,
    team_name=None,
    price=None,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO auction_results
                (sequence, player_telegram_id, player_name, category,
                 captain_telegram_id, team_name, price, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sequence, player_telegram_id, player_name, category,
                captain_telegram_id, team_name, price, status, _now_iso(),
            ),
        )


def get_auction_history():
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM auction_results ORDER BY sequence ASC"
        ).fetchall()


def get_unsold_results():
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM auction_results WHERE status = 'Unsold' ORDER BY sequence ASC"
        ).fetchall()


def get_squad(captain_telegram_id: int):
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT * FROM auction_results
            WHERE captain_telegram_id = ? AND status = 'Sold'
            ORDER BY sequence ASC
            """,
            (captain_telegram_id,),
        ).fetchall()


def get_captain_by_team_name(team_name: str):
    """Case-insensitive exact match on team name."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM captains WHERE LOWER(team_name) = LOWER(?)",
            (team_name,),
        ).fetchone()


def get_sold_result_for_player(player_telegram_id: int):
    """The auction_results row for a player who has been sold, or None."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM auction_results WHERE player_telegram_id = ? AND status = 'Sold'",
            (player_telegram_id,),
        ).fetchone()


# ---------------------------------------------------------------------
# Auction: bid history log
# ---------------------------------------------------------------------
def add_bid_log(sequence: int, player_telegram_id: int, captain_telegram_id: int,
                 amount: int, is_auto: bool = False) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO bid_log (sequence, player_telegram_id, captain_telegram_id, amount, is_auto, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (sequence, player_telegram_id, captain_telegram_id, amount, 1 if is_auto else 0, _now_iso()),
        )


def get_bid_log_for_player(player_telegram_id: int, sequence: int):
    """All bids for one player's auction round, oldest first."""
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT * FROM bid_log
            WHERE player_telegram_id = ? AND sequence = ?
            ORDER BY id ASC
            """,
            (player_telegram_id, sequence),
        ).fetchall()


# ---------------------------------------------------------------------
# Auction: auto-bid (proxy bidding)
# ---------------------------------------------------------------------
def set_auto_bid(player_telegram_id: int, captain_telegram_id: int, max_amount: int) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO auto_bids (player_telegram_id, captain_telegram_id, max_amount)
            VALUES (?, ?, ?)
            ON CONFLICT(player_telegram_id, captain_telegram_id) DO UPDATE SET max_amount = excluded.max_amount
            """,
            (player_telegram_id, captain_telegram_id, max_amount),
        )


def get_auto_bids_for_player(player_telegram_id: int):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM auto_bids WHERE player_telegram_id = ?",
            (player_telegram_id,),
        ).fetchall()


def clear_auto_bids_for_player(player_telegram_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM auto_bids WHERE player_telegram_id = ?", (player_telegram_id,))


# ---------------------------------------------------------------------
# Auction: stats & undo-sale (admin safety net)
# ---------------------------------------------------------------------
def get_auction_stats():
    """Aggregate stats across all Sold results: total revenue, average
    price, the single highest sale, and the biggest-spending captain."""
    with get_connection() as conn:
        totals = conn.execute(
            """
            SELECT COUNT(*) AS sold_count, COALESCE(SUM(price), 0) AS total_revenue,
                   COALESCE(AVG(price), 0) AS avg_price
            FROM auction_results WHERE status = 'Sold'
            """
        ).fetchone()

        highest_sale = conn.execute(
            """
            SELECT * FROM auction_results WHERE status = 'Sold'
            ORDER BY price DESC LIMIT 1
            """
        ).fetchone()

        top_spender = conn.execute(
            """
            SELECT team_name, captain_telegram_id, SUM(price) AS spent, COUNT(*) AS players_bought
            FROM auction_results WHERE status = 'Sold'
            GROUP BY captain_telegram_id
            ORDER BY spent DESC LIMIT 1
            """
        ).fetchone()

        unsold_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM auction_results WHERE status = 'Unsold'"
        ).fetchone()

        return {
            "sold_count": totals["sold_count"],
            "total_revenue": totals["total_revenue"],
            "avg_price": totals["avg_price"],
            "highest_sale": highest_sale,
            "top_spender": top_spender,
            "unsold_count": unsold_count["cnt"] if unsold_count else 0,
        }


def get_last_sold_result():
    """Most recent Sold row (highest id), or None."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM auction_results WHERE status = 'Sold' ORDER BY id DESC LIMIT 1"
        ).fetchone()


def refund_captain_coins(telegram_id: int, amount: int) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE captains SET coins = coins + ? WHERE telegram_id = ?",
            (amount, telegram_id),
        )


def delete_auction_result(result_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM auction_results WHERE id = ?", (result_id,))
