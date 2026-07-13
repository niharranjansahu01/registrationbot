"""
Feature 2 - Edit Profile

Implements /editprofile and /changecategory so registered users can update
their details without re-registering. Telegram ID can never be changed.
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
from keyboards.edit import player_edit_choice_keyboard, EDIT_NAME, EDIT_CATEGORY
from keyboards.register import category_selection_keyboard, CATEGORY_LABELS
from utils.formatting import md, header

logger = logging.getLogger(__name__)

# Conversation states
CHOOSING_FIELD, AWAITING_NAME, AWAITING_TEAM_NAME, CHOOSING_CATEGORY = range(4)

MAX_NAME_LENGTH = 64
MAX_TEAM_NAME_LENGTH = 40

NOT_REGISTERED_MSG = (
    f"{header('⚠️ NOT REGISTERED')}\n"
    "Use /register to sign up as a Captain or a Player."
)


def _display_username(user: User) -> str:
    return f"@{user.username}" if user.username else "N/A"


# ---------------------------------------------------------------------
# /editprofile — entry point
# ---------------------------------------------------------------------
async def editprofile_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user

    captain = await asyncio.to_thread(db.get_captain, user.id)
    if captain:
        text = (
            f"{header('✏️ EDIT TEAM NAME')}\n"
            f"Current team: *{md(captain['team_name'])}*\n\n"
            "Please type your new *Team Name*:"
        )
        await update.message.reply_text(text, parse_mode="Markdown")
        return AWAITING_TEAM_NAME

    player = await asyncio.to_thread(db.get_player, user.id)
    if player:
        text = f"{header('✏️ EDIT PROFILE')}\nWhat would you like to update?"
        await update.message.reply_text(
            text, parse_mode="Markdown", reply_markup=player_edit_choice_keyboard()
        )
        return CHOOSING_FIELD

    await update.message.reply_text(NOT_REGISTERED_MSG, parse_mode="Markdown")
    return ConversationHandler.END


async def field_choice_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == EDIT_NAME:
        text = f"{header('✏️ EDIT NAME')}\nPlease type your new *Full Name*:"
        await query.edit_message_text(text, parse_mode="Markdown")
        return AWAITING_NAME

    if query.data == EDIT_CATEGORY:
        text = f"{header('⚡ EDIT CATEGORY')}\nSelect your new category:"
        await query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=category_selection_keyboard()
        )
        return CHOOSING_CATEGORY

    await query.edit_message_text("⚠️ Invalid selection. Please run /editprofile again.")
    return ConversationHandler.END


# ---------------------------------------------------------------------
# /changecategory — direct shortcut for players
# ---------------------------------------------------------------------
async def changecategory_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user

    captain = await asyncio.to_thread(db.get_captain, user.id)
    if captain:
        text = (
            f"{header('👑 CAPTAINS ONLY HAVE A TEAM')}\n"
            "Use /editprofile to change your Team Name instead."
        )
        await update.message.reply_text(text, parse_mode="Markdown")
        return ConversationHandler.END

    player = await asyncio.to_thread(db.get_player, user.id)
    if not player:
        await update.message.reply_text(NOT_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    text = f"{header('⚡ CHANGE CATEGORY')}\nSelect your new category:"
    await update.message.reply_text(
        text, parse_mode="Markdown", reply_markup=category_selection_keyboard()
    )
    return CHOOSING_CATEGORY


# ---------------------------------------------------------------------
# Field update handlers
# ---------------------------------------------------------------------
async def name_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    new_name = (update.message.text or "").strip()

    if not new_name:
        await update.message.reply_text("⚠️ Name cannot be empty. Please type a valid name:")
        return AWAITING_NAME

    if len(new_name) > MAX_NAME_LENGTH:
        await update.message.reply_text(
            f"⚠️ Name is too long (max {MAX_NAME_LENGTH} characters). Please try again:"
        )
        return AWAITING_NAME

    success = await asyncio.to_thread(db.update_player_full_name, user.id, new_name)
    if not success:
        await update.message.reply_text(NOT_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    text = (
        f"{header('✅ NAME UPDATED')}\n"
        f"Your name is now *{md(new_name)}*.\n\n"
        "Use /profile to view your updated profile."
    )
    await update.message.reply_text(text, parse_mode="Markdown")
    return ConversationHandler.END


async def team_name_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    new_team_name = (update.message.text or "").strip()

    if not new_team_name:
        await update.message.reply_text("⚠️ Team name cannot be empty. Please type a valid team name:")
        return AWAITING_TEAM_NAME

    if len(new_team_name) > MAX_TEAM_NAME_LENGTH:
        await update.message.reply_text(
            f"⚠️ Team name is too long (max {MAX_TEAM_NAME_LENGTH} characters). Please try again:"
        )
        return AWAITING_TEAM_NAME

    success = await asyncio.to_thread(db.update_captain_team_name, user.id, new_team_name)
    if not success:
        await update.message.reply_text(NOT_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    text = (
        f"{header('✅ TEAM NAME UPDATED')}\n"
        f"Your team is now *{md(new_team_name)}*.\n\n"
        "Use /profile to view your updated profile."
    )
    await update.message.reply_text(text, parse_mode="Markdown")
    return ConversationHandler.END


async def category_updated(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    category_label = CATEGORY_LABELS.get(query.data)
    if category_label is None:
        await query.edit_message_text("⚠️ Invalid category selected. Please run /changecategory again.")
        return ConversationHandler.END

    success = await asyncio.to_thread(db.update_player_category, user.id, category_label)
    if not success:
        await query.edit_message_text(NOT_REGISTERED_MSG, parse_mode="Markdown")
        return ConversationHandler.END

    text = (
        f"{header('✅ CATEGORY UPDATED')}\n"
        f"Your category is now *{md(category_label)}*.\n\n"
        "Use /profile to view your updated profile."
    )
    await query.edit_message_text(text, parse_mode="Markdown")
    return ConversationHandler.END


# ---------------------------------------------------------------------
# Cancel / fallback
# ---------------------------------------------------------------------
async def cancel_edit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = "❌ Edit cancelled. Your profile was not changed."
    if update.message:
        await update.message.reply_text(text)
    elif update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text)
    return ConversationHandler.END


async def invalid_field_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text(
        "⚠️ Please use the buttons above, or type /cancel to stop."
    )
    return CHOOSING_FIELD


# ---------------------------------------------------------------------
# Build the ConversationHandler
# ---------------------------------------------------------------------
def get_edit_profile_conversation_handler() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[
            CommandHandler("editprofile", editprofile_start),
            CommandHandler("changecategory", changecategory_start),
        ],
        states={
            CHOOSING_FIELD: [
                CallbackQueryHandler(field_choice_selected, pattern=f"^({EDIT_NAME}|{EDIT_CATEGORY})$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, invalid_field_choice),
            ],
            AWAITING_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, name_received),
            ],
            AWAITING_TEAM_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, team_name_received),
            ],
            CHOOSING_CATEGORY: [
                CallbackQueryHandler(category_updated, pattern="^cat_"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_edit)],
        name="edit_profile_conversation",
        persistent=False,
    )
