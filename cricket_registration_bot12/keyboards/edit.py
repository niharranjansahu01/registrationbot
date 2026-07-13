"""
Inline keyboard builders for the edit-profile flow.
"""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

EDIT_NAME = "edit_name"
EDIT_CATEGORY = "edit_category"


def player_edit_choice_keyboard() -> InlineKeyboardMarkup:
    """Shown to players when they run /editprofile — pick what to change."""
    keyboard = [
        [InlineKeyboardButton("✏️ Full Name", callback_data=EDIT_NAME)],
        [InlineKeyboardButton("⚡ Category", callback_data=EDIT_CATEGORY)],
    ]
    return InlineKeyboardMarkup(keyboard)
