"""
Team-viewing commands:
  /teams        - every team, its captain, and full squad
  /team <name>  - one specific team's captain and squad
  /playerteam   - a player checks which team picked them
  /captains     - list of all captains
"""

import logging

from telegram import Update
from telegram.ext import ContextTypes, CommandHandler

from database import database as db
from utils.formatting import md, header, mention, DIVIDER

logger = logging.getLogger(__name__)


def _team_block(captain) -> str:
    squad = db.get_squad(captain["telegram_id"])
    lines = [
        f"👑 *{md(captain['team_name'])}* — {mention(captain['full_name'], captain['telegram_id'])}"
    ]
    if not squad:
        lines.append("   No players yet.")
    else:
        for i, row in enumerate(squad, start=1):
            lines.append(f"   {i}. {mention(row['player_name'], row['player_telegram_id'])}")
    return "\n".join(lines)


# ---------------------------------------------------------------------
# /teams
# ---------------------------------------------------------------------
async def teams_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    captains = db.get_all_captains()

    if not captains:
        await update.message.reply_text(
            f"{header('🏆 ALL TEAMS')}\nNo teams have registered yet.", parse_mode="Markdown"
        )
        return

    lines = [header("🏆 ALL TEAMS"), ""]
    for captain in captains:
        lines.append(_team_block(captain))
        lines.append("")
    lines.append(DIVIDER)

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------------------------------------------------------------------
# /team <team name>
# ---------------------------------------------------------------------
async def team_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("⚠️ Usage: `/team <team name>`", parse_mode="Markdown")
        return

    team_name = " ".join(context.args).strip()
    captain = db.get_captain_by_team_name(team_name)

    if not captain:
        await update.message.reply_text(
            f"⚠️ No team found named *{md(team_name)}*.", parse_mode="Markdown"
        )
        return

    text = f"{header('🏏 TEAM DETAILS')}\n{_team_block(captain)}"
    await update.message.reply_text(text, parse_mode="Markdown")


# ---------------------------------------------------------------------
# /playerteam
# ---------------------------------------------------------------------
async def player_team_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user

    player = db.get_player(user.id)
    if not player:
        await update.message.reply_text("⚠️ Only registered players can use this command.")
        return

    result = db.get_sold_result_for_player(user.id)
    if not result:
        text = f"{header('🏏 YOUR TEAM')}\nYou haven't been picked by a team yet."
        await update.message.reply_text(text, parse_mode="Markdown")
        return

    captain = db.get_captain(result["captain_telegram_id"])
    text = (
        f"{header('🏏 YOUR TEAM')}\n"
        f"👑 Team: *{md(result['team_name'])}*\n"
        f"💰 Sold Price: *{result['price']} Coins*"
    )
    if captain:
        text += f"\n🧑‍✈️ Captain: {mention(captain['full_name'], captain['telegram_id'])}"

    await update.message.reply_text(text, parse_mode="Markdown")


# ---------------------------------------------------------------------
# /captains
# ---------------------------------------------------------------------
async def captains_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    captains = db.get_all_captains()

    if not captains:
        await update.message.reply_text(
            f"{header('👑 ALL CAPTAINS')}\nNo captains have registered yet.", parse_mode="Markdown"
        )
        return

    lines = [header("👑 ALL CAPTAINS")]
    for i, captain in enumerate(captains, start=1):
        lines.append(
            f"{i}. {mention(captain['full_name'], captain['telegram_id'])} — *{md(captain['team_name'])}*"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


def get_teams_handlers() -> list:
    return [
        CommandHandler("teams", teams_command),
        CommandHandler("team", team_command),
        CommandHandler("playerteam", player_team_command),
        CommandHandler("captains", captains_command),
    ]
