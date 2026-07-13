"""
Force-Subscribe gate.

Right after /start, a user must join the configured group AND channel
before /register is unlocked. This module holds:
  - the membership-check helper (Telegram getChatMember)
  - the "Join Group / Join Channel / I've Joined" keyboard
  - the callback handler behind the "I've Joined" button
  - the shared welcome / join-required message bodies, so
    handlers/registration.py can reuse them without duplicating text.
"""

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes

from config import (
    FORCE_SUB_CHANNEL_ID,
    FORCE_SUB_CHANNEL_LINK,
    FORCE_SUB_GROUP_ID,
    FORCE_SUB_GROUP_LINK,
)
from utils.formatting import DIVIDER, header

logger = logging.getLogger(__name__)

CHECK_JOIN_CALLBACK = "fs_check_join"

# Telegram chat-member statuses that count as "still in the chat".
_MEMBER_STATUSES = {"member", "administrator", "creator", "restricted"}


def force_sub_enabled() -> bool:
    """True if at least one of group/channel force-sub is configured."""
    return bool(FORCE_SUB_GROUP_ID or FORCE_SUB_CHANNEL_ID)


async def _is_member(bot, chat_id: str, user_id: int) -> bool:
    """Checks membership for one chat. An unconfigured chat_id is treated
    as satisfied (i.e. that particular check is simply skipped)."""
    if not chat_id:
        return True
    try:
        member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
        return member.status in _MEMBER_STATUSES
    except TelegramError:
        logger.exception(
            "Could not verify membership for chat_id=%s user_id=%s "
            "(bot may not be an admin there, or the chat_id is wrong).",
            chat_id, user_id,
        )
        # Fail closed: if we can't verify, don't let the user through.
        return False


async def user_has_joined(bot, user_id: int) -> bool:
    """True only if the user satisfies every configured requirement."""
    group_ok = await _is_member(bot, FORCE_SUB_GROUP_ID, user_id)
    channel_ok = await _is_member(bot, FORCE_SUB_CHANNEL_ID, user_id)
    return group_ok and channel_ok


def join_keyboard() -> InlineKeyboardMarkup:
    rows = []
    if FORCE_SUB_GROUP_ID:
        rows.append([InlineKeyboardButton("👥 Join Group", url=FORCE_SUB_GROUP_LINK or "https://t.me")])
    if FORCE_SUB_CHANNEL_ID:
        rows.append([InlineKeyboardButton("📢 Join Channel", url=FORCE_SUB_CHANNEL_LINK or "https://t.me")])
    rows.append([InlineKeyboardButton("✅ I've Joined", callback_data=CHECK_JOIN_CALLBACK)])
    return InlineKeyboardMarkup(rows)


JOIN_REQUIRED_TEXT = (
    f"{header('🔒 JOIN REQUIRED')}\n"
    "Before you can register, please join our official Group and "
    "Channel below.\n\n"
    "Once you've joined both, tap *✅ I've Joined*."
)

WELCOME_TEXT = (
    f"{header('🏏 CRICKET REGISTRATION BOT')}\n"
    "👋 Welcome, champion!\n\n"
    "Get started with:\n"
    "🔹 /register — sign up as Captain or Player\n"
    "🔹 /profile — view your profile\n"
    "🔹 /editprofile — update your details\n\n"
    f"{DIVIDER}\n"
    "Let's build something great. 🏆"
)


async def check_join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the "✅ I've Joined" button tap."""
    query = update.callback_query
    user = query.from_user

    joined = await user_has_joined(context.bot, user.id)

    if joined:
        await query.answer("✅ Verified! You're in.")
        try:
            await query.edit_message_text(WELCOME_TEXT, parse_mode="Markdown")
        except Exception:
            logger.exception("Failed to edit message after successful join verification.")
    else:
        await query.answer(
            "❌ You haven't joined both the Group and Channel yet. Please join first, then tap again.",
            show_alert=True,
        )


def get_force_sub_handlers() -> list:
    return [CallbackQueryHandler(check_join_callback, pattern=f"^{CHECK_JOIN_CALLBACK}$")]
