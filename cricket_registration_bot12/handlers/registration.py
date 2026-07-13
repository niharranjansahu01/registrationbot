"""
Conversation handlers implementing captain and player registration.

Flow:
  /register
     -> CHOOSING_ROLE (inline buttons: Captain / Player)
         -> Captain path: AWAITING_TEAM_NAME (free text) -> save -> END
         -> Player path:  CHOOSING_CATEGORY (inline buttons) -> save -> END
"""

import asyncio
import logging

from telegram import Update, User
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
)

from database import database as db
from keyboards.register import (
    role_selection_keyboard,
    category_selection_keyboard,
    ROLE_CAPTAIN,
    ROLE_PLAYER,
    CATEGORY_LABELS,
)
from config import CAPTAIN_GROUP_ID, PLAYER_GROUP_ID
from handlers.force_sub import (
    force_sub_enabled,
    user_has_joined,
    join_keyboard,
    JOIN_REQUIRED_TEXT,
    WELCOME_TEXT,
)
from utils.formatting import md, header, mention, DIVIDER

logger = logging.getLogger(__name__)

# Conversation states
CHOOSING_ROLE, AWAITING_TEAM_NAME, CHOOSING_CATEGORY = range(3)

MAX_TEAM_NAME_LENGTH = 40

ALREADY_REGISTERED_MSG = (
    f"{header('❌ ALREADY REGISTERED')}\n"
    "You're all set! Use:\n"
    "🔹 /profile\n"
    "🔹 /editprofile\n\n"
    "instead of registering again."
)

REGISTRATION_CLOSED_MSG = (
    f"{header('🔒 REGISTRATION CLOSED')}\n"
    "Registration is currently closed.\n"
    "Please wait until an admin opens it again."
)


def _display_username(user: User) -> str:
    return f"@{md(user.username)}" if user.username else "N/A"


# ---------------------------------------------------------------------
# /start — simple welcome message pointing users to /register
# ---------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user

    if force_sub_enabled():
        joined = await user_has_joined(context.bot, user.id)
        if not joined:
            await update.message.reply_text(
                JOIN_REQUIRED_TEXT, parse_mode="Markdown", reply_markup=join_keyboard()
            )
            return

    await update.message.reply_text(WELCOME_TEXT, parse_mode="Markdown")


# ---------------------------------------------------------------------
# Entry point: /register
# ---------------------------------------------------------------------
async def register_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user

    if force_sub_enabled():
        joined = await user_has_joined(context.bot, user.id)
        if not joined:
            await update.message.reply_text(
                JOIN_REQUIRED_TEXT, parse_mode="Markdown", reply_markup=join_keyboard()
            )
            return ConversationHandler.END

    already_registered = await asyncio.to_thread(db.is_registered, user.id)
    if already_registered:
        await update.message.reply_text(ALREADY_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    registration_open = await asyncio.to_thread(db.is_registration_open)
    if not registration_open:
        await update.message.reply_text(REGISTRATION_CLOSED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    text = (
        f"{header('🏆 CRICKET REGISTRATION')}\n"
        "Choose how you'd like to join:"
    )
    await update.message.reply_text(
        text, parse_mode="Markdown", reply_markup=role_selection_keyboard()
    )
    return CHOOSING_ROLE


# ---------------------------------------------------------------------
# Role selection
# ---------------------------------------------------------------------
async def role_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    # Re-check registration status to guard against double-submits / races.
    already_registered = await asyncio.to_thread(db.is_registered, user.id)
    if already_registered:
        await query.edit_message_text(ALREADY_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    if query.data == ROLE_CAPTAIN:
        text = (
            f"{header('👑 CAPTAIN REGISTRATION')}\n"
            "Please type your *Team Name* below:"
        )
        await query.edit_message_text(text, parse_mode="Markdown")
        return AWAITING_TEAM_NAME

    if query.data == ROLE_PLAYER:
        text = (
            f"{header('🏏 PLAYER REGISTRATION')}\n"
            "Select your playing category:"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=category_selection_keyboard()
        )
        return CHOOSING_CATEGORY

    await query.edit_message_text("⚠️ Invalid selection. Please run /register again.")
    return ConversationHandler.END


# ---------------------------------------------------------------------
# Captain flow: team name entry
# ---------------------------------------------------------------------
async def captain_team_name_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    team_name = (update.message.text or "").strip()

    if not team_name:
        await update.message.reply_text("⚠️ Team name cannot be empty. Please type a valid team name:")
        return AWAITING_TEAM_NAME

    if len(team_name) > MAX_TEAM_NAME_LENGTH:
        await update.message.reply_text(
            f"⚠️ Team name is too long (max {MAX_TEAM_NAME_LENGTH} characters). Please try again:"
        )
        return AWAITING_TEAM_NAME

    try:
        success = await asyncio.to_thread(
            db.add_captain, user.id, user.username, user.full_name, team_name
        )
    except Exception:
        logger.exception("Failed to save captain registration for %s", user.id)
        await update.message.reply_text("⚠️ Something went wrong while saving your registration. Please try /register again.")
        return ConversationHandler.END

    if not success:
        await update.message.reply_text(ALREADY_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    confirmation = (
        f"{header('✅ CAPTAIN REGISTRATION SUCCESSFUL!')}\n"
        f"👑 Team: *{md(team_name)}*\n\n"
        "Use:\n"
        "🔹 /profile\n"
        "🔹 /editprofile\n\n"
        "Lead your team to victory! 🏆"
    )
    await update.message.reply_text(confirmation, parse_mode="Markdown")

    group_message = (
        f"{header('👑 NEW CAPTAIN REGISTERED')}\n"
        f"👤 Name: {mention(user.full_name, user.id)}\n"
        f"🆔 Username: {_display_username(user)}\n"
        f"🏆 Team: {md(team_name)}\n"
        f"{DIVIDER}"
    )
    await _notify_group(context, CAPTAIN_GROUP_ID, group_message)

    return ConversationHandler.END


# ---------------------------------------------------------------------
# Player flow: category selection
# ---------------------------------------------------------------------
async def player_category_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    category_label = CATEGORY_LABELS.get(query.data)
    if category_label is None:
        await query.edit_message_text("⚠️ Invalid category selected. Please run /register again.")
        return ConversationHandler.END

    try:
        success = await asyncio.to_thread(
            db.add_player, user.id, user.username, user.full_name, category_label
        )
    except Exception:
        logger.exception("Failed to save player registration for %s", user.id)
        await query.edit_message_text("⚠️ Something went wrong while saving your registration. Please try /register again.")
        return ConversationHandler.END

    if not success:
        await query.edit_message_text(ALREADY_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    confirmation = (
        f"{header('✅ REGISTRATION SUCCESSFUL!')}\n"
        f"Welcome to the Cricket Bot, *{md(user.first_name)}*!\n"
        f"⚡ Category: *{md(category_label)}*\n\n"
        "Use:\n"
        "🔹 /profile — view your profile\n"
        "🔹 /editprofile — update your information\n\n"
        "Good luck! 🍀"
    )
    await query.edit_message_text(confirmation, parse_mode="Markdown")

    group_message = (
        f"{header('🏏 NEW PLAYER REGISTERED')}\n"
        f"👤 Name: {mention(user.full_name, user.id)}\n"
        f"🆔 Username: {_display_username(user)}\n"
        f"⚡ Category: {md(category_label)}\n"
        f"🟢 Status: Available\n"
        f"{DIVIDER}"
    )
    await _notify_group(context, PLAYER_GROUP_ID, group_message)

    return ConversationHandler.END


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
async def _notify_group(context: ContextTypes.DEFAULT_TYPE, chat_id: int, text: str) -> None:
    """Post a confirmation message to the configured group, failing softly."""
    if not chat_id:
        logger.warning("Group chat ID not configured; skipping group notification.")
        return
    try:
        await context.bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown")
    except Exception:
        logger.exception("Failed to send notification to group %s", chat_id)


# ---------------------------------------------------------------------
# Cancel / fallback handlers
# ---------------------------------------------------------------------
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = "❌ Registration cancelled. Run /register to start again."
    if update.message:
        await update.message.reply_text(text)
    elif update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text)
    return ConversationHandler.END


async def invalid_role_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles unexpected text sent while the user is expected to tap a button."""
    await update.message.reply_text(
        "⚠️ Please use the buttons above to choose an option, or type /cancel to stop."
    )
    return CHOOSING_ROLE


async def invalid_category_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles unexpected text sent while the user is expected to tap a category button."""
    await update.message.reply_text(
        "⚠️ Please use the buttons above to choose a category, or type /cancel to stop."
    )
    return CHOOSING_CATEGORY


# ---------------------------------------------------------------------
# Build the ConversationHandler
# ---------------------------------------------------------------------
def get_registration_conversation_handler() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("register", register_start)],
        states={
            CHOOSING_ROLE: [
                CallbackQueryHandler(role_selected, pattern=f"^({ROLE_CAPTAIN}|{ROLE_PLAYER})$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, invalid_role_input),
            ],
            AWAITING_TEAM_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, captain_team_name_received),
            ],
            CHOOSING_CATEGORY: [
                CallbackQueryHandler(player_category_selected, pattern="^cat_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, invalid_category_input),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        name="registration_conversation",
        persistent=False,
    )
