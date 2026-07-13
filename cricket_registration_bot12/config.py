"""
Configuration module for the Cricket Registration Bot.
Loads sensitive settings from environment variables so no secrets are hard-coded.
"""

import os
import logging

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # python-dotenv is optional; environment variables can be set manually instead.
    pass

# ----------------------------------------------------------------------
# Bot credentials & group targets
# ----------------------------------------------------------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "PASTE_YOUR_BOT_TOKEN_HERE")

# Telegram group chat IDs where confirmation posts are auto-sent.
# Groups must be numeric IDs like -1001234567890.
# The bot must be added as a member (and able to post) in both groups.
CAPTAIN_GROUP_ID = int(os.getenv("CAPTAIN_GROUP_ID", "0"))
PLAYER_GROUP_ID = int(os.getenv("PLAYER_GROUP_ID", "0"))
AUCTION_GROUP_ID = int(os.getenv("AUCTION_GROUP_ID", "0"))

# ----------------------------------------------------------------------
# Force-Subscribe (mandatory group + channel join before /register works)
# ----------------------------------------------------------------------
# Chat ID that Telegram's getChatMember API will accept: a public
# @username (e.g. "@mygroup") or a numeric chat id (e.g. -1001234567890
# for groups/channels, found by adding @userinfobot or @RawDataBot to
# the chat). Leave blank ("") to disable that particular check.
FORCE_SUB_GROUP_ID = os.getenv("FORCE_SUB_GROUP_ID", "").strip()
FORCE_SUB_CHANNEL_ID = os.getenv("FORCE_SUB_CHANNEL_ID", "").strip()

# The link shown on the "Join Group" / "Join Channel" buttons. For public
# chats this is simply https://t.me/<username>. For private chats, use an
# invite link created in Telegram (Group/Channel Info -> Invite Links).
FORCE_SUB_GROUP_LINK = os.getenv("FORCE_SUB_GROUP_LINK", "").strip()
FORCE_SUB_CHANNEL_LINK = os.getenv("FORCE_SUB_CHANNEL_LINK", "").strip()

# ----------------------------------------------------------------------
# Auction settings
# ----------------------------------------------------------------------
STARTING_COINS = int(os.getenv("STARTING_COINS", "1000"))
BASE_PRICE = int(os.getenv("BASE_PRICE", "50"))
BID_TIMER_SECONDS = int(os.getenv("BID_TIMER_SECONDS", "60"))
TIMER_TICK_SECONDS = int(os.getenv("TIMER_TICK_SECONDS", "15"))

# Optional: a GIF/animation sent alongside the "SOLD" announcement.
# Can be a direct URL to a .gif/.mp4, or a Telegram file_id from a GIF
# you've already sent to the bot once. Leave blank to disable.
SOLD_GIF_URL = os.getenv("SOLD_GIF_URL", "").strip()

# Anti-snipe: if a valid bid lands with this many seconds or fewer left on
# the clock, the timer is extended by ANTI_SNIPE_EXTEND_SECONDS instead of
# letting the round end immediately after. Prevents last-second sniping.
ANTI_SNIPE_TRIGGER_SECONDS = int(os.getenv("ANTI_SNIPE_TRIGGER_SECONDS", "10"))
ANTI_SNIPE_EXTEND_SECONDS = int(os.getenv("ANTI_SNIPE_EXTEND_SECONDS", "15"))

# ----------------------------------------------------------------------
# Admins
# ----------------------------------------------------------------------
# Comma-separated Telegram numeric user IDs, e.g. "111111111,222222222"
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()
}

# ----------------------------------------------------------------------
# Database
# ----------------------------------------------------------------------
DATABASE_PATH = os.getenv("DATABASE_PATH", "database/registration.db")

# ----------------------------------------------------------------------
# Logging
# ----------------------------------------------------------------------
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")


def setup_logging() -> None:
    """Configure application-wide logging."""
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=getattr(logging, LOG_LEVEL.upper(), logging.INFO),
    )
    # Reduce noise from the underlying HTTP client used by python-telegram-bot.
    logging.getLogger("httpx").setLevel(logging.WARNING)