"""
Shared formatting helpers for a consistent, premium look across all bot
messages: bold headers, clean dividers, and safe Markdown escaping so
user-supplied text (names, team names) never breaks message formatting.
"""

from telegram.helpers import escape_markdown

DIVIDER = "━━━━━━━━━━━━━━━━━━━━"


def md(text) -> str:
    """Escape arbitrary user-supplied text for legacy Markdown (parse_mode='Markdown')."""
    return escape_markdown(str(text), version=1)


def mention(display_name, telegram_id: int) -> str:
    """
    A clickable Telegram profile link for a specific person, shown as
    `display_name` but tappable regardless of whether they have a
    @username set. Works with legacy Markdown (parse_mode='Markdown').
    """
    return f"[{md(display_name)}](tg://user?id={telegram_id})"


def header(title: str) -> str:
    """A bold title followed by a divider, e.g. for the top of a message."""
    return f"*{title}*\n{DIVIDER}"


def footer(text: str = "") -> str:
    """A divider followed by optional closing text."""
    return f"{DIVIDER}\n{text}" if text else DIVIDER
