# Cricket Registration & Auction Bot

A modular Telegram bot built with **python-telegram-bot v22+** covering:
registration, profiles, admin moderation, and a **live player auction**
with timers, bidding, and coin economy.

## Project Structure

```
cricket_registration_bot/
├── main.py                     # Application entry point
├── config.py                   # Environment-based configuration
├── requirements.txt
├── .env.example
├── database/
│   ├── __init__.py
│   └── database.py             # SQLite schema + all CRUD/stat/auction helpers
├── handlers/
│   ├── __init__.py
│   ├── registration.py         # /register conversation (captain & player)
│   ├── profile.py              # /profile
│   ├── edit_profile.py         # /editprofile, /changecategory conversation
│   ├── admin.py                # Registration admin commands
│   ├── auction_engine.py       # Shared auction state machine + timers
│   ├── auction_admin.py        # Admin auction controls
│   └── auction_bidding.py      # /bid, /mycoins, /myplayers, /unsold, /auctionhistory
├── keyboards/
│   ├── __init__.py
│   ├── register.py              # Role & category inline keyboards
│   └── edit.py                  # Edit-profile inline keyboard
└── utils/
    ├── __init__.py
    └── formatting.py            # Shared premium-style message helpers
```

> **Scope note:** the original brief for this bot excluded match/tournament/
> gameplay features. The auction system below was added afterward at the
> user's request and lives entirely in its own modules
> (`auction_engine.py`, `auction_admin.py`, `auction_bidding.py`) so the
> core registration system stays untouched and easy to strip back out if
> needed.

## Commands

### Everyone
| Command | Description |
|---|---|
| `/start` | Welcome message |
| `/register` | Register as Captain or Player (one-time) |
| `/profile` | View your registration profile |
| `/editprofile` | Update your name / category / team name |
| `/changecategory` | Shortcut to change a player's category directly |
| `/cancel` | Cancel an in-progress registration or edit |
| `/unsold` | List all unsold players |
| `/auctionhistory` | Full auction results, in auction order |
| `/auctionstats` | Headline stats: revenue, highest sale, biggest spender |
| `/bidhistory` | Every bid placed on the currently live player |
| `/teams` | Every team, its captain, and its full squad |
| `/team <name>` | One specific team's captain and squad |
| `/captains` | List of all captains |
| `/playerteam` | (Players) check which team bought you |

### Captains only
| Command | Description |
|---|---|
| `/bid <amount>` | Place a bid on the currently live player |
| `/autobid <max>` | Set a standing max — the bot auto-bids for you up to this ceiling |
| `/mycoins` | Show your remaining Auction Coins |
| `/myplayers` | Show your squad, coins spent/remaining |

### Admins only (configured via `ADMIN_IDS`)
| Command | Description |
|---|---|
| `/openregistration` | Re-open registration for new users |
| `/closeregistration` | Pause new registrations |
| `/players` | Show registration statistics by category |
| `/approve <user_id>` | Mark a registration as approved |
| `/reject <user_id>` | Mark a registration as rejected |
| `/deleteplayer <user_id>` | Remove a captain or player from the database |
| `/exportplayers` | Export all registrations as a CSV file |
| `/startauction` | Start the auction with the first queued player |
| `/nextplayer` | Resolve the current player (if live) and load the next one |
| `/pause` | Freeze the timer and block new bids |
| `/resume` | Resume with the exact remaining time |
| `/endauction` | Finalize the auction and post a full summary |
| `/undosale` | Reverse the most recent sale (refund coins, requeue the player) |

## Setup

1. **Move into the project folder**:
   ```bash
   cd cricket_registration_bot
   ```

2. **Create a virtual environment** (recommended):
   ```bash
   python -m venv venv
   source venv/bin/activate   # Windows: venv\Scripts\activate
   ```

3. **Install dependencies** (note the `[job-queue]` extra — required for
   the auction timers):
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables**:
   Copy `.env.example` to `.env` and fill in your values:
   ```bash
   cp .env.example .env
   ```
   - `BOT_TOKEN`: get one from [@BotFather](https://t.me/BotFather).
   - `CAPTAIN_GROUP_ID` / `PLAYER_GROUP_ID` / `AUCTION_GROUP_ID`: numeric
     IDs (negative numbers, e.g. `-1001234567890`) of the groups the bot
     should post to. The bot must be a member (and able to post) in each.
   - `ADMIN_IDS`: comma-separated numeric Telegram user IDs allowed to run
     admin commands. Get your own numeric ID from
     [@userinfobot](https://t.me/userinfobot).
   - `STARTING_COINS`, `BASE_PRICE`, `BID_TIMER_SECONDS`, `TIMER_TICK_SECONDS`:
     tune the auction economy and pacing.

5. **Run the bot**:
   ```bash
   python main.py
   ```

## How the Auction Works

1. **Queue** — every *approved* player (default: all registered players,
   unless an admin `/reject`s one) is automatically in the auction queue,
   ordered strictly by registration time. No separate queue table is
   needed; this ordering is derived directly from `registered_at`.

2. **Starting** — `/startauction` loads player #1, posts the auction card
   to `AUCTION_GROUP_ID`, and starts a 60-second timer (configurable).

3. **Bidding** — any registered captain can run `/bid <amount>` from
   anywhere (DM or group). Bids must beat the current highest bid (or meet
   the base price if it's the first bid) and must not exceed the
   captain's coin balance. The auction card is edited in place every time
   a valid bid lands, and periodically (every `TIMER_TICK_SECONDS`) to
   refresh the countdown.

   - **Anti-snipe protection** — if a valid bid lands with
     `ANTI_SNIPE_TRIGGER_SECONDS` or fewer left on the clock, the timer
     is extended by `ANTI_SNIPE_EXTEND_SECONDS` instead of letting the
     round end right after. This stops someone from winning by bidding
     in the last second.
   - **Auto-bid (`/autobid <max>`)** — a captain can set a standing max
     for the current player instead of watching and re-bidding manually.
     Whenever someone else outbids them (and their max still covers it),
     the bot automatically counter-bids on their behalf, one increment
     at a time — the same idea as eBay's proxy bidding.
   - **`/bidhistory`** — shows every bid placed on the currently live
     player, in order, so captains can see how the round unfolded.

4. **Resolving** — when the timer hits zero, the bot automatically
   announces **SOLD** (deducting coins from the winning captain and
   recording the result) or **UNSOLD** if nobody bid. The engine then
   waits for an admin to call `/nextplayer` to continue — this keeps
   admins in control of pacing between players.

5. **Pause / Resume** — `/pause` freezes the timer and blocks new bids,
   remembering exactly how much time was left. `/resume` continues from
   that exact point rather than restarting the full 60 seconds.

6. **Ending** — `/endauction` resolves any player still live, marks the
   auction as ended, and posts a full summary (players sold/unsold, and
   each captain's coins spent/remaining/players purchased). Because
   results and remaining coins are persisted, players not yet auctioned
   are still in the queue if you `/startauction` again later.

### Design notes specific to the auction

- **Single auction at a time.** All state lives in one `auction_state`
  row in SQLite — this keeps the whole system simple and matches a
  single-room auction event. Running multiple concurrent auctions isn't
  supported.
- **Timers use PTB's JobQueue**, which requires the `[job-queue]` extra
  (installs APScheduler) — already included in `requirements.txt`. If
  it's missing, the bot logs a warning at startup and the auction timers
  simply won't fire.
- **Coins are not auto-reset** between auction sessions — they persist on
  the `captains` table so a captain's balance carries across
  pause/resume/end. If you want to run a completely fresh auction with
  everyone back at `STARTING_COINS`, that currently requires a manual
  database update (not exposed as a command, to avoid accidentally
  wiping results).
- **Because there's no in-memory auction process**, a bot restart while
  an auction is mid-player will lose the live countdown (the "phase"
  timer isn't automatically resumed on startup). Everything else
  (coins, results, queue) is safely persisted; use `/resume` after a
  restart isn't automatic — call `/nextplayer` or `/pause`+`/resume` to
  re-sync if this happens.

## Database Schema

**captains** — `id, telegram_id, username, full_name, team_name, approval_status, coins, registered_at`

**players** — `id, telegram_id, username, full_name, category, status, approval_status, auction_status, registered_at`

**settings** — `key, value` (currently used for `registration_open`)

**auction_results** — `id, sequence, player_telegram_id, player_name, category, captain_telegram_id, team_name, price, status, created_at`

**auction_state** — single row (`id = 1`): `status, current_player_id, highest_bid, highest_bidder_id, remaining_seconds, phase_started_at, chat_id, message_id, sequence`

## Design Notes (Registration System)

- **SQLite access is synchronous** but every call from a handler runs
  through `asyncio.to_thread(...)`, so the bot's event loop is never
  blocked by disk I/O.
- **Duplicate registration** is blocked both at the database level
  (`UNIQUE` on `telegram_id`) and checked before/after each step.
- **Registration open/close** is a simple settings-table flag checked at
  the start of `/register`. Already-registered users can always use
  `/profile` and `/editprofile` regardless of this flag.
- Group/channel notification failures (bot not added, missing permission)
  are logged and fail softly — the user's own confirmation still goes
  through even if the group post doesn't.
