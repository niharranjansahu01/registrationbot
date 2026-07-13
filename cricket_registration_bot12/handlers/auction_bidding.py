"""
Bidding and auction-info commands:
  /bid <amount>   - captains place bids on the live player
  /mycoins        - a captain's remaining coin balance
  /myplayers      - a captain's purchased squad
  /unsold         - list of all unsold players (public)
  /auctionhistory - full auction results in order (public)
"""

import logging

from telegram import Update
from telegram.ext import ContextTypes, CommandHandler

from database import database as db
from config import BASE_PRICE
from handlers.auction_engine import apply_bid
from utils.formatting import md, header, mention, DIVIDER

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# /bid <amount>
# ---------------------------------------------------------------------
async def place_bid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user

    captain = db.get_captain(user.id)
    if not captain:
        await update.message.reply_text("⚠️ Only registered captains can place bids.")
        return

    if not context.args:
        await update.message.reply_text("⚠️ Usage: `/bid <amount>`", parse_mode="Markdown")
        return

    try:
        amount = int(context.args[0])
    except ValueError:
        await update.message.reply_text("⚠️ Bid amount must be a whole number, e.g. `/bid 100`.", parse_mode="Markdown")
        return

    if amount <= 0:
        await update.message.reply_text("⚠️ Bid amount must be greater than zero.")
        return

    success, text = await apply_bid(context, user.id, amount)
    await update.message.reply_text(text, parse_mode="Markdown")


# ---------------------------------------------------------------------
# /autobid <max_amount> — proxy bidding: the bot bids on your behalf,
# one increment at a time, up to this ceiling, whenever someone outbids
# you on the currently live player.
# ---------------------------------------------------------------------
async def auto_bid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user

    captain = db.get_captain(user.id)
    if not captain:
        await update.message.reply_text("⚠️ Only registered captains can set an auto-bid.")
        return

    state = db.get_auction_state()
    if not state or state["status"] != "running" or not state["current_player_id"]:
        await update.message.reply_text("⚠️ There's no active bidding round right now.")
        return

    if not context.args:
        await update.message.reply_text("⚠️ Usage: `/autobid <max_amount>`", parse_mode="Markdown")
        return

    try:
        max_amount = int(context.args[0])
    except ValueError:
        await update.message.reply_text("⚠️ Max amount must be a whole number, e.g. `/autobid 500`.", parse_mode="Markdown")
        return

    if max_amount <= 0:
        await update.message.reply_text("⚠️ Max amount must be greater than zero.")
        return

    if max_amount > captain["coins"]:
        await update.message.reply_text(
            f"⚠️ Your max can't exceed your balance: *{captain['coins']} Coins*.", parse_mode="Markdown"
        )
        return

    current_highest = state["highest_bid"]
    minimum_required = BASE_PRICE if current_highest is None else current_highest + 1
    if max_amount < minimum_required:
        await update.message.reply_text(
            f"⚠️ Your max must be at least the current minimum: *{minimum_required} Coins*.", parse_mode="Markdown"
        )
        return

    db.set_auto_bid(state["current_player_id"], user.id, max_amount)

    text = (
        f"{header('🤖 AUTO-BID SET')}\n"
        f"I'll bid on your behalf, one step at a time, up to *{max_amount} Coins* "
        "for the current player — no need to keep watching!"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

    # If your standing max already beats the current highest, jump in right away.
    if current_highest is None or max_amount >= minimum_required:
        if state["highest_bidder_id"] != user.id:
            await apply_bid(context, user.id, minimum_required, is_auto=True)


# ---------------------------------------------------------------------
# /bidhistory — every bid placed on the currently (or most recently)
# live player, in order.
# ---------------------------------------------------------------------
async def bid_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = db.get_auction_state()
    if not state or not state["current_player_id"]:
        await update.message.reply_text("⚠️ No player is currently live for bidding.")
        return

    player = db.get_player(state["current_player_id"])
    logs = db.get_bid_log_for_player(state["current_player_id"], state["sequence"])

    lines = [header(f"📜 BID HISTORY — {md(player['full_name']) if player else 'Player'}")]
    if not logs:
        lines.append("No bids yet on this player.")
    else:
        for i, row in enumerate(logs, start=1):
            captain = db.get_captain(row["captain_telegram_id"])
            name = captain["team_name"] if captain else "Unknown"
            tag = "🤖" if row["is_auto"] else "👤"
            lines.append(f"{i}. {tag} *{md(name)}* — {row['amount']} Coins")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------------------------------------------------------------------
# /mycoins
# ---------------------------------------------------------------------
async def my_coins(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    captain = db.get_captain(user.id)

    if not captain:
        await update.message.reply_text("⚠️ Only registered captains have an Auction Coins balance.")
        return

    text = (
        f"{header('💰 REMAINING COINS')}\n"
        f"*{captain['coins']}* Coins"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


# ---------------------------------------------------------------------
# /myplayers
# ---------------------------------------------------------------------
async def my_players(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    captain = db.get_captain(user.id)

    if not captain:
        await update.message.reply_text("⚠️ Only registered captains have a squad.")
        return

    squad = db.get_squad(user.id)

    lines = [header(f"🏏 {captain['team_name'].upper()} SQUAD")]
    if not squad:
        lines.append("No players purchased yet.")
    else:
        for i, row in enumerate(squad, start=1):
            lines.append(f"{i}. {mention(row['player_name'], row['player_telegram_id'])}")

    spent = sum(row["price"] for row in squad if row["price"])
    lines.append(DIVIDER)
    lines.append(f"Total Players Purchased: *{len(squad)}*")
    lines.append(f"Coins Spent: *{spent}*")
    lines.append(f"Coins Remaining: *{captain['coins']}*")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------------------------------------------------------------------
# /unsold
# ---------------------------------------------------------------------
async def unsold_players(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    results = db.get_unsold_results()

    if not results:
        text = f"{header('❌ UNSOLD PLAYERS')}\nNo players are currently unsold. 🎉"
        await update.message.reply_text(text, parse_mode="Markdown")
        return

    lines = [header("❌ UNSOLD PLAYERS")]
    for i, row in enumerate(results, start=1):
        lines.append(f"{i}. {mention(row['player_name'], row['player_telegram_id'])}")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------------------------------------------------------------------
# /auctionhistory
# ---------------------------------------------------------------------
async def auction_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    history = db.get_auction_history()

    if not history:
        text = f"{header('📜 AUCTION HISTORY')}\nNo players have been auctioned yet."
        await update.message.reply_text(text, parse_mode="Markdown")
        return

    lines = [header("📜 AUCTION HISTORY")]
    for row in history:
        player_tag = mention(row["player_name"], row["player_telegram_id"])
        if row["status"] == "Sold":
            team_tag = mention(row["team_name"], row["captain_telegram_id"])
            lines.append(f"{player_tag} → {team_tag} → {row['price']} Coins")
        else:
            lines.append(f"{player_tag} → Unsold")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------------------------------------------------------------------
# /auctionstats — headline numbers across the whole auction
# ---------------------------------------------------------------------
async def auction_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    stats = db.get_auction_stats()

    lines = [header("📊 AUCTION STATS")]
    lines.append(f"✅ Players Sold: *{stats['sold_count']}*")
    lines.append(f"❌ Players Unsold: *{stats['unsold_count']}*")
    lines.append(f"💰 Total Revenue: *{stats['total_revenue']} Coins*")
    lines.append(f"📈 Average Sale Price: *{round(stats['avg_price'], 1)} Coins*")
    lines.append(DIVIDER)

    highest = stats["highest_sale"]
    if highest:
        lines.append(
            f"🏆 Highest Sale: {mention(highest['player_name'], highest['player_telegram_id'])} "
            f"→ *{highest['price']} Coins* ({md(highest['team_name'])})"
        )
    else:
        lines.append("🏆 Highest Sale: —")

    top = stats["top_spender"]
    if top:
        lines.append(
            f"👑 Biggest Spender: *{md(top['team_name'])}* — {top['spent']} Coins on {top['players_bought']} players"
        )
    else:
        lines.append("👑 Biggest Spender: —")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


def get_auction_bidding_handlers() -> list:
    return [
        CommandHandler("bid", place_bid),
        CommandHandler("autobid", auto_bid),
        CommandHandler("bidhistory", bid_history),
        CommandHandler("mycoins", my_coins),
        CommandHandler("myplayers", my_players),
        CommandHandler("unsold", unsold_players),
        CommandHandler("auctionhistory", auction_history),
        CommandHandler("auctionstats", auction_stats),
    ]
