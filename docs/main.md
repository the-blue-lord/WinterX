# WinterX Bot — Main Documentation

## 1. Overview

WinterX is a Discord bot that monitors Vinted search results, applies price and
keyword filters, and posts matching listings to each monitor's Discord channel
and optionally the monitor owner's direct messages. Its interactive dashboard
also exposes Vinted account settings and an Autocop control panel.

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
| Duplicate suppression | Stores a per-monitor last-seen listing ID in MariaDB |
| Discord notifications | Sends listing embeds to each monitor's channel; optional DMs are off by default |
| Monitor management | Slash commands manage monitors and verify pre-created server channels; the bot does not create text channels or categories |
| Interactive dashboard | Posts account, filter, and Autocop panels with persistent Discord components |
| Autocop controls | Users can enable it on their own monitors; global safety switches and shared checkout limits are enforced |
| SQLite-to-MariaDB migration | The existing SQLite data was imported; the SQLite file is retained as a backup |

## 3. Runtime architecture

### Startup sequence

1. `bot.py` loads `.env` from the project directory and requires `DISCORD_TOKEN`.
2. The bot connects to Discord and runs `on_ready`.
3. `core.database.init_db()` opens the MariaDB pool and creates the `monitors`,
   `seen_items`, and `settings` tables if they do not exist.
4. The command cog is registered, then existing monitors are migrated to
   dedicated text channels inside the category configured by
   `MONITOR_PARENT_CHANNEL_ID` in `.env`. The monitor
   cog starts only when migration succeeds; slash commands remain available if it
   fails.
5. Persistent dashboard views are registered and application commands are
   synchronized.
6. On shutdown, the bot closes the MariaDB pool.

The command prefix is `!`. Slash commands are the primary interface for
managing monitors; `/test` and the main dashboard panel also have
prefix-command versions.

### Monitoring loop

`MonitorCog` runs a loop that wakes every 0.3 seconds. It loads active monitors,
checks whether each monitor's configured interval has elapsed, and searches
Vinted for up to 15 newest listings. The default monitor interval is 30 seconds,
but the interval can be set when a monitor is created.

For each monitor, the bot:

1. Compares result IDs with that monitor's saved last-seen ID and processes
   only greater IDs.
2. Formats the listing and applies the monitor's price and keyword filters.
3. If the listing passes, optionally invokes Autocop when both global and
   monitor-level Autocop are enabled.
4. Attempts to send a Discord alert.
5. Saves the listing ID as that monitor's new cursor, including when it does
   not match the user's filters.

When the bot starts, it runs a non-notifying search for every monitor, including
paused monitors, and advances each cursor to at least the greatest current item
ID. It never lowers an existing cursor; if no IDs are returned, the cursor stays
unchanged. This avoids replaying listings. Creating a monitor or editing its
search also uses the greatest current result, and edits cannot lower the saved
cursor.

## 4. Discord commands

### `/setup`

Checks that the monitor category and command text channel listed in `.env`
exist in the current server. It never creates or modifies them. If an ID is
missing or cannot be found, create the category or channel yourself, add its
ID to `.env`, and run `/setup` again.

### Dashboard commands

Each `/dashboard` subcommand posts one interactive panel in the channel where
it is invoked:

- `/dashboard main` and `!dashboard` — account/token controls and delivery information.
- `/dashboard monitor` — create and list saved searches.
- `/dashboard autocop` — per-monitor Autocop controls.

Calling a command again posts another copy of that panel; it does not edit or
remove previously posted messages. The bot needs **View Channel**, **Send
Messages**, and **Embed Links** in the current channel. The category in
`MONITOR_PARENT_CHANNEL_ID` remains only the parent for per-monitor text
channels; it can differ from the channel where `/dashboard monitor` is run.

### `/monitor add`

Opens the same monitor-creation modal as **+ Nuovo Filtro** in
`/dashboard monitor`. The modal asks for a monitor name, Vinted search URL, minimum and maximum prices,
and excluded words. On submission, the bot creates
or reuses a text channel inside the category configured by
`MONITOR_PARENT_CHANNEL_ID`.
Existing monitors are migrated to channels at startup, and each monitor's
channel ID is stored in MariaDB. The bot creates per-monitor text channels, but
never creates categories.

The command fetches current results and stores the greatest listing ID as the
monitor's starting cursor. It stores the invoking user's ID for optional DM
notifications. Editing a monitor never lowers its saved cursor.
When it creates a new
channel, it posts a setup embed there and tags the owner with the monitor's
search URL and filters. Reusing an existing channel does not post another setup
embed. The user gets an ephemeral embed confirmation with a button linking to the
channel; no public confirmation is sent in the command channel. Future matching
listings are sent to the channel; DMs are sent only when enabled for that monitor.

URL validation is currently a simple check for the substring `vinted.`; it is
not a full hostname or URL validation step. The bot needs access to the
configured category, **Manage Channels** to create monitor channels, **Send
Messages**, and **Embed Links**. Set `MONITOR_PARENT_CHANNEL_ID` in `.env` to
select the category.

The command has no explicit moderator/owner permission check in the current
code. Discord permissions still determine whether the bot can create the
requested monitor channels.

### `/monitor list`

Displays only the invoking user's monitor names and their associated channel
names. The **I Miei Filtri** dashboard button uses the same embed and empty
state.

### `/monitor remove`

Autocomplete shows only the invoking user's monitor names (not their Discord
channel names). Selecting one removes both the monitor and its associated
Discord channel. Removing a monitor does not remove its rows from `seen_items`.

The command only offers and removes monitors owned by the invoking user.

### `/monitor edit`

Autocomplete shows only the invoking user's monitor names (not their Discord
channel names). Selecting one opens the same modal as `/monitor add`, prefilled
with the monitor's current name, search URL, price bounds, and excluded words.
Saving updates that monitor while preserving its Autocop setting, whitelist,
polling interval, and active/paused state.

### `/monitor info`

Selects one of the invoking user's monitors by its name and displays the same
configuration embed used in the monitor channel's setup message. The response is
ephemeral.

### `/monitor dm`

Selects one of the invoking user's monitors and enables or disables its DM
notifications with the **Sì** or **No** option. DM notifications are off by
default for new and existing monitors.

### `/test` and `!test`

Fetches a live result using the newest saved monitor URL (or a built-in Ralph
Lauren search when there are no monitors) and sends a sample listing through the
normal alert path to the current channel. It is not a synthetic test listing
and depends on Vinted being reachable.

## 5. Interactive dashboard details

### Account panel

- **I Miei Account** displays whether a `VINTED_TOKEN` value is present, the
  manual-payment reminder, and the shared daily attempt limits.
- **+ Collega Account** opens a modal that places the submitted token in the
  process environment and attempts to update `VINTED_TOKEN` in `.env`.
- **Spedizione** reminds users to verify delivery details manually in the
  Vinted checkout.
- **Guida** displays account instructions.

The account status does not validate the token with Vinted. The token modal is
restricted to IDs in `AUTOCOP_ADMIN_IDS`; the configured Vinted token is
shared by all users and their monitors.

### Filters panel

- **+ Nuovo Filtro** opens a modal for monitor name, search URL, minimum and
  maximum price, and blacklisted words. It fetches current results and stores
  the greatest listing ID as the monitor's starting cursor.
- **I Miei Filtri** displays the same owner-scoped monitor-list embed as
  `/monitor list`.
- **Guida** displays instructions.

The modal does not expose whitelist controls and sets its polling interval to
20 seconds. `/monitor add` opens it empty; `/monitor edit` opens it with the
selected monitor's current values prefilled.

### Autocop panel

- **Configura Autocop** opens a panel containing only the current user's
  monitors.
- The selector and **Seleziona Tutti / Deseleziona Tutti** affect only that
  user's monitors. Database updates also constrain the owner ID, so a crafted
  component interaction cannot change another user's settings.
- The selector displays at most 25 monitors, following Discord's select-menu
  limit; the all/none buttons apply to all of the current user's monitors.

The user's `autocop_enabled` monitor flag controls their preference.
Selecting a monitor is an explicit opt-in to live checkout attempts for that
monitor; there is no separate `AUTOCOP_ENABLED` or `DRY_RUN` switch. Leave a
monitor disabled to prevent its checkout attempts. `AUTOCOP_ADMIN_IDS` is only
needed to change the shared Vinted token in the dashboard, not to enable
Autocop on one's own monitors. On upgrade, a one-time migration resets the old
Autocop flags so previously selected monitors do not unexpectedly begin live
attempts; each owner must opt in again.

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
timestamp generated at send time. An alert is always sent to the monitor's
configured channel. It is also sent to the monitor owner's DM only when DM
notifications are enabled for that monitor.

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

### Autocop checkout behavior and safeguards

The monitor's Autocop action is a checkout **attempt**, not a purchase. In live
mode, the bot issues a GET request to a Vinted checkout URL and reports the HTTP
status. Even a successful HTTP response does not prove that Vinted reserved the
item or completed a purchase; the user must verify the result and complete any
payment manually. The bot does not submit payment.

Each user can enable or disable Autocop for their own monitors. The database
checks the monitor owner when saving those preferences. Live attempts require:

1. The monitor's `autocop_enabled` flag is enabled.
2. The shared `VINTED_TOKEN` is present, the listing has a valid positive price
   and ID, and its currency is EUR.
3. The daily checkout-attempt limits have not been reached.

An enabled monitor sends live checkout attempts; there is no dry-run mode.
Invalid limit configuration causes startup validation to fail. The Vinted token
and daily caps are shared across users; `AUTOCOP_ADMIN_IDS` restricts who can
replace the token in the dashboard, but is not required for users to toggle
their own monitors.

The default caps are `MAX_DAILY_BUDGET=100.00` and
`MAX_DAILY_ACTIONS=5`. MariaDB stores the sum of attempted listing prices and
attempt count by UTC date; attempts are reserved transactionally before the
network call and remain counted if the request fails. A listing ID can be
attempted only once, including across bot restarts. These are conservative
limits on checkout attempts, not a record of actual spending.

The alert reports blocked, failed, or HTTP-response status explicitly.
Only a 2xx/3xx response produces a manual checkout link, and its label states
that payment must be completed manually. The existing offer and favourite
features do not call Vinted; the misleading offer button was removed from
monitor alerts, and the unused item-action view checks monitor ownership and
uses the same safety gates.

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
  Autocop flags, including each monitor's `last_seen_item_id` cursor.
- `seen_items` — historical listing ID, associated monitor ID, title, price,
  and timestamp. Existing rows are used to initialize cursors during migration;
  active monitoring no longer uses this table for deduplication.
- `settings` — key/value settings, including the one-time per-user Autocop
  opt-in migration marker. The old `autocop_global` value no longer gates
  attempts.
- `autocop_daily_usage` — attempted listing value and count per UTC date.
- `autocop_attempts` — one persistent checkout-attempt record per listing ID.

Each monitor advances its own cursor independently, so the same listing may be
sent by more than one monitor if it matches each monitor's search and filters.
The cursor advances only to the greatest numeric ID seen; IDs equal to or below
the cursor are ignored. Each search examines only the newest 15 API listings.
Legacy `seen_items` rows are not automatically deleted.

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
| `AUTOCOP_ADMIN_IDS` | Optional | Comma-separated Discord user IDs authorized to change the shared Vinted token through the dashboard; not needed to use Autocop |
| `MAX_DAILY_BUDGET` | No | Defaults to `100.00` EUR of attempted listing value per UTC day |
| `MAX_DAILY_ACTIONS` | No | Defaults to 5 checkout attempts per UTC day |
| `MONITOR_PARENT_CHANNEL_ID` | No | Existing monitor category ID; defaults to `0` (unconfigured) |
| `COMMAND_CHANNEL_ID` | No | Existing command channel ID; defaults to `0` (unconfigured) |

Install dependencies with `python -m pip install -r requirements.txt`, then
start with `python bot.py`. `AVVIA.command` is a macOS/Linux-style launcher
that expects a `.venv` directory beside the script.

For prefix commands, the Discord application must have the Message Content
intent enabled in the Developer Portal as well as requested by the bot. Slash
commands are synchronized globally at startup.

Create the monitor category and command text channel manually in Discord before
configuring the bot. Copy their IDs (enable Developer Mode in Discord if needed)
into the corresponding `.env` variables. The dashboard commands publish in
their invocation channel, so no dashboard channel ID is needed. The bot
verifies configured IDs, creates per-monitor text channels inside the configured
category, and does not create categories.

## 10. Operational considerations and limitations

- Vinted HTTP calls use synchronous requests from async Discord handlers and
  the monitor loop. Slow Vinted responses can block the bot's event loop.
- Each search examines only the newest 15 results. If more than 15 new items
  appear between checks, older items may not be observed.
- A single exception while processing monitors is caught around the whole loop
  iteration; remaining monitors may wait until the next iteration.
- Alert delivery errors are caught inside `send_alert()`. The monitor then
  advances its cursor even if channel delivery or an enabled DM failed, so it
  may not retry.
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
| `core/monitor_channels.py` | Creates, resolves, and migrates per-monitor text channels |
| `core/autocop.py` | Strict Autocop configuration, admin allow-list, limits, and result model |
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
