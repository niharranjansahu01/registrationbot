"""
Feature 1 - Player Profile

Implements the /profile command, showing a captain's or player's
registration details with a clean, premium-styled layout.
"""

import asyncio
import logging
from datetime import datetime

from telegram import Update
from telegram.ext import ContextTypes

from database import database as db
from utils.formatting import md, DIVIDER

logger = logging.getLogger(__name__)

STATUS_EMOJI = {
    "Available": "🟢",
    "Unavailable": "🔴",
}


def _display_username(username) -> str:
    return f"@{md(username)}" if username else "N/A"


def _format_date(iso_string: str) -> str:
    """Turn an ISO 8601 timestamp into 'DD Month YYYY'. Falls back gracefully."""
    try:
        dt = datetime.fromisoformat(iso_string)
        return dt.strftime("%d %B %Y")
    except (ValueError, TypeError):
        return "Unknown"


def _build_captain_profile(captain) -> str:
    return (
        f"{DIVIDER} 🏏 *PLAYER PROFILE* {DIVIDER}\n"
        f"👤 Name: *{md(captain['full_name'])}*\n"
        f"🆔 Username: {_display_username(captain['username'])}\n"
        f"🔢 Telegram ID: `{captain['telegram_id']}`\n"
        f"👑 Role: *Captain*\n"
        f"🏆 Team: *{md(captain['team_name'])}*\n"
        f"🟢 Status: *Active*\n"
        f"📅 Registered: {_format_date(captain['registered_at'])}\n"
        f"{DIVIDER}"
    )


def _build_player_profile(player) -> str:
    status = player["status"]
    status_icon = STATUS_EMOJI.get(status, "🟢")
    return (
        f"{DIVIDER} 🏏 *PLAYER PROFILE* {DIVIDER}\n"
        f"👤 Name: *{md(player['full_name'])}*\n"
        f"🆔 Username: {_display_username(player['username'])}\n"
        f"🔢 Telegram ID: `{player['telegram_id']}`\n"
        f"🏏 Role: *Player*\n"
        f"⚡ Category: *{md(player['category'])}*\n"
        f"{status_icon} Status: *{md(status)}*\n"
        f"📅 Registered: {_format_date(player['registered_at'])}\n"
        f"{DIVIDER}"
    )


async def profile_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user

    captain = await asyncio.to_thread(db.get_captain, user.id)
    if captain:
        await update.message.reply_text(_build_captain_profile(captain), parse_mode="Markdown")
        return

    player = await asyncio.to_thread(db.get_player, user.id)
    if player:
        await update.message.reply_text(_build_player_profile(player), parse_mode="Markdown")
        return

    await update.message.reply_text(
        "⚠️ *You are not registered yet.*\nUse /register to sign up as a Captain or a Player.",
        parse_mode="Markdown",
    )
