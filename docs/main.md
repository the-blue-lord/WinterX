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
| Per-link price filters | Supports optional minimum and maximum prices |
| Keyword filters | Supports comma-separated include and exclude terms; slash-delimited regular expressions are also accepted |
| Duplicate suppression | Stores a last-seen listing ID independently for each link in MariaDB |
| Discord notifications | Sends listing embeds to the parent monitor channel; optional per-link DMs are off by default |
| Monitor management | `/monitor` creates or removes monitor channels; `/link` manages searches inside them |
| Interactive dashboard | Posts account, filter, and Autocop panels with persistent Discord components |
| Autocop controls | Users enable it on their own links; per-user limits come from the assigned plan |
| Data migration | The first startup with schema version `monitor_link_structure_v2` clears legacy monitor, link, and seen-item data |

## 3. Runtime architecture

### Startup sequence

1. `bot.py` loads `.env` from the project directory and requires `DISCORD_TOKEN`.
2. The bot connects to Discord and runs `on_ready`.
3. `core.database.init_db()` opens the MariaDB pool, creates Autocop tables, and
   applies the one-time monitor/link schema migration. That migration drops old
   monitor, link, and `seen_items` rows and creates the normalized schema.
4. The command cog is registered, then monitor channels are reconciled with the
   category configured by `MONITOR_PARENT_CHANNEL_ID`. The monitor cog starts
   only when channel migration succeeds; slash commands remain available if it
   fails.
5. Persistent dashboard views are registered and application commands are
   synchronized.
6. On shutdown, the bot closes the MariaDB pool.

The command prefix is `!`. Slash commands are the primary interface for
managing monitors; `/test` and the main dashboard panel also have
prefix-command versions.

### Monitoring loop

`MonitorCog` runs a loop that wakes every 0.3 seconds. It loads active links,
checks whether each link's configured interval has elapsed, and searches
Vinted for up to 15 newest listings. Links use a 20-second default interval.

For each monitor, the bot:

1. Compares result IDs with that link's saved last-seen ID and processes
   only greater IDs.
2. Formats the listing and applies the link's price and keyword filters.
3. If the listing passes, attempts checkout only when Autocop is enabled for
   that link and the user's safeguards allow it.
4. Sends the listing alert with Autocop's status in the same message, whether
   checkout was disabled, blocked, failed, or received an HTTP response.
5. Saves the listing ID as that link's new cursor, including when it does
   not match the user's filters.

When the bot starts, it runs a non-notifying search for every active link and
advances each cursor to at least the greatest current item
ID. It never lowers an existing cursor; if no IDs are returned, the cursor stays
unchanged. Creating or editing a link also uses the greatest current result,
and edits cannot lower the saved cursor.

## 4. Discord commands

### `/setup`

Checks that the monitor category and command text channel listed in `.env`
exist in the current server. It never creates or modifies them. If an ID is
missing or cannot be found, create the category or channel yourself, add its
ID to `.env`, and run `/setup` again.

### `/help`

Shows an interactive, private guide. Choose **monitor** or **link** to see the
available subcommands, then select a page or use the previous/next/up buttons
to navigate. To open a page directly, use the optional `command` value, such as
`/help command:link aggiungi`. The help content is organized under
`help_pages/` to mirror the slash-command hierarchy.

### Dashboard commands

Each `/dashboard` panel subcommand posts one interactive panel in the channel
where it is invoked:

- `/dashboard main` and `!dashboard` — account/token controls and delivery information.
- `/dashboard monitor` — add monitor channels and links, or list monitors.
- `/dashboard autocop` — per-link Autocop controls.
- `/dashboard help` — publishes the same interactive guide as `/help`, publicly.

The public help message is not changed by navigation clicks. Each user gets a
private help message on their first selection, and subsequent navigation updates
only that private message.

### `/autocop imposta`

Opens a private modal for your personal Vinted token. If a token is already saved,
the modal pre-fills it so you can keep or replace it. The token is encrypted in
MariaDB and associated with your Discord user ID. This is the only Autocop value
users need to configure; shipping and payment are still checked and completed
manually on Vinted.

The **Guida** button on the monitor panel also posts that public guide as a
separate message. Other dashboard controls leave the original panel unchanged
and respond privately; form submissions likewise return private confirmations.

Calling a command again posts another copy of that panel; it does not edit or
remove previously posted messages. The bot needs **View Channel**, **Send
Messages**, and **Embed Links** in the current channel. The category in
`MONITOR_PARENT_CHANNEL_ID` remains only the parent for monitor text
channels; it can differ from the channel where `/dashboard monitor` is run.

### `/monitor`

- `/monitor aggiungi` opens a name modal, then creates a dedicated text channel
  inside the category configured by `MONITOR_PARENT_CHANNEL_ID`. A monitor is
  initially empty; add searches with `/link aggiungi`.
- `/monitor rimuovi` offers only the invoking user's monitors in the current
  server. Removing one deletes its channel and cascades to every associated
  link. The bot requires **Manage Channels** and access to the configured
  category. It creates text channels, but does not create the category.

Monitor channels and their link rows are stored in MariaDB. Creation is
confirmed ephemerally with a link to the new channel; the channel itself gets
an introductory embed. The dashboard's **Aggiungi monitor** button uses the
same name modal.

### `/link`

- `/link aggiungi` first opens a modal to choose one of the user's monitors in
  the current server. After **Configura link**, the search form asks for a name,
  Vinted search URL, optional price bounds, and optional excluded words.
- `/link elenco` lists the user's links, their parent monitors, and destination
  channels.
- `/link rimuovi link:<link>` deletes that link only; its monitor/channel stays.
- `/link modifica link:<link>` reopens the search form with saved values.
- `/link informazioni link:<link>` displays the saved search and settings.
- `/link dm link:<link> enabled:<Sì|No>` independently controls optional DMs.
  DMs are disabled by default; channel notifications are not affected.
- `/link autocop link:<link> enabled:<Sì|No>` independently controls checkout
  attempts. Autocop is disabled by default for every new link.

The link form validates prices and checks that the URL contains `vinted.`; it is
not full hostname validation. When a link is created or its URL changes, the
bot stores the greatest current result ID as its starting cursor so old results
are not replayed.

An alert is still published to the monitor channel if Autocop is disabled,
blocked, or fails. The embed reports the attempt outcome and includes a manual
checkout button when available. A successful HTTP response does not guarantee
reservation or purchase; verify on Vinted and pay manually.

### `/test` and `!test`

Fetches a live result using the first saved link URL (or a built-in Ralph
Lauren search when there are no links) and sends a sample listing through the
normal alert path to the current channel. It is not a synthetic test listing
and depends on Vinted being reachable.

## 5. Interactive dashboard details

### Account panel

- **I Miei Account** shows whether your personal token is configured, your
  current Autocop plan, and its per-user daily limits.
- **+ Collega Account** and `/autocop imposta` open the private token modal;
  saved tokens are prefilled and stored encrypted in MariaDB under your Discord
  user ID.
- **Spedizione** reminds users to verify delivery details manually in the
  Vinted checkout.
- **Guida** displays account instructions.

The account status does not validate the token with Vinted. Each user manages
only their own token. `AUTOCOP_ENCRYPTION_KEY` must be set in `.env`; keep it
secret and back it up securely because tokens cannot be decrypted without it.

### Monitor panel

- **Aggiungi monitor** opens the monitor-name modal.
- **Aggiungi link** asks which monitor should contain the link, then opens the
  search form.
- **I miei monitor** lists the user's monitor channels and link counts.
- **Guida** displays instructions.

### Autocop panel

- **Configura Autocop** opens a panel containing only the current user's links.
- The selector and **Seleziona Tutti / Deseleziona Tutti** affect only that
  user's links. Database updates also constrain the owner ID, so a crafted
  component interaction cannot change another user's settings.
- The selector displays at most 25 links, following Discord's select-menu
  limit; the all/none buttons apply to all of the current user's links.

The link's `autocop_enabled` flag controls its preference. Selecting a link is
an explicit opt-in to live checkout attempts for that link; there is no separate
`AUTOCOP_ENABLED` or `DRY_RUN` switch. Leave it disabled to prevent attempts.
Each user connects their own token through the private account panel.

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
configured channel. It is also sent to the link owner's DM only when DM
notifications are enabled for that link.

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

The link's Autocop action is a checkout **attempt**, not a purchase. In live
mode, the bot issues a GET request to a Vinted checkout URL and reports the HTTP
status. Even a successful HTTP response does not prove that Vinted reserved the
item or completed a purchase; the user must verify the result and complete any
payment manually. The bot does not submit payment.

Each user has a separately encrypted Vinted token and can enable or disable
Autocop for their own links. The database checks the link owner when
saving those preferences and when authorizing a checkout attempt. Live attempts
require:

1. The link's `autocop_enabled` flag is enabled.
2. The link owner has a decryptable Vinted token; the listing has a valid
   positive ID and price and is denominated in EUR.
3. The daily checkout-attempt limits have not been reached.

An enabled link sends live checkout attempts; there is no dry-run mode.
Each HTTP checkout uses a separate session so one user's credentials or
cookies are not reused for another user.

There are three plan limits, applied separately to each user per UTC day:
**Base** (50 EUR / 3 attempts), **Medio** (100 EUR / 5 attempts), and
**Grande** (250 EUR / 10 attempts). The active plan is read from the
`autocop_user_plans` table and assigned manually by the database administrator.
Users without a row receive **Base** limits.

To assign or change a plan, upsert the user's Discord ID and plan key:

```sql
INSERT INTO autocop_user_plans (user_id, plan_key)
VALUES (123456789012345678, 'medio')
ON DUPLICATE KEY UPDATE plan_key = VALUES(plan_key);
```

Allowed keys are `base`, `medio`, and `grande`. Deleting a user's row resets
their effective plan to **Base**:

```sql
DELETE FROM autocop_user_plans WHERE user_id = 123456789012345678;
```

MariaDB stores each user's attempted listing value and count by UTC date;
attempts are reserved transactionally before the network call and remain
counted if the request fails. A listing ID can be attempted once per user,
including across bot restarts. These are limits on checkout attempts, not a
record of actual spending.

The alert includes Autocop's status in the same listing message, including
when Autocop is disabled for that link, blocked, failed, or receives an
HTTP response.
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

- `monitors` — name, Discord channel and guild IDs, and owner ID.
- `links` — Vinted search URL, monitor ID, filters, interval, per-link DM and
  Autocop preferences, and the link's `last_seen_item_id` cursor. Deleting a
  monitor cascades to its links.
- `settings` — key/value settings, including the one-time
  `monitor_link_structure_v2` migration marker. The old `autocop_global` value
  no longer gates attempts.
- `autocop_user_credentials` — encrypted Vinted token per Discord user.
- `autocop_user_plans` — one manually assigned active plan per Discord user;
  users without an entry use the Base plan.
- `autocop_user_daily_usage` — attempted listing value and count per user and
  UTC date.
- `autocop_user_attempts` — one persistent checkout-attempt record per user
  and listing ID.
- `autocop_daily_usage` and `autocop_attempts` — legacy tables from the former
  shared-token implementation; new attempts do not use them.

Each link advances its own cursor independently, so the same listing may be
sent by multiple links if it matches each link's search and filters.
The cursor advances only to the greatest numeric ID seen; IDs equal to or below
the cursor are ignored. Each search examines only the newest 15 API listings.

The first startup without the `monitor_link_structure_v2` marker intentionally
drops the old `monitors`, `links`, and `seen_items` tables before creating the
new schema. This clears legacy monitor/link data so users can create monitors
and links with the new hierarchy. It does not intentionally delete Autocop
credentials, plans, daily usage, or attempt history. Back up MariaDB before
starting the bot if old records might still be needed.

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
| `AUTOCOP_ENCRYPTION_KEY` | Needed to save tokens | Fernet key used to encrypt user tokens in MariaDB; generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `MONITOR_PARENT_CHANNEL_ID` | No | Existing monitor category ID; defaults to `0` (unconfigured) |
| `COMMAND_CHANNEL_ID` | No | Existing command channel ID; defaults to `0` (unconfigured) |

Do not store a shared `VINTED_TOKEN` in `.env`; users add their own tokens
through `/autocop imposta` or `/dashboard main`. Keep `AUTOCOP_ENCRYPTION_KEY`
stable and backed up:
if it is lost, each user must configure their token again. The former
`MAX_DAILY_BUDGET` and `MAX_DAILY_ACTIONS` variables are no longer used; limits
come from `autocop_user_plans`.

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
verifies configured IDs, creates monitor text channels inside the configured
category, and does not create categories.

## 10. Operational considerations and limitations

- Vinted HTTP calls use synchronous requests from async Discord handlers and
  the monitor loop. Slow Vinted responses can block the bot's event loop.
- Each search examines only the newest 15 results. If more than 15 new items
  appear between checks, older items may not be observed.
- A single exception while processing links is caught around the whole loop
  iteration; remaining links may wait until the next iteration.
- Alert delivery errors are caught inside `send_alert()`. The monitor then
  advances its cursor even if channel delivery or an enabled DM failed, so it
  may not retry.
- The monitor's last-check timestamps and Autocop limits are process-local.
  Running multiple bot instances is not coordinated and may cause duplicate
  work.
- Monitor and token data are scoped to their Discord user owner; each user can
  configure Autocop independently in a shared deployment.
- The `/dashboard` command creates new panel messages each time it is run.
- `on_ready` performs cog setup and command synchronization each time Discord
  reports the client ready; repeated reconnect behavior should be monitored.

## 11. Source map

| File | Responsibility |
|---|---|
| `bot.py` | Loads configuration, starts Discord client, initializes cogs and database |
| `cogs/commands.py` | Prefix/slash commands, server setup, monitor and link management |
| `cogs/monitor.py` | Periodic checks, filtering orchestration, alert delivery, Autocop trigger |
| `core/dashboard_views.py` | Account, monitor/link, and Autocop dashboard components |
| `core/monitor_channels.py` | Creates, resolves, and migrates monitor text channels |
| `core/autocop.py` | Strict Autocop configuration, admin allow-list, limits, and result model |
| `core/vinted_client.py` | Search URL parsing, Vinted catalogue requests, formatting and filters |
| `core/vinted_actions.py` | Checkout request and currently stubbed offer/favourite-related actions |
| `core/views.py` | Item action view and offer modal; not currently attached to monitor alerts |
| `core/database.py` | MariaDB schema, pool lifecycle, monitor/link and Autocop data operations |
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
