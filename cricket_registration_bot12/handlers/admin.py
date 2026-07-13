"""
Admin-only commands:
  Feature 4  - /openregistration, /closeregistration
  Feature 9  - /players (registration statistics)
  Feature 10 - /approve, /reject, /deleteplayer, /exportplayers
"""

import asyncio
import csv
import functools
import io
import logging
import os
import tempfile
from datetime import datetime

from telegram import Update
from telegram.ext import ContextTypes, CommandHandler

from database import database as db
from config import ADMIN_IDS
from utils.formatting import md, header, DIVIDER

logger = logging.getLogger(__name__)

NOT_AUTHORIZED_MSG = (
    f"{header('❌ ACCESS DENIED')}\n"
    "You are not authorized to use this command."
)

CATEGORY_ICON_LABELS = {
    "🏏 Batter": "🏏 Batters",
    "🎯 Bowler": "🎯 Bowlers",
    "⚡ All Rounder": "⚡ All Rounders",
    "🧤 Wicket Keeper": "🧤 Wicket Keepers",
}
CATEGORY_ORDER = list(CATEGORY_ICON_LABELS.keys())


def admin_only(handler):
    """Decorator: reject the command if the caller isn't a configured admin."""

    @functools.wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not ADMIN_IDS or user.id not in ADMIN_IDS:
            await update.message.reply_text(NOT_AUTHORIZED_MSG, parse_mode="Markdown")
            return
        return await handler(update, context)

    return wrapper


# ---------------------------------------------------------------------
# Feature 4 - Registration Open / Close
# ---------------------------------------------------------------------
@admin_only
async def open_registration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await asyncio.to_thread(db.set_registration_open, True)
    text = (
        f"{header('✅ REGISTRATION OPENED')}\n"
        "New users can now register with /register."
    )
    await update.message.reply_text(text, parse_mode="Markdown")


@admin_only
async def close_registration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await asyncio.to_thread(db.set_registration_open, False)
    text = (
        f"{header('🔒 REGISTRATION CLOSED')}\n"
        "New sign-ups are now paused."
    )
    await update.message.reply_text(text, parse_mode="Markdown")


# ---------------------------------------------------------------------
# Feature 9 - Registration Statistics
# ---------------------------------------------------------------------
@admin_only
async def players_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    category_counts = await asyncio.to_thread(db.count_players_by_category)
    captain_count = await asyncio.to_thread(db.count_captains)
    player_count = await asyncio.to_thread(db.count_players)

    lines = [f"*📊 REGISTRATION STATISTICS*", DIVIDER]
    for label in CATEGORY_ORDER:
        count = category_counts.get(label, 0)
        icon_label = CATEGORY_ICON_LABELS[label]
        lines.append(f"{icon_label}: *{count}*")
    lines.append(f"👑 Captains: *{captain_count}*")
    lines.append(DIVIDER)
    lines.append(f"🏆 Total Registered: *{captain_count + player_count}*")
    lines.append(DIVIDER)

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------------------------------------------------------------------
# Feature 10 - Admin Panel: approve / reject / delete / export
# ---------------------------------------------------------------------
def _parse_user_id(context: ContextTypes.DEFAULT_TYPE) -> int | None:
    if not context.args:
        return None
    try:
        return int(context.args[0])
    except ValueError:
        return None


@admin_only
async def approve_registration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target_id = _parse_user_id(context)
    if target_id is None:
        await update.message.reply_text("⚠️ Usage: `/approve <user_id>`", parse_mode="Markdown")
        return

    result = await asyncio.to_thread(db.set_approval_status, target_id, "Approved")
    if result is None:
        await update.message.reply_text(f"⚠️ No registration found for user ID `{target_id}`.", parse_mode="Markdown")
        return

    text = (
        f"{header('✅ REGISTRATION APPROVED')}\n"
        f"User ID: `{target_id}`\n"
        f"Role: *{md(result.capitalize())}*"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


@admin_only
async def reject_registration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target_id = _parse_user_id(context)
    if target_id is None:
        await update.message.reply_text("⚠️ Usage: `/reject <user_id>`", parse_mode="Markdown")
        return

    result = await asyncio.to_thread(db.set_approval_status, target_id, "Rejected")
    if result is None:
        await update.message.reply_text(f"⚠️ No registration found for user ID `{target_id}`.", parse_mode="Markdown")
        return

    text = (
        f"{header('🚫 REGISTRATION REJECTED')}\n"
        f"User ID: `{target_id}`\n"
        f"Role: *{md(result.capitalize())}*"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


@admin_only
async def delete_player_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target_id = _parse_user_id(context)
    if target_id is None:
        await update.message.reply_text("⚠️ Usage: `/deleteplayer <user_id>`", parse_mode="Markdown")
        return

    result = await asyncio.to_thread(db.delete_registration, target_id)
    if result is None:
        await update.message.reply_text(f"⚠️ No registration found for user ID `{target_id}`.", parse_mode="Markdown")
        return

    text = (
        f"{header('🗑️ REGISTRATION REMOVED')}\n"
        f"User ID: `{target_id}`\n"
        f"Role: *{md(result.capitalize())}*"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


@admin_only
async def export_players(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    captains = await asyncio.to_thread(db.get_all_captains)
    players = await asyncio.to_thread(db.get_all_players)

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "role", "telegram_id", "username", "full_name",
        "team_name_or_category", "status", "approval_status", "registered_at",
    ])
    for c in captains:
        writer.writerow([
            "Captain", c["telegram_id"], c["username"] or "", c["full_name"],
            c["team_name"], "Active", c["approval_status"], c["registered_at"],
        ])
    for p in players:
        writer.writerow([
            "Player", p["telegram_id"], p["username"] or "", p["full_name"],
            p["category"], p["status"], p["approval_status"], p["registered_at"],
        ])

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"registrations_{timestamp}.csv"

    with tempfile.TemporaryDirectory() as tmp_dir:
        filepath = os.path.join(tmp_dir, filename)
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            f.write(buffer.getvalue())

        with open(filepath, "rb") as f:
            caption = (
                f"{header('📄 EXPORT COMPLETE')}\n"
                f"Exported *{len(captains) + len(players)}* total registrations."
            )
            await update.message.reply_document(
                document=f,
                filename=filename,
                caption=caption,
                parse_mode="Markdown",
            )


def get_admin_handlers() -> list:
    """Returns the list of CommandHandlers for all admin-only commands."""
    return [
        CommandHandler("openregistration", open_registration),
        CommandHandler("closeregistration", close_registration),
        CommandHandler("players", players_stats),
        CommandHandler("approve", approve_registration),
        CommandHandler("reject", reject_registration),
        CommandHandler("deleteplayer", delete_player_command),
        CommandHandler("exportplayers", export_players),
    ]
