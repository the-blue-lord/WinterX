# WinterX Bot — Main Documentation

## 1. Overview

WinterX is a Discord bot that monitors Vinted search results, applies price and
keyword filters, and posts matching listings to Discord and (when configured)
the monitor owner's direct messages. Its interactive dashboard also exposes
Vinted account settings and an Autocop control panel.

The application is written in Python. Discord interactions are implemented with
`discord.py`; Vinted requests use `curl_cffi`; persistent application data is
stored in MariaDB through an asynchronous `aiomysql` connection pool.

This guide describes behavior visible in the current source code. Some Discord
labels describe intended behavior that the implementation does not yet provide;
those differences are called out explicitly below.

## 2. Capability summary

| Capability | Current behavior |
|---|---|
| Vinted search monitoring | Queries the Vinted Italy catalogue API using saved search URLs |
| Per-monitor price filters | Supports optional minimum and maximum prices |
| Keyword filters | Supports comma-separated include and exclude terms; slash-delimited regular expressions are also accepted |
| Duplicate suppression | Stores seen listing IDs in MariaDB and avoids notifying on IDs already recorded |
| Discord notifications | Sends listing embeds to the configured monitor channel and attempts to DM its owner |
| Monitor management | Slash commands create, list, and remove monitors; a setup command creates standard Discord channels |
| Interactive dashboard | Posts account, filter, and Autocop panels with persistent Discord components |
| Autocop controls | Stores global and per-monitor enable flags and checks budget/action counters in process memory |
| SQLite-to-MariaDB migration | The existing SQLite data was imported; the SQLite file is retained as a backup |

## 3. Runtime architecture

### Startup sequence

1. `bot.py` loads `.env` from the project directory and requires `DISCORD_TOKEN`.
2. The bot connects to Discord and runs `on_ready`.
3. `core.database.init_db()` opens the MariaDB pool and creates the `monitors`,
   `seen_items`, and `settings` tables if they do not exist.
4. The command and monitor cogs are registered.
5. Persistent dashboard views are registered, existing monitors are loaded, and
   the Discord application commands are synchronized.
6. On shutdown, the bot closes the MariaDB pool.

The command prefix is `!`. Slash commands are the primary interface for
managing monitors; only `/test` and `/dashboard` also have prefix-command
versions.

### Monitoring loop

`MonitorCog` runs a loop that wakes every 0.3 seconds. It loads active monitors,
checks whether each monitor's configured interval has elapsed, and searches
Vinted for up to 15 newest listings. The default monitor interval is 30 seconds,
but the interval can be set when a monitor is created.

For each new listing, the bot:

1. Skips the listing if its ID is already in `seen_items`.
2. Formats the listing and applies the monitor's price and keyword filters.
3. If the listing passes, optionally invokes Autocop when both global and
   monitor-level Autocop are enabled.
4. Attempts to send a Discord alert.
5. Records the listing ID as seen.

When a monitor is first created, the current result set is marked as seen to
avoid sending a backlog of old listings as new alerts.

## 4. Discord commands

### `/setup`

Creates or reuses the configured monitor category and a commands text channel.
The default category is `📦 | MONITORS`; the default commands channel is
`🤖-commands`. It requires the Discord **Manage Channels** permission.

### `/dashboard` and `!dashboard`

Creates or reuses a `v-dashboard-1` text channel under the monitor category and
posts three interactive panels:

- **Account** — account/token controls and delivery information.
- **Filters** — create and list saved searches.
- **Autocop** — global and per-monitor Autocop controls.

The slash version requires **Manage Channels**. Calling the command again posts
the panels again; it does not edit or remove previously posted panel messages.

### `/add_link`

Creates a monitor from a Vinted search URL and creates or reuses a dedicated
Discord channel. Options:

- `url` — Vinted search URL.
- `name` — monitor name and basis for the channel name.
- `category` — optional Discord category name.
- `min_price`, `max_price` — optional price bounds.
- `whitelisted_words` — comma-separated terms; at least one must match.
- `blacklisted_words` — comma-separated terms; any match excludes the listing.
- `every` — polling interval in seconds; defaults to 30.

The command fetches current results and marks their IDs as already seen. It
stores the invoking user's ID for DM notifications and posts a confirmation in
the command channel.

URL validation is currently a simple check for the substring `vinted.`; it is
not a full hostname or URL validation step.

The command has no explicit moderator/owner permission check in the current
code. Discord permissions still determine whether the bot can create the
requested channels.

### `/list_monitors`

Displays the monitors currently stored in the shared database, including their
channel, interval, and configured price/keyword filters. The current code does
not restrict this list to the invoking user.

### `/remove_link`

Removes a monitor by name. `delete_channel` is optional and defaults to false;
when true, the command also attempts to delete the Discord channel. Removing a
monitor does not remove its rows from `seen_items`.

This command also has no explicit moderator/owner permission check. Because
monitor management is shared, members who can invoke it may affect monitors
created by other members.

### `/test` and `!test`

Fetches a live result using the newest saved monitor URL (or a built-in Ralph
Lauren search when there are no monitors) and sends a sample listing through the
normal alert path to the invoking user and current channel. It is not a
synthetic test listing and depends on Vinted being reachable.

## 5. Interactive dashboard details

### Account panel

- **I Miei Account** displays whether a `VINTED_TOKEN` value is present, the
  `DRY_RUN` display mode, and a displayed budget.
- **+ Collega Account** opens a modal that places the submitted token in the
  process environment and attempts to update `VINTED_TOKEN` in `.env`.
- **Spedizione** explains that the default delivery method/address is managed
  in the Vinted account.
- **Guida** displays account instructions.

The account status text includes fixed account and delivery descriptions; it
does not validate the token with Vinted or verify the displayed account.
The token modal has no owner check and writes the submitted token to the bot's
shared process environment; users who can access that dashboard control can
change the bot-wide Vinted token.

### Filters panel

- **+ Nuovo Filtro** opens a modal for monitor name, search URL, maximum price,
  and blacklisted words. It fetches current results and marks them as seen.
- **I Miei Filtri** lists saved monitors and their Autocop flags.
- **Guida** displays instructions.

The modal does not currently expose minimum price or whitelist controls and
sets its polling interval to 20 seconds. The `/add_link` command has the
broader set of creation options.

### Autocop panel

- **Configura Autocop** opens a panel with a monitor selector and global
  controls.
- **Abilita Autocop / Disabilita Autocop** set the shared `autocop_global`
  setting.
- **Seleziona Tutti / Deseleziona Tutti** set the per-monitor Autocop flag for
  all stored monitors.
- The selector displays at most 25 monitors, following Discord's select-menu
  limit.

Autocop requires both the global setting and a monitor's `autocop_enabled`
flag. These settings are shared across the bot's database, not scoped to a
Discord server or individual user. The interactive controls do not check
whether the person using them owns the selected monitor or has a moderator
role.

## 6. Listing data and filtering

### Vinted search URL parsing

`VintedClient.parse_vinted_url()` converts search query parameters into catalogue
API parameters. It explicitly maps search text, brand, catalogue, size, status,
color, price bounds, and order. The `time`, `page`, and image-search parameters
are ignored; the client starts at page 1 and the monitor overrides the result
limit to 15.

### Matching rules

- Price comparisons use the listing's item price, not the displayed total
  price.
- Include and exclude terms are comma-separated, trimmed, lowercased, and
  matched as substrings against the listing title and brand.
- A term surrounded by `/.../` is treated as a regular expression.
- If an include list is supplied, at least one term must match.
- Any matching exclude term rejects the listing.

Invalid regular expressions are not validated when saved. They can raise an
exception during monitoring.

### Listing embeds

Alerts include the listing title, price, URL, brand, seller, size, condition,
seller rating, and up to four photos. The embed also includes a Discord relative
timestamp generated at send time. An alert is sent to the monitor's configured
channel and the monitor owner's DM when that DM can be resolved.

## 7. Vinted integration and action behavior

### Search and seller information

The client establishes a `curl_cffi` browser-impersonating session, requests the
Vinted home page to obtain its `access_token_web` cookie, then queries
`https://api.vinted.it/svc-catalogue/items`. A rejected/expired search session
triggers one refresh and retry. Seller ratings are fetched from the Vinted user
API and cached in process memory for 15 minutes.

Network errors and non-success responses are logged; catalogue failures return
an empty result list. Consequently, a failed request can look like a search
with no matching listings to the monitor loop.

### Autocop implementation limits

The source can issue a GET request to a Vinted checkout URL when live Autocop is
enabled and `DRY_RUN` is false. It does not inspect the response status before
reporting success, and an exception also returns a success-shaped result and
checkout URL. The code therefore does **not** verify that Vinted reserved an
item or completed a purchase. Dashboard copy about a guaranteed lock or a
specific reservation duration is not verified by the implementation.

Budget and action limits are `MAX_DAILY_BUDGET` (default `500.0`) and
`MAX_DAILY_ACTIONS` (default `20`). The counters are in memory, are not reset at
midnight, and reset when the bot process restarts. The account panel displays a
different fallback budget (`100.0`) when `MAX_DAILY_BUDGET` is unset.

The monitoring path defaults `DRY_RUN` to `true`. The separate
`ItemActionsView` calls the action method without passing `dry_run`, whose
default is `false`; that view is currently not attached to listing alerts.

### Offers, favourites, and alert buttons

The offer modal currently replies with a confirmation-style Discord message; it
does not submit an offer to Vinted. `favourite_item()` also returns a success
message without making a Vinted API call.

The listing-alert view currently adds a link button and a **Fai Offerta** button
with an item-specific `custom_id`, but does not attach a callback to that
button. `ItemActionsView`, which contains offer/autobuy/favourite callbacks, is
not used by the current alert sender. These advertised actions should therefore
be considered incomplete or inactive.

## 8. Database and data lifecycle

The bot connects to MariaDB using the `MARIADB_*` variables in `.env`. The pool
allows up to 10 connections. Tables are created at startup:

- `monitors` — search URL, channel and owner IDs, interval, filters, and
  Autocop flags.
- `seen_items` — listing ID, associated monitor ID, title, price, and timestamp.
- `settings` — key/value settings, including the global Autocop flag.

`seen_items.item_id` is the primary key, so listing deduplication is global
across monitors. If one monitor sees a listing first, another monitor will skip
that listing even if its own search/filter matches. Seen rows are not
automatically deleted and continue to accumulate. Monitor deletion does not
cascade to seen rows because the schema defines no foreign-key cleanup.

The legacy SQLite file at `data/vinted_bot.sqlite` is retained as a backup; the
running application uses MariaDB. The SQLite-to-MariaDB import completed with
9 monitor rows, 133 seen-item rows, and 1 setting row at migration time.

## 9. Configuration and running

The `.env` file is required for runtime configuration and is excluded from Git.
Do not commit it or share its secret values.

| Variable | Required | Purpose / default |
|---|---:|---|
| `DISCORD_TOKEN` | Yes | Discord bot token |
| `MARIADB_USER` | Yes | MariaDB username |
| `MARIADB_PASSWORD` | Yes | MariaDB password |
| `MARIADB_DATABASE` | Yes | Database name |
| `MARIADB_HOST` | No | Defaults to `127.0.0.1` |
| `MARIADB_PORT` | No | Defaults to `3306` |
| `VINTED_TOKEN` | No | Token used by Vinted action requests |
| `DRY_RUN` | No | Defaults to `true` in the monitor Autocop path |
| `MAX_DAILY_BUDGET` | No | Action-side default `500.0` |
| `MAX_DAILY_ACTIONS` | No | Defaults to `20` |
| `DEFAULT_MONITOR_CATEGORY` | No | Defaults to `📦 | MONITORS` |
| `COMMAND_CHANNEL_NAME` | No | Defaults to `🤖-commands` |

Install dependencies with `python -m pip install -r requirements.txt`, then
start with `python bot.py`. `AVVIA.command` is a macOS/Linux-style launcher
that expects a `.venv` directory beside the script.

For prefix commands, the Discord application must have the Message Content
intent enabled in the Developer Portal as well as requested by the bot. Slash
commands are synchronized globally at startup.

## 10. Operational considerations and limitations

- Vinted HTTP calls use synchronous requests from async Discord handlers and
  the monitor loop. Slow Vinted responses can block the bot's event loop.
- Each search examines only the newest 15 results. If more than 15 new items
  appear between checks, older items may not be observed.
- A single exception while processing monitors is caught around the whole loop
  iteration; remaining monitors may wait until the next iteration.
- Alert delivery errors are caught inside `send_alert()`. The monitor then marks
  the item seen even if both DM and channel delivery failed, so it may not retry.
- The monitor's last-check timestamps and Autocop limits are process-local.
  Running multiple bot instances is not coordinated and may cause duplicate
  work.
- There is no per-user or per-server data isolation in database queries or the
  Autocop settings. The bot is currently designed around one shared deployment.
- The `/dashboard` command creates new panel messages each time it is run.
- `on_ready` performs cog setup and command synchronization each time Discord
  reports the client ready; repeated reconnect behavior should be monitored.

## 11. Source map

| File | Responsibility |
|---|---|
| `bot.py` | Loads configuration, starts Discord client, initializes cogs and database |
| `cogs/commands.py` | Prefix/slash commands, server setup, monitor creation/removal/listing |
| `cogs/monitor.py` | Periodic checks, filtering orchestration, alert delivery, Autocop trigger |
| `core/dashboard_views.py` | Account, filter, and Autocop dashboard components |
| `core/vinted_client.py` | Search URL parsing, Vinted catalogue requests, formatting and filters |
| `core/vinted_actions.py` | Checkout request and currently stubbed offer/favourite-related actions |
| `core/views.py` | Item action view and offer modal; not currently attached to monitor alerts |
| `core/database.py` | MariaDB schema, pool lifecycle, monitor/settings/seen-item operations |
| `requirements.txt` | Python package dependencies |
| `data/vinted_bot.sqlite` | Retained legacy SQLite backup; not used by the running bot |

## 12. Documentation and future patch notes

This file is the current project overview. No patch-note file is created for
this documentation change. For each future bot update that is pushed, add one
separate Markdown note under `docs/updates/`, named
`YYYY-MM-DD-short-description.md`. Each note should briefly list:

- the user-visible changes;
- implementation or configuration changes;
- migration or deployment steps, if any;
- tests or checks performed.

Keep `main.md` as the evergreen capability and architecture guide; update it
when the bot's behavior changes, rather than duplicating every release detail
here.
