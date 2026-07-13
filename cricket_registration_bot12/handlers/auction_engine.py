"""
Core auction engine shared by admin controls (auction_admin.py) and
bidding commands (auction_bidding.py).

Design notes:
- Only ONE auction runs at a time, tracked in the single `auction_state`
  row in the database. This keeps the whole system simple and matches
  the spec (one queue, one live player at a time).
- Timers use PTB's JobQueue. Two jobs are scheduled while a player is
  live: a repeating "tick" job that refreshes the countdown in the group
  message, and a one-shot "end" job that resolves SOLD/UNSOLD when time
  runs out.
- Pause/Resume works by computing elapsed time against `phase_started_at`
  and storing the leftover `remaining_seconds`; resuming re-schedules the
  jobs with that leftover instead of restarting the full 60 seconds.
"""

import logging
from datetime import datetime, timezone

from telegram.error import BadRequest
from telegram.ext import ContextTypes

from database import database as db
from config import (
    AUCTION_GROUP_ID,
    BASE_PRICE,
    BID_TIMER_SECONDS,
    TIMER_TICK_SECONDS,
    ANTI_SNIPE_TRIGGER_SECONDS,
    ANTI_SNIPE_EXTEND_SECONDS,
    SOLD_GIF_URL,
)
from utils.formatting import md, header, mention, DIVIDER

logger = logging.getLogger(__name__)

JOB_TICK = "auction_tick"
JOB_END = "auction_end"


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def elapsed_seconds(phase_started_at: str) -> int:
    try:
        started = datetime.fromisoformat(phase_started_at)
    except (ValueError, TypeError):
        return 0
    return max(0, int((_now() - started).total_seconds()))


def _bidder_display(state) -> str:
    """Returns a tappable mention for the current highest bidder, or 'None'."""
    if not state["highest_bidder_id"]:
        return "None"
    captain = db.get_captain(state["highest_bidder_id"])
    if not captain:
        return "Unknown"
    return mention(captain["team_name"], captain["telegram_id"])


def build_auction_card(state, player, remaining_seconds: int) -> str:
    bidder_display = _bidder_display(state)
    highest_bid = state["highest_bid"] if state["highest_bid"] else BASE_PRICE
    sequence = state["sequence"]
    player_display = mention(player["full_name"], player["telegram_id"])

    status_line = ""
    if state["status"] == "paused":
        status_line = "\n⏸ *PAUSED*"

    title = f"🏏 AUCTION PLAYER #{sequence}"
    return (
        f"{header(title)}\n"
        f"👤 {player_display}\n"
        f"⚡ {md(player['category'])}\n"
        f"💰 Base Price: {BASE_PRICE} Coins\n"
        f"🏆 Highest Bid: *{highest_bid}*\n"
        f"👑 Highest Bidder: {bidder_display}\n"
        f"⏳ Time Left: *{remaining_seconds}s*"
        f"{status_line}"
    )


async def edit_auction_message(context: ContextTypes.DEFAULT_TYPE, state, player, remaining_seconds: int) -> None:
    if not state["chat_id"] or not state["message_id"]:
        return
    text = build_auction_card(state, player, remaining_seconds)
    try:
        await context.bot.edit_message_text(
            chat_id=state["chat_id"],
            message_id=state["message_id"],
            text=text,
            parse_mode="Markdown",
        )
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            logger.warning("Could not edit auction message: %s", e)
    except Exception:
        logger.exception("Unexpected error editing auction message.")


def _job_queue_ready(context: ContextTypes.DEFAULT_TYPE) -> bool:
    return getattr(context, "job_queue", None) is not None


def _cancel_jobs(context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _job_queue_ready(context):
        return
    for name in (JOB_TICK, JOB_END):
        for job in context.job_queue.get_jobs_by_name(name):
            job.schedule_removal()


def schedule_jobs(context: ContextTypes.DEFAULT_TYPE, delay_seconds: int) -> bool:
    """Schedules the tick + end timers. Returns False (and logs a warning)
    if JobQueue isn't available, instead of raising."""
    _cancel_jobs(context)
    if not _job_queue_ready(context):
        logger.warning(
            "JobQueue is not available; SOLD/UNSOLD will not resolve automatically. "
            "Install with: pip install \"python-telegram-bot[job-queue]\" and restart the bot."
        )
        return False
    if delay_seconds <= 0:
        delay_seconds = 1
    context.job_queue.run_repeating(
        _on_tick, interval=TIMER_TICK_SECONDS, first=TIMER_TICK_SECONDS, name=JOB_TICK
    )
    context.job_queue.run_once(_on_timer_end, when=delay_seconds, name=JOB_END)
    return True


async def _on_tick(context: ContextTypes.DEFAULT_TYPE) -> None:
    state = db.get_auction_state()
    if not state or state["status"] != "running" or not state["current_player_id"]:
        return
    player = db.get_player(state["current_player_id"])
    if not player:
        return
    elapsed = elapsed_seconds(state["phase_started_at"])
    remaining = max(0, state["remaining_seconds"] - elapsed)
    await edit_auction_message(context, state, player, remaining)


async def _on_timer_end(context: ContextTypes.DEFAULT_TYPE) -> None:
    await resolve_current_player(context)


# ---------------------------------------------------------------------
# Centralized bid processing: validation, anti-snipe, bid log, and
# auto-bid (proxy bidding) escalation. Both /bid and the auto-bid engine
# funnel through this single function so the rules are applied exactly
# once, consistently.
# ---------------------------------------------------------------------
async def apply_bid(context: ContextTypes.DEFAULT_TYPE, bidder_id: int, amount: int, is_auto: bool = False):
    """Validates and applies a bid for the currently live player.

    Returns (True, confirmation_text) on success, or (False, error_text)
    on failure. On success this also logs the bid, applies anti-snipe
    timer extension if triggered, refreshes the live auction card, and
    lets any other captain's auto-bid escalate in response.
    """
    state = db.get_auction_state()
    if not state or state["status"] != "running" or not state["current_player_id"]:
        return False, "⚠️ There's no active bidding round right now."

    captain = db.get_captain(bidder_id)
    if not captain:
        return False, "⚠️ Only registered captains can place bids."

    current_highest = state["highest_bid"]
    minimum_required = BASE_PRICE if current_highest is None else current_highest + 1

    if amount < minimum_required:
        return False, f"⚠️ Your bid is too low. Minimum required: *{minimum_required} Coins*."

    if amount > captain["coins"]:
        return False, f"⚠️ You don't have enough coins. Your balance: *{captain['coins']} Coins*."

    player_id = state["current_player_id"]
    sequence = state["sequence"]

    db.update_auction_state(highest_bid=amount, highest_bidder_id=bidder_id)
    db.add_bid_log(sequence, player_id, bidder_id, amount, is_auto=is_auto)

    # --- Anti-snipe: extend the clock if this bid landed near the buzzer ---
    elapsed = elapsed_seconds(state["phase_started_at"])
    remaining = max(0, (state["remaining_seconds"] or 0) - elapsed)
    extended = False
    if remaining <= ANTI_SNIPE_TRIGGER_SECONDS:
        remaining = remaining + ANTI_SNIPE_EXTEND_SECONDS
        db.update_auction_state(remaining_seconds=remaining, phase_started_at=_now().isoformat())
        schedule_jobs(context, remaining)
        extended = True

    # Refresh the live auction card in the group.
    state = db.get_auction_state()
    player = db.get_player(player_id)
    if player:
        elapsed = elapsed_seconds(state["phase_started_at"])
        remaining_now = max(0, state["remaining_seconds"] - elapsed)
        await edit_auction_message(context, state, player, remaining_now)

    prefix = "🤖 Auto-bid" if is_auto else "✅ Bid placed"
    text = f"{prefix}! Highest bid is now *{amount} Coins*."
    if extended:
        text += f"\n⏱ *Anti-snipe triggered* — timer extended by {ANTI_SNIPE_EXTEND_SECONDS}s!"

    # Let other captains' standing auto-bids escalate in response.
    await _trigger_auto_bids(context, player_id, sequence)

    return True, text


async def _trigger_auto_bids(context: ContextTypes.DEFAULT_TYPE, player_id: int, sequence: int) -> None:
    """Finds the strongest auto-bid from a captain who isn't already the
    highest bidder and, if their max still beats the current highest,
    places one incremental counter-bid on their behalf. Recurses (via
    apply_bid -> this function again) until no one can/will go higher —
    exactly like eBay-style proxy bidding."""
    state = db.get_auction_state()
    if not state or state["current_player_id"] != player_id:
        return

    autobids = db.get_auto_bids_for_player(player_id)
    candidates = [a for a in autobids if a["captain_telegram_id"] != state["highest_bidder_id"]]
    if not candidates:
        return

    best = max(candidates, key=lambda a: a["max_amount"])
    next_required = BASE_PRICE if state["highest_bid"] is None else state["highest_bid"] + 1

    if best["max_amount"] < next_required:
        return

    captain = db.get_captain(best["captain_telegram_id"])
    if not captain or captain["coins"] < next_required:
        return

    await apply_bid(context, best["captain_telegram_id"], next_required, is_auto=True)


# ---------------------------------------------------------------------
# Load next player & announce
# ---------------------------------------------------------------------
async def load_next_player(context: ContextTypes.DEFAULT_TYPE) -> str:
    """Loads and announces the next pending player.

    Returns one of: 'started', 'no_players', 'no_group'.
    """
    if not AUCTION_GROUP_ID:
        return "no_group"

    player = db.get_next_pending_player()
    if not player:
        db.reset_auction_state(status="ended")
        cancel_jobs_safe(context)
        return "no_players"

    # Any leftover auto-bids for this player (e.g. set before the auction
    # started) begin fresh for this round.
    db.clear_auto_bids_for_player(player["telegram_id"])

    state = db.get_auction_state()
    sequence = state["sequence"] + 1

    db.update_auction_state(
        status="running",
        current_player_id=player["telegram_id"],
        highest_bid=None,
        highest_bidder_id=None,
        remaining_seconds=BID_TIMER_SECONDS,
        phase_started_at=_now().isoformat(),
        chat_id=AUCTION_GROUP_ID,
        message_id=None,
        sequence=sequence,
    )

    state = db.get_auction_state()
    text = build_auction_card(state, player, BID_TIMER_SECONDS)
    message = await context.bot.send_message(
        chat_id=AUCTION_GROUP_ID, text=text, parse_mode="Markdown"
    )
    db.update_auction_state(message_id=message.message_id)

    schedule_jobs(context, BID_TIMER_SECONDS)
    return "started"


def cancel_jobs_safe(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        _cancel_jobs(context)
    except Exception:
        logger.exception("Failed to cancel auction jobs.")


# ---------------------------------------------------------------------
# Resolve current player (SOLD / UNSOLD)
# ---------------------------------------------------------------------
async def resolve_current_player(context: ContextTypes.DEFAULT_TYPE) -> None:
    state = db.get_auction_state()
    if not state or not state["current_player_id"]:
        return

    cancel_jobs_safe(context)

    player = db.get_player(state["current_player_id"])
    if not player:
        db.update_auction_state(current_player_id=None)
        return

    sequence = state["sequence"]

    if state["highest_bidder_id"]:
        captain = db.get_captain(state["highest_bidder_id"])
        price = state["highest_bid"]

        db.mark_player_auction_status(player["telegram_id"], "Sold")
        db.deduct_captain_coins(captain["telegram_id"], price)
        db.add_auction_result(
            sequence=sequence,
            player_telegram_id=player["telegram_id"],
            player_name=player["full_name"],
            category=player["category"],
            status="Sold",
            captain_telegram_id=captain["telegram_id"],
            team_name=captain["team_name"],
            price=price,
        )

        text = (
            f"{header('✅ SOLD')}\n"
            f"Player: {mention(player['full_name'], player['telegram_id'])}\n"
            f"Team: {mention(captain['team_name'], captain['telegram_id'])}\n"
            f"Price: *{price} Coins*"
        )
    else:
        db.mark_player_auction_status(player["telegram_id"], "Unsold")
        db.add_auction_result(
            sequence=sequence,
            player_telegram_id=player["telegram_id"],
            player_name=player["full_name"],
            category=player["category"],
            status="Unsold",
        )

        text = (
            f"{header('❌ UNSOLD')}\n"
            f"Player: {mention(player['full_name'], player['telegram_id'])}"
        )

    db.update_auction_state(current_player_id=None, status="running")
    db.clear_auto_bids_for_player(player["telegram_id"])

    if AUCTION_GROUP_ID:
        is_sold = bool(state["highest_bidder_id"])
        if is_sold and SOLD_GIF_URL:
            try:
                await context.bot.send_animation(
                    chat_id=AUCTION_GROUP_ID,
                    animation=SOLD_GIF_URL,
                    caption=text,
                    parse_mode="Markdown",
                )
            except Exception:
                logger.exception("Failed to send SOLD gif; falling back to plain text.")
                try:
                    await context.bot.send_message(
                        chat_id=AUCTION_GROUP_ID, text=text, parse_mode="Markdown"
                    )
                except Exception:
                    logger.exception("Failed to announce auction result.")
        else:
            try:
                await context.bot.send_message(
                    chat_id=AUCTION_GROUP_ID, text=text, parse_mode="Markdown"
                )
            except Exception:
                logger.exception("Failed to announce auction result.")