# Vinted Autobuy Engine — Analysis & Implementation Specification

**Version:** 1.0
**Status:** Implementable except §13.5–13.8 (blocked on capture — see §20)
**Audience:** an implementing engineer or model with no prior context
**Scope:** Discord bot that watches Vinted and buys matching items from a user's own account

## Confidence legend

Read this before anything else. Every claim in this document carries one of these:

| Mark | Meaning |
|---|---|
| **[V]** | Verified — observed in the supplied HAR, or exercised live against Vinted, or present in the reverse-engineered endpoint map |
| **[I]** | Inferred — follows necessarily from verified parts of the flow, but the exact wire format is unconfirmed |
| **[?]** | Unknown — resolve empirically before shipping |
| **[H]** | From Vinted's public documentation (partner API) or community consensus |

If you are implementing this, treat **[I]** as "write the code, expect to fix the field names", and treat **[?]** as "spike first". Do not treat **[I]** as **[V]**.

---

## 1. Executive summary

Vinted has no public read/write API. Everything below comes from inspecting the web app, the Android app, and a capture of a real purchase. The system has three hard problems:

1. **Session custody.** Vinted auth is two JWTs bound to a single server-side session id. The refresh token rotates on every use, and replaying a rotated one revokes the whole session. Most naive implementations die here within hours.
2. **Checkout.** The purchase is a multi-step server-side flow with three different identifiers, a reservation hold, and a 3DS challenge. It is the least documented part of the API.
3. **Detection.** Cloudflare + DataDome gate the endpoints. TLS fingerprint, IP reputation, and cadence all matter.

This document specifies all three, plus the Discord surface, the data model, the failure taxonomy, and the test plan.

**Current blockers:** the supplied HAR captured page documents and static assets but zero XHR/Fetch entries. The call that produces `purchase_id` and the call that commits payment are therefore **[I]**, not **[V]**. §20 gives the exact capture procedure needed to close the gap.

---

## 2. Authentication model

### 2.1 The two tokens

Both cookies are JWTs, signed **PS256**, `kid: E57YdruHplAju2cNo1DorH3j27Bu5-_s_OP5PwPihn5M`. **[V]**

Decoded payload of the supplied pair (from `two.vinted.it_cookies.txt`):

| Claim | Value | Meaning |
|---|---|---|
| `account_id` | `3135330164` | account the session belongs to |
| `sub` | `3130952332` | user id |
| `act.sub` | `3130952332` | acting subject, same |
| `anid` | `feff9c30-f42c-4a74-83d2-151da631f8e3` | anon/device id — **matches the `x-anon-id` response header in the HAR** |
| `client_id` | `web` | web client |
| `app_id` | `4` | |
| `aud` | `fr.core.api.vinted.com` | fixed API audience, independent of country |
| `iss` | `vinted-iam-oauth` | |
| `purpose` | `access` / `refresh` | identical structure, different purpose |
| `scope` | `user` | |
| `sid` | `5f92bc0d-1796432819` | **session id — the unit of revocation** |
| `cc` | `IT` | country |
| `iat` | `1796433271` | issued at |
| `exp` (access) | `1796436871` | `iat + 3600` — **60 minutes** |
| `exp` (refresh) | `1797038071` | `iat + 604800` — **7 days** |

Consequences:

- You cannot forge either token (RSA-PSS). You can only rotate.
- `purpose` lets the server distinguish them. Sending a refresh token as an access token fails.
- `aud` is a **single fixed host** (`fr.core.api.vinted.com`) even when `cc=IT` and the cookies are scoped to `.vinted.it`. The token is not country-scoped; the *cookie* is. To operate on another TLD, transplant the same values onto that domain's jar. **[V]/[I]**
- `anid` must be echoed as `X-Anon-Id` and as the `anon_id` cookie. A mismatch is a session-consistency signal. **[V]**

### 2.2 Cookie inventory

| Cookie | Domain | Role | Needed |
|---|---|---|---|
| `access_token_web` | `.vinted.it` | bearer, 60 min | yes |
| `refresh_token_web` | `www.vinted.it` (host-only) | rotation, 7 days | yes |
| `anon_id` | `.vinted.it` | must equal `anid` claim | yes |
| `datadome` | `.vinted.it` | DataDome clearance | yes for writes |
| `cf_clearance` | `.vinted.it` | Cloudflare clearance | yes for writes |
| `__cf_bm` | `.vinted.it` | Cloudflare bot management | yes |
| `_vinted_fr_session` | `.vinted.it` | frontend session | yes |
| `v_*` | `.vinted.it` | UI prefs, view state | carry as-is |

The supplied export contains **only the first two**. That is enough to read if you are lucky and not enough to write reliably. Onboarding must collect the full set.

Note the differing domains: `refresh_token_web` is host-only on `www.`, so the refresh call must target `www.{tld}`.

### 2.3 Session lifecycle

```
login ──► access(60m) + refresh(7d), sid created
             │
   refresh ──┴──► access(60m) + refresh(7d) NEW, old refresh consumed
                                  │
                    replay old refresh ──► whole sid revoked
```

The refresh token is **single-use**. It is also the only thing that keeps the session alive: each successful refresh resets the 7-day clock. A session refreshed every 45 minutes never expires. A session left alone for 7 days dies.

### 2.4 Why the reference product only asks once

Resell Vault asks for the pair once and never again because their backend **takes ownership of the rotation loop**: store, refresh before the 60-minute mark, persist the new pair, repeat. One paste buys an indefinite session.

The failure mode in DIY implementations is not expiry. It is the rotation race:

1. User pastes cookies, then keeps browsing Vinted in the same tab.
2. Browser and bot share one refresh token.
3. Whoever refreshes second presents a consumed token.
4. `sid` is revoked. Everything dies at once.

**Therefore:** onboarding ends with "close the tab or log out", and the bot must be the sole refresher.

---

## 3. The supplied capture

`tot-har-payment-vinted-req.txt`, captured 2026-12-05, `www.vinted.it`, Chromium.

### 3.1 Timeline

| Time (Z) | Call | Type |
|---|---|---|
| 22:59:54 | `GET /items/11101160314-…?referrer=catalog` | document, 1.7 MB |
| 23:00:10 | `GET /checkout?purchase_id=3sqyN2km53Twxq9V5RUX4&order_id=24991927222&order_type=transaction` | document, 1.05 MB |
| 23:00:30 | `GET authentication-devices.checkout.com/sessions-interceptor/sid_ma36hlybttsizgptzllx4by6sy` | XHR (3DS) |
| 23:00:31 | `POST authentication-devices.checkout.com/…/device-information` | XHR (3DS) |
| remainder | fonts, CSS, ~90 JS chunks from `marketplace-web-assets.vinted.com` | static |

### 3.2 Findings

- The checkout is a **full document navigation**, not an in-page transition. **[V]**
- URL carries three distinct ids: `purchase_id` (20-char alphanumeric), `order_id` (numeric), `order_type=transaction`. **[V]**
- `order_type=transaction` denotes a direct purchase. The alternate value for an accepted offer is **[?]**.
- 3DS is delegated to Checkout.com's device-authentication product. The `device-information` POST is the standard 3DS2 browser fingerprint: `threeDSCompInd=U`, `visaVDIOutcome=not_run`, screen `2175x1224`, colour depth 24, TZ offset `-60`. A `sessions-interceptor` GET precedes it. **[V]**
- A challenge was actually raised, so the card on file is enrolled for 3DS. **[V]**

### 3.3 The gap

The capture contains **no Fetch/XHR traffic from vinted.it itself**. No `purchases`, no `checkout/build`, no catalogue calls. The 3DS calls are visible only because they go to a third-party origin.

So: the request that creates `purchase_id` and the request that commits payment are missing. Everything in §13.5–13.8 is reconstructed from flow logic and the reverse-engineered map. §20 fixes this.

### 3.4 What the capture does prove

- Session cookies alone are sufficient to reach and render an authenticated checkout page. No CSRF body token, no signed URL. **[V]**
- The purchase is server-side state keyed by `purchase_id` before any payment interaction. That is what makes programmatic checkout possible at all. **[I]**

---

## 4. Architecture

```
Discord gateway (discord.py)
├─ /link  (cookie modal)                 ┐
├─ /rules (caps, brands, mode)           │ control plane
├─ /autobuy /pause /status /killswitch   ┘
        │
        ▼
Postgres ── users, sessions, rules, seen_items, orders
Redis ───── buy locks, cooldowns, queues
KMS ─────── cookie encryption keys
        │
        ▼
Worker plane (asyncio)
├─ Watcher pool ──► svc-catalogue/items
├─ Matcher ───────► rule filter, dedupe via seen_items
├─ Preflight ─────► item re-read, balance
├─ Executor ──────► reserve → build → commit → 3DS → verify
└─ SessionManager ► refresh loop, locks, health
```

Design invariants:

1. **One worker process per account**, not per user. Sessions are single-owner.
2. All session mutation goes through `SessionManager`. No ad-hoc HTTP anywhere else.
3. Every buy attempt writes a full request/response trace before and after.
4. A buy is owned by exactly one worker: `INSERT … ON CONFLICT DO NOTHING RETURNING` plus a Redis lock.

**Stack:** Python 3.11+, `curl_cffi` (async), `discord.py` 2.x, `asyncpg`, `redis`, `cryptography` (Fernet or AES-GCM), `pydantic`. Playwright for onboarding and 3DS only.

**Why `curl_cffi`:** plain `requests`/`aiohttp` receive an HTML 403 from Cloudflare/DataDome because the TLS ClientHello does not match a browser. `impersonate="chrome"` fixes the fingerprint layer. **[V]**

---

## 5. Endpoint reference

Base `core` = `https://www.{tld}/api/v2`. Base `edge` = `https://api.{tld}`. Store `tld` on the session row.

Calling a core path on the edge host (or vice versa) yields an **HTML 404**, not a JSON error. **[V]**

### 5.1 Auth
| C | Call |
|---|---|
| [V] | `POST /web/api/auth/refresh` — cookies only, no body → new pair in `Set-Cookie` |
| [I] | `POST /web/api/auth/oauth` — `{client_id:"web", scope:"user", grant_type:"password", username, password}` |
| [I] | same, `grant_type:"refresh_token"` |

### 5.2 Session / account
| [V] | `GET /users/current` |
| [V] | `GET /ledger/wallet/balance` |
| [V] | `GET /countries/{id}/cities?search_text` |
| [V] | `PUT /users/current` (address fields, `city_id`, `country_id`) |
| [V] | `GET /my_orders?type=purchased&status=all&page&per_page` |

### 5.3 Discovery
| [V] | `GET edge/svc-catalogue/items?search_text&page&per_page&order&price_from&price_to&currency&attribute_ids[catalog]&attribute_ids[status]&attribute_ids[brand]` |
| [V] | `GET edge/search-bar/v2/suggestions?search_text=` |
| [V] | `GET /items/{id}` (HTML; data in `self.__next_f` flight payload) |

`order`: `relevance`, `newest_first`, `price_low_to_high`, `price_high_to_low`.
Condition ids: `6` new with tags, `1` new without tags, `2` very good, `3` good, `4` satisfactory.

### 5.4 Pre-purchase
| [V] | `POST edge/messaging/main/inquiries {item_ids:["<id>"], receiver_id:"<seller_id>"}` → `{conversation_id, transaction_id}` — **both strings** |
| [V] | `PUT /transactions/{transaction_id}/reservation {reserved:true}` — 5-day hold |
| [V] | `DELETE /items/{id}/reservation` |
| [V] | `POST /offers/request_options {price:{amount,currency_code}, item_ids:[id], seller_id}` |
| [V] | `POST /transactions/{tid}/offer_requests {offer_request:{price:"35", currency:"EUR"}}` |

### 5.5 Checkout
| C | Call |
|---|---|
| [I] | `POST /purchases/checkout/build` → `purchase_id`, totals, shipping options, payment methods |
| [I] | `PUT /purchases/{purchase_id}/checkout` → commit |
| [V] | `GET /checkout?purchase_id=…&order_id=…&order_type=transaction` (browser only) |
| [?] | whether build accepts `item_ids` directly and creates the transaction itself |

### 5.6 Headers on every request

```
X-CSRF-Token: 75f6c9fa-dc8e-4e52-a000-e09dd4084b3e
X-Anon-Id:    <anid claim / anon_id cookie>
Locale:       it-IT
Accept:       application/json, text/plain, */*
Origin:       https://www.{tld}
Referer:      https://www.{tld}/
SIID:         <random uuid per tab, optional>
```

`X-CSRF-Token` is a constant embedded in the JS bundle. It changes when the bundle redeploys: scrape it from the newest `marketplace-web-assets` chunk at startup, cache, fall back to the literal. **[V]**

### 5.7 Error taxonomy

Core reports business errors as **HTTP 200 with a non-zero `code`**. Never branch on status alone.

| Signal | Meaning | Action |
|---|---|---|
| `{"code":99}` | validation error | log payload, no retry |
| `{"code":104}` | not found / gone | mark dead |
| `{"code":106}` | access denied | session or ownership problem |
| `{"code":"INVALID_INPUT"}` | malformed edge input | fix, no retry |
| `{"code":"FORBIDDEN"}` | edge auth / anti-bot | refresh once, then back off |
| `401` | access token dead | refresh once, retry once |
| `403` + HTML body | DataDome / Cloudflare | back off, escalate to cookie repair |
| `429` | rate limited | honour `Retry-After`, exponential |

---

## 6. Onboarding

Four modes. Ship **A** and **C**. Offer **B** to power users. Never rely on **D** alone.

### 6.1 Mode A — cookie import (primary)

Discord modal, ephemeral, two required fields (`access_token_web`, `refresh_token_web`) plus optional `anon_id`.

```
decode both JWTs without verification
reject unless purpose=="access" / "refresh" respectively
reject if refresh.exp < now + 60
GET /api/v2/users/current
  200 + {id}        → accept; assert id == sub; set anon_id = anid claim
  401               → refresh once, re-validate
  403 HTML          → reject: "cookies stale, re-export"
  200 + {code:106}  → reject
```

Never echo tokens back to Discord.

### 6.2 Mode B — password

```
POST https://www.{tld}/web/api/auth/oauth
Content-Type: application/json
{"client_id":"web","scope":"user","grant_type":"password","username":"…","password":"…"}
```

Success = `Set-Cookie` with both tokens. **[I]**

DataDome usually interposes a captcha. Detect HTML-instead-of-JSON and escalate to mode C. Password is used once, then discarded.

### 6.3 Mode C — headless browser (most robust)

Playwright, `headless=False`, persistent context. The user logs in normally. Handle captcha, 2FA, 3DS enrolment. On `access_token_web` appearing in the jar, harvest the full cookie set from §2.2, then **close the context**.

### 6.4 Mode D — refresh only

One refresh at onboarding to mint an access token. Fewer secrets, slower first buy.

### 6.5 Activation gate

Block activation until all pass:

1. `GET /users/current` returns matching `id`
2. `GET /ledger/wallet/balance` → record, warn if below the user's cap
3. default address present, `country_id` compatible with the target TLD
4. at least one payment method on file — only a live `checkout/build` proves this **[I]**
5. `GET /my_orders?type=purchased&status=all` returns 200
6. user confirms the browser tab is closed

Encrypt the blob with AES-GCM/Fernet, key from KMS, key id on the row.

---

## 7. Session manager

```python
class SessionDead(Exception): ...

class SessionManager:
    async def refresh(self, s: Session) -> None:
        async with s.lock:
            if s.gen != s.gen_seen:
                return                      # another coroutine already rotated
            if s.refresh_exp < now() + 120:
                s.state = DEAD; raise SessionDead()
            r = await s.http.post(f"{s.base}/web/api/auth/refresh", cookies=s.jar)
            new = parse_set_cookie(r)
            if not new.refresh:
                s.state = DEAD; raise SessionDead()
            await db.save_cookies_atomic(s.id, new)   # persist BEFORE releasing
            s.gen += 1; s.jar = new.jar; s.refreshed_at = now()

    async def call(self, s, method, url, **kw):
        for attempt in (0, 1):
            r = await s.http.request(method, url, cookies=s.jar,
                                     headers=s.headers(), **kw)
            if not needs_auth(r):
                return r
            if attempt == 0:
                await self.refresh(s)
            else:
                s.state = DEAD; raise SessionDead()
```

Invariants:

1. **One refresher per session, ever.** Lock plus generation counter.
2. **Persist the rotated token atomically, before returning.**
3. **`401` → refresh once, retry once, never loop.**
4. **Failed refresh is terminal.** Mark `DEAD`, DM the user, stop the watcher. Never replay a consumed token.
5. **Browser and bot must not share a live session.**

Proactive loop: refresh at `exp − 900 s` (minute 45 of 60). Each refresh rolls the 7-day window forward, so a healthy session is effectively immortal.

Health: `OK → DEGRADED (403s) → COOLDOWN → DEAD`. `DEGRADED` halves poll rate. `DEAD` requires re-onboarding.

---

## 8. Data model

```sql
CREATE TABLE users (
  id bigserial PRIMARY KEY, discord_id bigint UNIQUE NOT NULL,
  tz text NOT NULL, plan text NOT NULL, kill_switch bool DEFAULT false,
  created_at timestamptz DEFAULT now());

CREATE TABLE sessions (
  id bigserial PRIMARY KEY, user_id bigint REFERENCES users(id),
  tld text NOT NULL, account_id bigint NOT NULL,
  blob_enc bytea NOT NULL, key_id text NOT NULL,
  state text NOT NULL DEFAULT 'OK', gen bigint DEFAULT 0,
  access_exp timestamptz, refresh_exp timestamptz,
  refreshed_at timestamptz, last_ok_at timestamptz, dead_reason text);

CREATE TABLE rules (
  id bigserial PRIMARY KEY, user_id bigint REFERENCES users(id),
  name text, query text NOT NULL,
  catalog_ids bigint[], brand_ids bigint[], size_ids bigint[],
  condition_max smallint, price_cap numeric(10,2), currency char(3),
  ship_countries text[], seller_min_rating numeric(3,2),
  seller_blacklist bigint[], mode text CHECK (mode IN ('notify','autocop','autobuy')),
  active bool DEFAULT true);

CREATE TABLE seen_items (
  user_id bigint, item_id bigint, first_seen timestamptz DEFAULT now(),
  outcome text, PRIMARY KEY (user_id, item_id));

CREATE TABLE orders (
  id bigserial PRIMARY KEY, user_id bigint, item_id bigint,
  transaction_id text, purchase_id text, order_id bigint,
  price numeric(10,2), status text, trace_path text,
  created_at timestamptz DEFAULT now());
```

`seen_items` is both dedupe and audit. The unique key is the concurrency guard.

---

## 9. Watcher

Per active rule: `GET edge/svc-catalogue/items` with `order=newest_first`, `per_page=24`, interval 45–90 s jittered ±40%. Scale by sharding rules across workers, not by shortening intervals.

Reject before emitting:

- price > cap, or currency mismatch
- condition rank > `condition_max`
- item in `seen_items`
- seller blacklisted or `feedback_reputation` < threshold
- seller does not ship to the account country
- item reserved by someone else, closed, or sold
- seller is the user themself

Emit: `autobuy` → executor now. `autocop` → card with 90 s TTL and a `[Buy now]` button. `notify` → card only.

---

## 10. Preflight

```
GET /api/v2/items/{id}             → exists, price still ≤ cap, shippable, unreserved
GET /api/v2/ledger/wallet/balance  → ≥ price + protection + shipping (if paying by balance)
```

Abort with a reason code on any failure. The re-read is mandatory: listings get edited after indexing and price caps are meaningless without it.

---

## 11. Executor

```
1  INSERT INTO seen_items ... ON CONFLICT DO NOTHING RETURNING   → else return
2  redis SET buy:{account_id} NX EX 300                          → else return
3  POST edge/messaging/main/inquiries {item_ids:[id], receiver_id: seller}   [V]
     → transaction_id
4  PUT /transactions/{transaction_id}/reservation {reserved:true}            [V]
     4xx → log reserve_failed, continue
5  POST /purchases/checkout/build                                            [I]
     {"item_ids":["<id>"], "order_type":"transaction"}   (verify shape)
     → purchase_id, shipping options, payment methods, totals
6  abort if total > price_cap * 1.15
7  select address, cheapest permitted shipping option,
     payment method (balance if covered, else default card)
8  PUT /purchases/{purchase_id}/checkout                                     [I]
     {"payment_method_id":…, "shipping_option_id":…, "address_id":…, "parcel":…}
9  interpret (§12)
10 GET /my_orders?type=purchased&status=all  poll 3× at 2 s
     found → SUCCESS, DM receipt
     absent → UNKNOWN, DM checkout URL, do NOT re-PUT
```

Steps 5 and 8 are the only unverified links. Concurrency: per-account serial, per-user parallel, global cap ~20.

---

## 12. Failure taxonomy

| Failure | Detection | Response |
|---|---|---|
| sold during build | `code 104`, build 4xx | mark `lost`, no retry |
| price drift | total > cap × 1.15 | abort pre-commit, notify |
| reserve stolen | build 4xx on availability | one re-reserve, then abort |
| wallet short | balance preflight | abort, DM "top up" |
| no address / no payment method | build payload missing | fail onboarding |
| 3DS challenge | commit returns redirect URL | DM link, hold lock 5 min, poll order |
| double submit | lock + `seen_items` | idempotent |
| session dies mid-buy | `SessionDead` | abort, DM reconnect, keep reservation |
| DataDome 403 | HTML body | back off 30/90/300 s → DEGRADED |

**Double-buy guard:** never retry step 8 on timeout. A timed-out commit has usually succeeded. Resolve by polling `my_orders` for the `item_id`.

**3DS is the top production failure.** Require an auto-approving card, or budget for the human-in-the-loop path. Do not assume headless.

---

## 13. Discord surface

- `/link` → modal, ephemeral, tokens never echoed
- `/rules add` → modal: query, cap, brands, sizes, condition, mode
- `/autobuy on|off`, `/pause`, `/status`, `/killswitch`
- buy card: thumb, price, seller rating, member-since, `[Buy now] [Skip] [Blacklist seller]`
- DMs: session death, buy success with order id, 3DS link, cap abort
- rating bands: green ≥ 4.5 with 50+ reviews, amber, red

---

## 14. Anti-bot posture

- TLS impersonation `chrome124`+ — non-optional **[V]**
- residential IP, one per account; datacenter IPs 403 within hours
- jittered cadence, night pause 23:00–07:00 local unless sniping
- keep `datadome` and `cf_clearance` fresh; repair via browser on 403
- ceilings before risk climbs: ~20 actions/hour sustained, 50 reposts/day
- stable fingerprint per account; never rotate UA mid-session

DataDome tokens are IP-bound. A blob imported on residential and used from a VPS will 403. Test this first.

---

## 15. Security

- Tokens encrypted at rest, KMS-held keys, per-row key id
- no token or password in logs; redact `Set-Cookie` in traces
- least privilege: bot never needs the password after onboarding
- `/killswitch` stops all executors globally
- per-user buy rate limit to bound blast radius of a runaway rule
- audit table of every session state change

---

## 16. Observability

Metrics: session state per account, refresh success/failure, 403 rate, poll latency, build→commit latency, win/loss/abort counters by reason, 3DS rate.

Alert on: refresh failures, > 3 consecutive 403s, checkout success rate dropping below 70%, UNKNOWN outcomes.

Traces: full request/response per attempt, cookies redacted, retained 30 days.

---

## 17. Testing

1. **Replay harness.** Replay the HAR through `curl_cffi` until every call returns real data.
2. **Dry-run mode.** Run through step 7 and stop.
3. **Golden traces.** Snapshot pairs, assert no header drift in CI.
4. **Chaos.** Inject `401`, `403`, and commit timeout at every step. Every path must end in a defined state.
5. **Acceptance.** 20 consecutive wins on a test rule, zero double-buys, zero leaked refresh tokens.

---

## 18. Open items

Blocked on a single capture. DevTools → Network → **Fetch/XHR** filter → click Buy → complete payment → export HAR → redact cookies.

1. Exact path, method, body, and headers of the call that yields `purchase_id`. Is it `checkout/build`? Prefixed by an inquiry? Does it carry `order_type`?
2. Exact `PUT` body field names for payment method, address, shipping.
3. Whether build accepts `item_ids` directly, making step 3 optional.
4. Response shape on 3DS challenge.
5. Whether the CSRF token differs on writes.
6. Alternate `order_type` for accepted offers.

---

## 19. Build order

1. Session manager, cookie import, validation (§6.1, §7)
2. Watcher, dedupe, Discord notify (§9, §13) — useful with zero buy risk
3. Preflight and reserve (§10, §11.1–4)
4. Build and commit once the capture lands (§11.5–8)
5. 3DS path, chaos tests, canary accounts
6. `autocop` before `autobuy` for every new user for 72 h

Ship in this order and something always works. Skipping to step 4 is how you get a bot that buys the wrong thing at 4am.

---

## 20. Legal and operational notes

- Vinted's ToS does not bless third-party automation; enforcement is behavioural, not technical. Sanctions escalate: throttling → shadowban → 24–72 h suspension → ban.
- Highest-risk signals: fixed cadence, no night pause, sudden volume change, shared IP across accounts, identical message bodies.
- An extension or API client is indistinguishable from a human at the request layer. The pattern is what gets you caught.
- Multi-accounting on one IP is the most common ban cause.

---

## Appendix A — Header set

```
Host: www.vinted.it
X-CSRF-Token: 75f6c9fa-dc8e-4e52-a000-e09dd4084b3e
X-Anon-Id: feff9c30-f42c-4a74-83d2-151da631f8e3
Locale: it-IT
Accept: application/json, text/plain, */*
Origin: https://www.vinted.it
Referer: https://www.vinted.it/
Cookie: access_token_web=…; refresh_token_web=…; anon_id=…; datadome=…; cf_clearance=…; __cf_bm=…; _vinted_fr_session=…; v_…
```

## Appendix B — Sample tokens (expired)

```
access_token_web  header  {"alg":"PS256","kid":"E57YdruHplAju2cNo1DorH3j27Bu5-_s_OP5PwPihn5M"}
                  payload account_id 3135330164, sub 3130952332,
                          anid feff9c30-f42c-4a74-83d2-151da631f8e3, purpose access,
                          sid 5f92bc0d-1796432819, iat 1796433271, exp 1796436871
refresh_token_web same claims, purpose refresh, exp 1797038071
```

Both were minted 2026-12-05T01:14:31Z. The access token expired at 02:14:31Z, so the first call on any import of that exact pair must be a refresh, not an API call.

## Appendix C — Glossary

| Term | Meaning |
|---|---|
| `sid` | server-side session id; the unit of revocation |
| `anid` | anon/device id; must be echoed in `X-Anon-Id` |
| core / edge | two API hosts with disjoint route sets |
| `purchase_id` | checkout state handle, pre-payment |
| `transaction_id` | per-buyer/seller thread; required for reservation |
| `order_id` | created order, post-payment |
| autocop | notify + one-tap confirm |
| autobuy | execute without confirmation |
| DataDome | anti-bot vendor; IP-bound clearance cookie |

## Appendix D — Sources

- Supplied HAR `tot-har-payment-vinted-req.txt` and cookie export `two.vinted.it_cookies.txt`
- Reverse-engineered endpoint map: `github.com/lucasboucher/vinted-mcp`, `docs/ENDPOINTS.md`, captured 2026-10-28 from `vinted.es`
- `github.com/Samxel/vinted-mcp` — cookieless client
- `scraping.club/p/how-to-scrape-vinted` — cookie-factory approach, app endpoints not DataDome-protected
- `pro-docs.svc.vinted.com` — partner API (business only, not used here)