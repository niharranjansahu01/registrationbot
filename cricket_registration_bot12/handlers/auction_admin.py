"""
Admin-only auction control commands:
  /startauction, /nextplayer, /pause, /resume, /endauction
"""

import logging
from datetime import datetime, timezone

from telegram import Update
from telegram.ext import ContextTypes, CommandHandler

from database import database as db
from config import AUCTION_GROUP_ID, STARTING_COINS
from handlers.admin import admin_only
from handlers.auction_engine import (
    load_next_player,
    resolve_current_player,
    cancel_jobs_safe,
    elapsed_seconds,
    schedule_jobs,
)
from utils.formatting import md, header, DIVIDER

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@admin_only
async def start_auction(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not AUCTION_GROUP_ID:
        await update.message.reply_text(
            "⚠️ AUCTION_GROUP_ID is not configured. Set it in your .env file first."
        )
        return

    state = db.get_auction_state()
    if state["status"] in ("running", "paused"):
        await update.message.reply_text(
            "⚠️ An auction is already in progress.\nUse /pause, /resume, /nextplayer, or /endauction."
        )
        return

    if db.count_pending_players() == 0:
        await update.message.reply_text("⚠️ There are no approved players waiting in the queue.")
        return

    result = await load_next_player(context)
    if result == "no_players":
        await update.message.reply_text("⚠️ There are no approved players waiting in the queue.")
        return
    if result == "no_group":
        await update.message.reply_text("⚠️ AUCTION_GROUP_ID is not configured.")
        return

    await update.message.reply_text("🏁 Auction started! Check the auction group for the first player.")


@admin_only
async def next_player(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = db.get_auction_state()
    if state["status"] == "idle":
        await update.message.reply_text("⚠️ No auction is currently running. Use /startauction first.")
        return

    if state["status"] == "ended":
        await update.message.reply_text("⚠️ The auction has ended. Use /startauction to begin a new one.")
        return

    # If a player is still live, resolve them now (forced sold/unsold) before moving on.
    if state["current_player_id"]:
        await resolve_current_player(context)

    result = await load_next_player(context)
    if result == "no_players":
        await update.message.reply_text(
            "🏁 No more players left in the queue. The auction has ended."
        )
        return
    if result == "no_group":
        await update.message.reply_text("⚠️ AUCTION_GROUP_ID is not configured.")
        return

    await update.message.reply_text("➡️ Next player loaded. Check the auction group.")


async def _confirm_and_notify_group(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    """Always confirms to the admin who ran the command, then best-effort
    posts the same text to the auction group. Failures are logged with
    full detail instead of silently bubbling up to the generic error
    handler, so the real cause shows up in the terminal."""
    try:
        await update.message.reply_text(text, parse_mode="Markdown")
    except Exception:
        logger.exception("Failed to send admin confirmation message: %r", text)
        try:
            await update.message.reply_text("⚠️ Action completed, but the confirmation message failed to send.")
        except Exception:
            logger.exception("Failed to send fallback confirmation message.")

    if AUCTION_GROUP_ID:
        try:
            await context.bot.send_message(chat_id=AUCTION_GROUP_ID, text=text, parse_mode="Markdown")
        except Exception:
            logger.exception("Failed to post auction update to AUCTION_GROUP_ID.")


@admin_only
async def pause_auction(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = db.get_auction_state()
    if state["status"] != "running":
        await update.message.reply_text("⚠️ There's no active auction to pause right now.")
        return

    elapsed = elapsed_seconds(state["phase_started_at"])
    remaining = max(0, (state["remaining_seconds"] or 0) - elapsed)

    cancel_jobs_safe(context)
    db.update_auction_state(status="paused", remaining_seconds=remaining, phase_started_at=None)

    text = f"{header('⏸ AUCTION PAUSED')}\nBidding is frozen until an admin resumes."
    await _confirm_and_notify_group(update, context, text)


@admin_only
async def resume_auction(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = db.get_auction_state()
    if state["status"] != "paused":
        await update.message.reply_text("⚠️ The auction isn't paused right now.")
        return

    remaining = state["remaining_seconds"] or 1

    try:
        db.update_auction_state(status="running", phase_started_at=_now_iso())
        timer_ok = schedule_jobs(context, remaining)
    except Exception:
        logger.exception("Failed while resuming the auction.")
        await update.message.reply_text(
            "⚠️ Something went wrong while resuming the auction. Check the bot's terminal log for details."
        )
        return

    text = f"{header('▶ AUCTION RESUMED')}\nBidding is open again."
    if not timer_ok:
        text += (
            "\n\n⚠️ Timer could not be scheduled automatically — "
            "use /nextplayer manually when time is up."
        )

    await _confirm_and_notify_group(update, context, text)


@admin_only
async def end_auction(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = db.get_auction_state()
    if state["status"] == "idle":
        await update.message.reply_text("⚠️ No auction is currently running.")
        return

    # Resolve any player still live before closing the books.
    if state["current_player_id"]:
        await resolve_current_player(context)

    cancel_jobs_safe(context)
    db.reset_auction_state(status="ended")

    history = db.get_auction_history()
    sold = [r for r in history if r["status"] == "Sold"]
    unsold = [r for r in history if r["status"] == "Unsold"]
    captains = db.get_all_captains_with_coins()

    lines = [header("🏁 AUCTION ENDED")]
    lines.append(f"✅ Total Sold: *{len(sold)}*")
    lines.append(f"❌ Total Unsold: *{len(unsold)}*")
    lines.append(DIVIDER)
    lines.append("👑 *Team Summaries:*")

    for captain in captains:
        squad = db.get_squad(captain["telegram_id"])
        spent = sum(row["price"] for row in squad if row["price"])
        lines.append(
            f"• *{md(captain['team_name'])}* — Spent: {spent} | "
            f"Remaining: {captain['coins']} | Players: {len(squad)}"
        )

    lines.append(DIVIDER)
    summary = "\n".join(lines)

    await update.message.reply_text(summary, parse_mode="Markdown")
    if AUCTION_GROUP_ID:
        try:
            await context.bot.send_message(chat_id=AUCTION_GROUP_ID, text=summary, parse_mode="Markdown")
        except Exception:
            logger.exception("Failed to post auction summary to AUCTION_GROUP_ID.")


@admin_only
async def undo_sale(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reverses the most recent Sold result: refunds the captain's coins,
    deletes the result row, and puts the player back in the pending queue.
    A safety net for accidental /nextplayer or timer-end mistakes."""
    last_sale = db.get_last_sold_result()
    if not last_sale:
        await update.message.reply_text("⚠️ There's no recorded sale to undo.")
        return

    db.refund_captain_coins(last_sale["captain_telegram_id"], last_sale["price"])
    db.mark_player_auction_status(last_sale["player_telegram_id"], "Pending")
    db.delete_auction_result(last_sale["id"])

    text = (
        f"{header('↩️ SALE UNDONE')}\n"
        f"Player: {last_sale['player_name']}\n"
        f"Team: {last_sale['team_name']} — refunded *{last_sale['price']} Coins*\n"
        "The player has been placed back in the auction queue."
    )
    await update.message.reply_text(text, parse_mode="Markdown")


def get_auction_admin_handlers() -> list:
    return [
        CommandHandler("startauction", start_auction),
        CommandHandler("nextplayer", next_player),
        CommandHandler("pause", pause_auction),
        CommandHandler("resume", resume_auction),
        CommandHandler("endauction", end_auction),
        CommandHandler("undosale", undo_sale),
    ]
