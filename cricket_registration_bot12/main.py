"""
Entry point for the Cricket Registration Bot.

Run with:  python main.py
"""

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from config import BOT_TOKEN, setup_logging
from database.database import init_db
from handlers.registration import get_registration_conversation_handler, start
from handlers.force_sub import get_force_sub_handlers
from handlers.edit_profile import get_edit_profile_conversation_handler
from handlers.profile import profile_command
from handlers.admin import get_admin_handlers
from handlers.auction_admin import get_auction_admin_handlers
from handlers.auction_bidding import get_auction_bidding_handlers
from handlers.teams import get_teams_handlers

logger = logging.getLogger(__name__)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Global error handler: logs the exception and informs the user gracefully."""
    logger.error("Unhandled exception while processing update: %s", update, exc_info=context.error)

    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "⚠️ *Something went wrong processing that command.*\n"
                "Please try again, or contact an admin if it keeps happening.",
                parse_mode="Markdown",
            )
        except Exception:
            logger.exception("Failed to notify user about the error.")


def main() -> None:
    setup_logging()

    if not BOT_TOKEN or BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError(
            "BOT_TOKEN is not configured. Set it via an environment variable or a .env file."
        )

    init_db()

    application = Application.builder().token(BOT_TOKEN).build()

    if application.job_queue is None:
        logger.warning(
            "JobQueue is not available. Auction timers (SOLD/UNSOLD, countdown) will not work. "
            "Install it with: pip install \"python-telegram-bot[job-queue]\""
        )

    application.add_handler(CommandHandler("start", start))
    for force_sub_handler in get_force_sub_handlers():
        application.add_handler(force_sub_handler)
    application.add_handler(get_registration_conversation_handler())
    application.add_handler(get_edit_profile_conversation_handler())
    application.add_handler(CommandHandler("profile", profile_command))
    for admin_handler in get_admin_handlers():
        application.add_handler(admin_handler)
    for auction_admin_handler in get_auction_admin_handlers():
        application.add_handler(auction_admin_handler)
    for auction_bidding_handler in get_auction_bidding_handlers():
        application.add_handler(auction_bidding_handler)
    for teams_handler in get_teams_handlers():
        application.add_handler(teams_handler)
    application.add_error_handler(error_handler)

    logger.info("Bot started. Polling for updates...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
