"""
Inline keyboard builders for the registration flow.

Callback data strings are centralized here so handlers and keyboards
never drift apart on "magic string" values.
"""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

# --- Role selection callback data -------------------------------------
ROLE_CAPTAIN = "role_captain"
ROLE_PLAYER = "role_player"

# --- Player category callback data ------------------------------------
CATEGORY_BATTER = "cat_batter"
CATEGORY_BOWLER = "cat_bowler"
CATEGORY_ALLROUNDER = "cat_allrounder"
CATEGORY_WICKETKEEPER = "cat_wicketkeeper"

CATEGORY_LABELS = {
    CATEGORY_BATTER: "🏏 Batter",
    CATEGORY_BOWLER: "🎯 Bowler",
    CATEGORY_ALLROUNDER: "⚡ All Rounder",
    CATEGORY_WICKETKEEPER: "🧤 Wicket Keeper",
}


def role_selection_keyboard() -> InlineKeyboardMarkup:
    """Keyboard shown immediately after /register."""
    keyboard = [
        [InlineKeyboardButton("👑 Register as Captain", callback_data=ROLE_CAPTAIN)],
        [InlineKeyboardButton("🏏 Register as Player", callback_data=ROLE_PLAYER)],
    ]
    return InlineKeyboardMarkup(keyboard)


def category_selection_keyboard() -> InlineKeyboardMarkup:
    """Keyboard shown once a user chooses to register as a player."""
    keyboard = [
        [InlineKeyboardButton(CATEGORY_LABELS[CATEGORY_BATTER], callback_data=CATEGORY_BATTER)],
        [InlineKeyboardButton(CATEGORY_LABELS[CATEGORY_BOWLER], callback_data=CATEGORY_BOWLER)],
        [InlineKeyboardButton(CATEGORY_LABELS[CATEGORY_ALLROUNDER], callback_data=CATEGORY_ALLROUNDER)],
        [InlineKeyboardButton(CATEGORY_LABELS[CATEGORY_WICKETKEEPER], callback_data=CATEGORY_WICKETKEEPER)],
    ]
    return InlineKeyboardMarkup(keyboard)
