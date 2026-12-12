# سوق (Souq) - hyperlocal marketplace

A Django + DRF backend for the marketplace you described: buyers order from up
to 3 local stores in one cart, one delivery rider fulfils the order, and the
money is split between store, rider and the platform. It ships with one Flutter
app in `app/` that runs all three sides: buyer, seller and rider.

Login is a phone number and a one-time code. There is no password anywhere.

It runs on SQLite, it has no real payment gateway and it sends no real SMS yet.
Everything else in the spec - the models, the order states, the pricing, the
ledger, and now the auth layer - is implemented and tested.

---

## What runs right now

```
manage.py / config/        settings (SQLite, Africa/Cairo, EGP rules, JWT, OTP)
market/models.py           25 models: User, City, Store, Product, Address, Order,
                           SubOrder, OrderItem, Delivery, Payment, Wallet,
                           Transaction, Settlement, Rating, Subscription, PhoneOTP,
                           DriverProfile, VerificationCheck, VerificationDocument,
                           ProhibitedCategory, ProhibitedKeyword, Report, Policy,
                           PolicyAcceptance
market/services.py         pricing, order state machine, refunds, ledger
market/otp.py              issuing and checking login codes, rate limits
market/sms.py              pluggable SMS backends (console in development)
market/permissions.py      who may do what, and the querysets each role can see
market/auth_views.py       request-otp, verify-otp, me
market/views.py            the rest of the API
market/admin.py            every model registered in /admin/
market/prohibited.py       the prohibited list matcher (Arabic normalisation)
market/documents.py        private storage for verification documents
market/content.py          seed_content: upserts the lists and the policies
market/seed_data.py        the 16 prohibited categories and the 5 policy pages
market/tests/              275 tests
market/management/commands/ seed_demo, expire_suborders, purge_otps, dispatch_riders
market/tasks.py             the Celery jobs; config/celery.py wires the app

app/                       Flutter app: buyer, seller, rider (see below)
```

### Roles

One `User` table, one `role` field: `buyer`, `seller`, `driver`, `admin`.
The identity is the phone number (`USERNAME_FIELD = "phone"`), stored in
international format, e.g. `+201001234567`.

### Who may trade: verification

A store and a rider both start **pending**. Nothing a seller or a rider can do
turns that into a yes: the platform team reviews and decides.

| State | What it means |
|---|---|
| `pending` | under review; a store cannot publish products or take orders, a rider cannot be assigned or pick up |
| `verified` | trading |
| `rejected` | refused, with a reason the seller or rider sees in the app |

Before an account can be verified it needs two things on record:

1. **The terms accepted.** `terms-sellers` or `terms-riders`; acceptance stores
   who accepted, when, and which version.
2. **The checks the platform actually made.** A store needs a commercial
   register and a shop visit. A rider needs a police clearance (فيش وتشغيل).
   Each check records the kind, the reference number the admin wrote down, the
   date it was checked and when it expires.

A store also needs its contracting details on file before it can be verified,
because the buyer has to see who they are buying from: shop phone, email,
address, commercial register number and tax card number. They are on the public
store page (`GET /api/stores/<id>/`), and verification is refused naming any
that are missing.

A check that has expired blocks verification and is shown to the owner. One
inside 30 days of expiry is flagged in the app with the days left.

Nothing else gets in: the write paths refuse, and an unverified store is not
even listed publicly.

### Who is bringing the order

Once a rider is assigned, the buyer and the seller both see a rider card on that
order: photo, name, vehicle and plate, and a number to call. It comes from
`GET /api/orders/<id>/rider/` (or the `rider` field on `GET /api/orders/<id>/`),
and only for the people on that order.

**The phone number is shared only while the order is running.** It is returned
for `new` to `with_driver`; once the order is delivered, closed or cancelled the
card keeps the name, vehicle and plate and drops the number. It is never in a
list endpoint: `GET /api/orders/` returns `rider: null`, and the app fetches the
card for the one order it is showing.

The photo is stored in `RIDER_PHOTOS_ROOT` (`private_rider_photos/`,
git-ignored), which is private like the documents directory: no public URL, and
only the rider, the platform, or somebody on an order that rider is delivering
can fetch it. A stranger and another rider get a 404.

A rider fills their own profile (name, vehicle, plate, photo) at
`PATCH /api/rider/profile/`, and an incomplete profile **blocks verification**
with the missing fields named.

### The one document, and when it is deleted

A seller or a rider can upload **one** document (PDF, JPG, PNG or WEBP, up to
5 MB) with a declared type: police clearance, commercial register, or other. A
new upload replaces the old one and the old bytes are deleted at that moment.

Where it lives:

- `VERIFICATION_DOCS_ROOT` (`private_verification_docs/` next to the project,
  git-ignored), **outside the web root and outside `MEDIA_ROOT`**.
- The storage refuses to build a URL (`PrivateDocumentStorage.url()` raises), so
  there is no public link anywhere and the API never returns one.
- The only read path is `GET /api/admin/documents/<id>/file/`, which requires a
  staff user, streams the bytes through Django and sets `Cache-Control:
  no-store`.

Seven days after the account was verified, the file is deleted:

```bash
python manage.py purge_verification_documents          # delete
python manage.py purge_verification_documents --dry-run # say what would go
```

The row stays and keeps the metadata: what was checked, the reference, the
checked date, the expiry, who reviewed it and when. The command is idempotent,
so running it twice a day is fine.

**Nothing runs this command automatically.** There is no Celery beat in this
project and no cron entry ships with it. Until it is scheduled, documents stay
on disk past the seven days:

```
15 3 * * *  cd /srv/souq && .venv/bin/python manage.py purge_verification_documents
```

**What this design does NOT protect against:**

- **Backups.** A database dump does not carry the files, but a filesystem or
  volume backup taken before the purge does. Those copies keep the document
  until they expire, and nothing here deletes them.
- **A copy the admin downloads.** The staff download endpoint hands the file to
  whoever is staff. Once it is on their machine, the deletion is out of reach.
- **The storage provider.** Whatever retention, replication or versioning the
  host or the disk does is outside this code.
- **The user's own copy.** They uploaded it; they still have it.
- **Logs and browser caches** on the reviewer's side.
- **Not legal advice.** The policy text is a short draft written for this
  project. It has not been reviewed by a lawyer, and the data-retention rule
  above is an engineering decision, not a compliance position.


### Order states

Per sub-order, in this order:

```
new -> paid -> accepted -> ready -> with_driver -> delivered -> closed_after_rating
```

- `accepted`, `ready` are the store's steps, and only that store can take them.
- `with_driver` when the rider confirms pickup at the store. Each store's
  slice moves on its own pickup, so a two-store order sits at `with_driver`
  only once both shops have handed their slice over. The platform assigns the
  rider first (see "How a rider gets the order").
- `delivered` when the rider confirms drop-off. Store money and rider money are
  released at this point.
- `closed_after_rating` once the order has been rated.

Two states sit outside the flow, for a store that says no or times out:
`rejected`, then `refunded`. A rejected slice is refunded on its own and the
rest of the order keeps going.

The order itself shows the least advanced live slice, or `closed_after_rating`
when every slice is closed, or `cancelled` when every slice was refunded.

### How a rider gets the order

A ready order is offered to riders, best first, and a rider has to take it
before anything moves.

**Who is asked.** Only a rider who is all of: a driver, active, verified,
available, and in the order's city (`User.city`). `DriverProfile.is_available`
is the rider's own switch; turning it off stops new offers and does not touch a
trip already on their bike.

**The ranking.** Rating first (highest wins), then the fewest live trips
(`assigned` or `picked_up`), then the most completed trips, then the user id so
the order is stable between calls. A rider with no ratings yet counts as
`DEFAULT_RIDER_RATING` (4.00), so a new rider is neither first by accident nor
last forever. `GET /api/orders/<id>/riders/` shows the list with each rider's
rating, photo, vehicle and live trip count.

**One offer at a time.** `POST /api/orders/<id>/dispatch/` opens the trip and
offers it to the top rider. The rider sees it at `GET /api/rider/offers/` with
the fee, the stores and the seconds left, and answers at
`POST /api/rider/offers/<id>/accept/` or `/decline/`.

- Accept: the trip is theirs, `assigned`, and any other open offer dies.
- Decline: the trip goes straight to the next rider in the ranking.
- No answer within `RIDER_OFFER_TIMEOUT_SECONDS` (120): the offer expires and
the trip goes to the next rider. `python manage.py dispatch_riders` does this;
run it from cron every minute or so.
- Everyone said no: the trip is **not dropped**. It is flagged
  `needs_attention`, waits out `RIDER_OFFER_RETRY_SECONDS` (300), then the same
  riders are asked again in a new round, starting from the best one. If nobody
  is eligible at all (no verified available rider in the city), the order stays
  `ready`, the flag stays on, and `GET /api/admin/deliveries/` shows the trip
  with the reason and how many riders were eligible.

The same command also starts the first offer for any order that reached `ready`
with nobody on it, so a missed dispatch call heals itself on the next tick.

**Handing a trip over.** `POST /api/deliveries/<id>/reassign/`
(`{"driver": <id>, "reason": "..."}`) moves a live trip to another rider,
before or after pickup. The goods stay `with_driver` if they were already
collected, the old rider's accepted offer is marked `reassigned`, and a
`DeliveryHandover` row records who moved it, who moved it and why. The 30 EGP
fee is only posted when the trip is delivered, so it follows whoever finishes
it: the old rider's wallet never moved and the new rider is paid exactly once.

### Pricing

- goods total = sum of the items
- platform fee = **5 EGP per order** (not per store)
- delivery = **30 EGP per order** (one rider, up to 3 stores)
- max **3 stores** per cart

Numbers live in `config/settings.py` (`PLATFORM_FEE_EGP`, `DELIVERY_FEE_EGP`,
`MAX_STORES_PER_ORDER`, `STORE_ACCEPT_TIMEOUT_MINUTES`) and are read by
`market/services.py`, not hard-coded in the views.

### Where the money goes

Everything the buyer pays lands in the platform account first (a real `User`
with role `admin`, phone from `PLATFORM_PHONE`). The split is an internal
ledger: one `Wallet` per store owner, per rider, and one for the platform.
Every movement is a `Transaction` row with a `balance_after`.

For a 235 EGP order (200 goods + 5 + 30):

| Step | Platform | Store A | Store B | Rider |
|---|---|---|---|---|
| buyer pays | +235 | 0 | 0 | 0 |
| order delivered | -200 -30 | +80 | +120 | +30 |
| **ends at** | **5** | **80** | **120** | **30** |

Ledger rows carry a `reference` like `suborder:12:store_earning`, so a repeated
call can never pay a store or a rider twice. `Settlement` is the payout record;
`services.settle_wallet(user)` clears a wallet into a paid settlement.

### The money is locked, not just checked

Two requests arriving together used to be able to pay twice or lose a ledger
row. The money paths are now serialised and guarded:

- `mark_order_paid` opens a transaction, re-reads the order with
  `select_for_update()`, and checks the state again inside the lock, so two
  simultaneous "pay" calls cannot both pass the `new` check.
- `Wallet._post` locks the wallet row and moves the balance with
  `F("balance") + amount`, so two credits never overwrite each other, and a
  debit that would take the wallet below zero is refused with a `ValidationError`.
- `Transaction.reference` is unique in the database. The `_already_posted` check
  is only a fast path; the constraint is what actually stops a double post, even
  if the check races.

`market/tests/test_money_safety.py` covers all of it, including a stale order
object and a stale wallet instance. Both of those tests fail on the code as it
was before this pass.

### Paying: card by default, cash only if you switch it on

`DEFAULT_PAYMENT_METHOD` is `"card"`, and `ALLOW_CASH_ON_DELIVERY` is `False`.
`GET /api/payment-methods/` is the public list the checkout screen reads, and
`POST /api/orders/<id>/pay/` accepts `{"method": ...}` but refuses anything that
is not in that list. Turning `ALLOW_CASH_ON_DELIVERY` on adds `cash` to both.

---

## Login: phone + one-time code

### The flow

```
POST /api/auth/request-otp/   {"phone": "+201001234567"}
      -> 200 {"detail": "Code sent.", "phone": ..., "expires_in": 300, "resend_after": 60}

POST /api/auth/verify-otp/    {"phone": "+201001234567", "code": "123456"}
      -> 200 {"access": "...", "refresh": "...", "created": false, "user": {...}}

GET  /api/auth/me/            Authorization: Bearer <access>
      -> 200 {"id": 3, "phone": ..., "role": "seller", ...}

POST /api/auth/refresh/       {"refresh": "..."}
      -> 200 {"access": "..."}
```

The response to `request-otp` never contains the code, not even in development.

The first successful login creates the account with the `buyer` role
(`OTP_AUTO_CREATE_USERS`, on by default). A seller or driver account is created
by the platform, then logs in the same way and keeps its role.

### The code itself

| Rule | Value | Setting |
|---|---|---|
| Length | 6 digits | `OTP_CODE_LENGTH` |
| Lifetime | 5 minutes | `OTP_TTL_SECONDS` |
| Wrong guesses allowed | 5, then the code is dead | `OTP_MAX_ATTEMPTS` |
| Resend cooldown | one code per 60 seconds per phone | `OTP_RESEND_COOLDOWN_SECONDS` |
| Hourly cap | 5 codes per phone per hour | `OTP_MAX_PER_WINDOW`, `OTP_WINDOW_MINUTES` |

- The code is stored **hashed** (Django's PBKDF2 hasher), never in the clear.
- A code is single use: the row is marked consumed and a replay is refused.
- Every request inside the cooldown returns **429** with a `Retry-After` header.
- Attempts are counted with a plain `UPDATE`, outside the failing transaction,
  so a wrong guess always increments the counter.
- `manage.py purge_otps --days 1` clears old rows; point cron at it.

### Why JWT (SimpleJWT) and not DRF's TokenAuthentication

The client is the Flutter app from your architecture, on mobile networks:

- **Short access token (60 min) + long refresh token (30 days).** A stolen access
  token expires on its own; a DRF `Token` never does and cannot be rotated.
- **No database hit per request.** DRF tokens are a row lookup on every call;
  a JWT is checked by signature. With riders polling deliveries this matters.
- **Refresh rotation is available** later (`ROTATE_REFRESH_TOKENS` plus
  `token_blacklist`) without changing the client contract.

DRF `TokenAuthentication` would have been less code, but it has no expiry and no
refresh, which is the wrong shape for a phone app that stays logged in for
months. The trade-off is honest: JWTs cannot be revoked before they expire until
the blacklist app is switched on, so `logout` is currently "drop the token on
the device" (see the list at the end).

`SessionAuthentication` stays enabled too, so the browsable API and `/admin/`
work in a browser.

### Sending the code: pluggable SMS, no gateway yet

`SMS_BACKEND` picks the backend (`market/sms.py`):

- `ConsoleSMSBackend` - the default. Prints the message to the runserver console
  and the log. **No SMS leaves the machine.**
- `LocmemSMSBackend` - keeps messages in memory; used by the tests.
- `UnconfiguredGatewaySMSBackend` - placeholder that raises, so a production
  deploy fails loudly instead of silently dropping codes.

To go live: write a backend class in `market/sms.py` that calls the provider
(Vodafone Egypt SMS API, Twilio, Vonage, Msegat, ...), keep the key in an
environment variable, and set `SMS_BACKEND` to it. There is a TODO at the top of
that file. No provider account was created.

### Permissions

Closed by default: `DEFAULT_PERMISSION_CLASSES` is `IsAuthenticated`, and only
the catalogue reads and the two OTP endpoints opt out.

| What | Buyer | Seller | Driver | Admin |
|---|---|---|---|---|
| Browse cities, stores, products | yes | yes (own catalogue) | yes | yes |
| Create a store / a product | no | own store only | no | any |
| Place an order | own orders | no | no | on behalf |
| Read an order | own | orders with their slice | orders assigned to them | all |
| Pay | own order | no | no | yes |
| Accept / reject a sub-order | no | own slice only | no | yes |
| Move a slice past `ready` | no | no | no | yes |
| Assign a driver | no | no | no | yes |
| Confirm delivery | no | no | own delivery only | yes |
| See the split | own order | their order | their order | all |

Rows a caller may not see come back as **404**, not 403, so the API never
confirms that an order or a store exists.

---

## Payments: fake now, Paymob when the keys arrive

The gateway sits behind `market/payments/` and one setting, `PAYMENT_PROVIDER`:

| Value | What it is | Used for |
|---|---|---|
| `fake` | signs its own callbacks, no account, no network | development and every test |
| `manual` | an admin marks the order paid; no callbacks | testing and a pilot |
| `paymob` | the real gateway, written against their documented flow | production |

The flow is the same for all three:

1. `POST /api/orders/<id>/pay/intent/` opens an attempt and returns a reference
   and, when the gateway has one, a `checkout_url`. The order is not touched.
   The app opens that URL in the browser, then polls the order every two seconds
   until it is paid; with the fake provider it asks you to simulate a success or
   a failure instead of opening anything, so the whole path is testable offline.
   An unpaid attempt keeps the cart, so the buyer can try again.
2. The gateway calls back on `POST /api/payments/webhook/<provider>/`. The
   provider verifies the signature (HMAC-SHA256 for the fake one, Paymob's own
   HMAC-SHA512 field concatenation for theirs) before anything else. An
   unsigned or wrongly signed body is a `400` and never reaches the ledger.
3. Every callback is stored in `PaymentWebhookEvent`, unique per
   `(provider, event_id)`. A repeat is answered `{"status": "duplicate"}` and
   pays nothing; a fresh event for an order that is already paid is answered
   `{"status": "already_paid"}`. A success goes through `mark_order_paid`, the
   one locked path, so there is no second way to pay an order.
4. `POST /api/orders/<id>/refund/` (admin) asks the gateway first, then reverses
   the split in the ledger: the stores and the rider give their share back to
   the platform, the platform returns the whole total, and every reversal has
   its own unique reference so a refund cannot be given twice.

With `PAYMENT_PROVIDER` set to anything other than `fake` or `manual`, the old
`POST /api/orders/<id>/pay/` refuses a buyer, so a real deployment cannot be
paid around the gateway.

### Switching from fake to Paymob

When the commercial register and the tax card are in and Paymob gives you keys:

1. Put the four values in the environment (or in `config/settings.py` for a
   local run): `PAYMOB_API_KEY`, `PAYMOB_INTEGRATION_ID`, `PAYMOB_IFRAME_ID`,
   `PAYMOB_HMAC_SECRET`.
2. Set `PAYMENT_PROVIDER = "paymob"` and `PAYMENT_WEBHOOK_BASE_URL` to the
   public address of the API, e.g. `https://api.souq.example`.
3. In the Paymob dashboard, set the transaction **callback URL** to:

   ```
   https://api.souq.example/api/payments/webhook/paymob/
   ```

   (that is `PAYMENT_WEBHOOK_BASE_URL` + `/api/payments/webhook/paymob/`), and
   make sure the integration's HMAC secret in the dashboard is the same value as
   `PAYMOB_HMAC_SECRET`.
4. Restart the app. `GET /api/payment-methods/` and the app's checkout keep
   working unchanged; the checkout now receives a `checkout_url` instead of
   paying directly.
5. Try one real payment for 5 EGP in production with your own card, then check
   `/admin/` -> Payment webhook events for the `paid` row.

Until those keys exist the Paymob provider **refuses to work**: every call
raises `ProviderNotConfigured` naming the settings that are missing, and no
request is made to Paymob. The tests never touch the network: they assert that
refusal.

## Prohibited goods and reports

`ProhibitedCategory` (16 kinds) and `ProhibitedKeyword` (126 terms) are seeded
by migration `0005` from `market/seed_data.py`. A product is checked on create
and on edit, and in the Django admin, against its name, its category and its
description:

- the Arabic is normalised first (hamza forms, taa marbuta, diacritics, tatweel,
  case), so «اسلحه» and «أسلحة» are the same word;
- Arabic terms match as substrings, Latin ones on word boundaries, so «رصاص حي»
  is caught and «قلم رصاص» is not;
- a match is a `400` with `{"prohibited": ["لا يمكن نشر هذا المنتج: ..."]}`.

The list: weapons, ammunition, drugs, medicines, tobacco and vapes, alcohol,
explosives, live animals, counterfeit goods, currency and gold trading, adult
content, stolen goods, hazardous chemicals, human organs, SIM cards and personal
documents, prescription medical devices.

To change the list, edit `market/seed_data.py` and run
`python manage.py seed_content` - it upserts, so it also removes keywords you
dropped.

Anyone logged in can report a store or one product (`Report`: reason, note,
reporter, target, state). The admin queue is `/api/reports/?state=open` or the
Reports page in `/admin/`. Actioning a report unpublishes the product or
suspends the store, and keeps who decided, when and why.

## Policies

`Policy` holds five Arabic pages, seeded by migration `0005` (and refreshed by
`0008`) from `market/seed_data.py`: buyer terms, seller terms, rider terms, the
prohibited-items policy and a privacy note. They are served from the API so the
app can show them, and sellers and riders accept their own terms before the
platform can verify them.

What the pages say, so you can check them against the law rather than read them:

| Page | Covers |
|---|---|
| Buyer terms | who the seller is (name, address, phone, email, commercial register and tax card, shown in the app before contracting); the order and its written confirmation on the order screen; the right to correct or amend an order within **7 working days**; withdrawal within **14 days** of delivery with the refund in **7 days** by the same payment method; defective goods within **30 days** |
| Seller terms | the same seller details, the review, the 15-minute accept window, the buyer's return and defect rights, the 5 EGP fee |
| Rider terms | the police clearance, the 30 EGP fee, what gets an account stopped |
| Prohibited items | all 16 categories by name, and what happens to a store that breaks them: the product is removed, a written warning, suspension and removal for a repeat, a permanent stop plus a report to the authorities for weapons, drugs or organs, and full refunds for the cancelled orders |
| Privacy note | what is collected, why, how long (orders 5 years, login codes until used, verification papers deleted a week after verification), who sees it (the store the order, the rider the address and phone, the payment provider the payment data), how to delete your data, and how to complain |

**Every page is marked a draft.** `Policy.is_draft` is `true` for all five, the
API returns it, and the app shows a banner on the list and on every page. The
text is short and plain on purpose: it is a starting draft written for this
project, **not legal advice, not reviewed by a lawyer**, and it has to be
checked against Egyptian consumer-protection, e-commerce and data-protection
rules before this goes live. Turn `is_draft` off per page once a lawyer signs
that page off.

Two things the pages promise that the API does not do yet: a return or
withdrawal request flow (the right is written down; nothing in the app files
one), and an emailed or texted order confirmation (the confirmation is the
order screen). Both are listed under "Deliberately left out".

## Run it

Python 3.10+ (tested on 3.10 with Django 5.2, DRF 3.18, SimpleJWT 5.5).

### Windows (PowerShell)

```powershell
# from the root of this repository
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

If PowerShell refuses to run the activate script:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### Linux / macOS

```bash
# from the root of this repository
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Then open http://127.0.0.1:8000/api/ for the API index and
http://127.0.0.1:8000/admin/ for the back office.

The admin needs a staff user, and a phone number is the login:

```bash
python manage.py createsuperuser    # asks for a phone number, not a username
```

### Logging in locally, step by step

`seed_demo` creates these accounts (no passwords; they log in by code):

| Role | Phone |
|---|---|
| Buyer | +201000000100 |
| Driver | +201000000001 |
| Sellers | +201000000002, +201000000003 |

1. Start the server and watch its console.
2. Ask for a code:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/auth/request-otp/ \
     -H "Content-Type: application/json" \
     -d '{"phone": "+201000000002"}'
   ```

3. The console prints it:

   ```
   [DEV SMS] to +201000000002: Souq: your login code is 481920. It expires in 5 minutes. Do not share it.
   ```

4. Swap it for tokens:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/auth/verify-otp/ \
     -H "Content-Type: application/json" \
     -d '{"phone": "+201000000002", "code": "481920"}'
   ```

5. Use the `access` value:

   ```bash
   curl http://127.0.0.1:8000/api/auth/me/ -H "Authorization: Bearer <access>"
   ```

In a browser, the browsable API also accepts a session login at
`/api-auth/login/`, which needs a staff user.

### Tests

```bash
python manage.py test
```

275 tests: the cart total and the 3-store limit, the full state machine, the
split into each wallet, partial refunds, store timeouts, the rider dispatch
(ranking, one offer at a time, decline, timeout, the new round when everyone
says no, per-store pickup, handover and the ledger around it), the API
endpoints, and the auth layer (happy path, wrong code, expired code, attempt
limit, resend cooldown, hourly cap, replay, hashing, token refresh, and every
role boundary), and the background jobs (every scheduled job is a registered
task, the dispatch and expiry ticks, the OTP purge, and the payout list that
prepares settlements without moving money).

The app has its own suite:

```bash
cd app && flutter test
```

### Background jobs (Celery + Redis)

The jobs that keep the marketplace moving run on Celery, and Celery beat decides
when. Redis is the broker and the result store; nothing else is needed.

```bash
# one worker (run as many as you like)
celery -A config worker -l info

# and the scheduler, in its own process, next to it
celery -A config beat -l info
```

`CELERY_BROKER_URL` defaults to `redis://127.0.0.1:6379/0` and is read from the
environment, so a real Redis is one variable away. The schedule itself lives in
`config/settings.py` (`CELERY_BEAT_SCHEDULE`), next to the business rules:

| Job | When | What it does |
|---|---|---|
| `market.dispatch_riders` | every minute | moves a timed-out offer to the next rider, starts the first offer for an order that reached `ready` with nobody on it, and wakes a trip that ran through every rider |
| `market.expire_sub_orders` | every minute | refunds the slices a store never accepted |
| `market.purge_otps` | 03:15 daily | deletes login codes older than a day |
| `market.purge_verification_documents` | 03:30 daily | deletes the papers a week after the account was verified |
| `market.prepare_settlements` | Friday 02:00 | opens the weekly payout list |

Each task is a thin wrapper over `market/services.py`, so the rule is in one
place and a task can never drift away from what the API does. The old
management commands still exist for a one-off run (`python manage.py
dispatch_riders`, `expire_suborders`, `purge_otps --days 7`,
`purge_verification_documents`), and they call the same services.

**Payouts are prepared, not paid.** `prepare_settlements` opens a `pending`
settlement for every wallet holding at least `SETTLEMENT_MINIMUM_EGP` (50 EGP),
once per payee, and moves no money. `settle_wallet` is what marks one paid, and
that is the call which debits the wallet; it stays a human step because there is
no bank integration yet, and marking a settlement paid without a transfer would
put a lie in the ledger.

Tests never touch Redis: they call the task bodies directly and check that every
job in the schedule is a task the worker can actually find. `CELERY_TASK_ALWAYS_EAGER=1`
runs jobs in-process for a manual end-to-end run.

---

## API

`Authorization: Bearer <access>` on everything except the public reads.
Money is returned as a string (`"235.00"`), never as a float.

| Method | Path | Who | What it does |
|---|---|---|---|
| GET | `/api/` | public | endpoint index |
| POST | `/api/auth/request-otp/` | public | send a login code to a phone |
| POST | `/api/auth/verify-otp/` | public | swap the code for access + refresh |
| POST | `/api/auth/refresh/` | public | new access token from a refresh token |
| GET | `/api/auth/me/` | any logged-in user | own profile with role |
| GET | `/api/cities/` | public | active cities |
| GET | `/api/stores/?city=<id or slug>` | public | active stores in a city |
| POST | `/api/stores/` | seller | create a store (owner is the caller) |
| GET | `/api/stores/<id>/` | logged in | one store |
| PATCH | `/api/stores/<id>/` | its owner | edit name, address, open/closed |
| GET | `/api/products/?city=&store=&q=` | public | products sold in a city |
| POST | `/api/products/new/` | seller | add a product to their store |
| GET | `/api/products/<id>/` | seller | one product |
| PATCH | `/api/products/<id>/` | seller | change price or availability |
| POST | `/api/orders/` | buyer | create an order from a cart |
| GET | `/api/orders/?status=` | logged in | the orders you are allowed to see |
| GET | `/api/orders/<id>/` | participant | one order with sub-orders, items, split |
| POST | `/api/orders/<id>/pay/` | buyer | mark paid, money lands in the platform account |
| GET | `/api/orders/<id>/split/` | participant | who gets what |
| POST | `/api/orders/<id>/assign-driver/` | admin | give the order to a rider directly, past the offers |
| GET | `/api/orders/<id>/riders/` | admin | the ranked rider list with rating, photo, vehicle and live trips |
| POST | `/api/orders/<id>/dispatch/` | admin | open the trip and offer it to the best rider |
| POST | `/api/orders/<id>/rate/` | participant | rate, then close the order |
| GET | `/api/sub-orders/?store=&status=` | participant | the slices you may see |
| GET | `/api/sub-orders/<id>/` | participant | one store's slice |
| POST | `/api/sub-orders/<id>/advance/` | store owner | `{"status": "accepted"}` then `ready` |
| POST | `/api/sub-orders/<id>/reject/` | store owner | reject; that slice is refunded |
| POST | `/api/deliveries/<id>/deliver/` | assigned rider | drop off; store and rider get paid |
| GET | `/api/deliveries/<id>/` | assigned rider | one delivery: both addresses, item count, fee |
| POST | `/api/deliveries/<id>/pickup/` | assigned rider | `{"sub_order": <id>}` collects that one store's slice; no body collects everything ready |
| POST | `/api/deliveries/<id>/reassign/` | admin | hand a live trip to another rider, before or after pickup |
| GET | `/api/payment-methods/` | public | the methods this server accepts right now |
| GET | `/api/rider/dashboard/` | rider | wallet, today's deliveries and earnings, live trips, short history |
| GET | `/api/rider/offers/` | rider | the offers open right now, with the fee, the stores and the seconds left |
| POST | `/api/rider/offers/<id>/accept/` | offered rider | take the trip |
| POST | `/api/rider/offers/<id>/decline/` | offered rider | pass it on; the answer says who was asked next |
| POST | `/api/rider/availability/` | rider | `{"is_available": true\|false}`, the switch on new offers |
| GET | `/api/admin/deliveries/` | admin | trips with no rider yet, the stuck ones first |
| GET | `/api/verification/` | seller, rider | my review state, the reason, the checks with their expiry, what is missing, my document |
| GET | `/api/verification/document/` | seller, rider | metadata of my one document (never a link) |
| POST | `/api/verification/document/` | seller, rider | upload or replace it (multipart: `kind`, `file`) |
| GET | `/api/policies/` | public | the policy pages, without their text |
| GET | `/api/policies/<slug>/` | public | one page with its Arabic text |
| GET | `/api/policies/mine/` | logged in | every page, with what I have accepted |
| POST | `/api/policies/<slug>/accept/` | logged in | accept, recording who and when |
| POST | `/api/reports/` | logged in | report a store or one product |
| GET | `/api/reports/?state=` | logged in | my reports; an admin gets the queue |
| POST | `/api/admin/stores/<id>/verification/` | admin | `{"status": "verified"\|"rejected"\|"pending", "reason": ...}` |
| GET | `/api/admin/drivers/?status=` | admin | the rider review queue |
| POST | `/api/admin/drivers/<user id>/verification/` | admin | verify or reject a rider |
| GET/POST | `/api/admin/checks/` | admin | record a check: kind, reference, checked date, expiry |
| GET | `/api/admin/documents/?review=` | admin | the document queue, metadata only |
| GET | `/api/admin/documents/<id>/file/` | admin (staff) | the only way to read a document |
| POST | `/api/admin/reports/<id>/action/` | admin | `unpublish_product`, `suspend_store` or `dismiss` |
| GET/PATCH | `/api/rider/profile/` | rider | own name, vehicle, plate, photo; `missing` says what is left |
| GET | `/api/riders/<user id>/photo/` | rider, admin, or someone on their order | the photo, streamed; never a public file |
| GET | `/api/orders/<id>/rider/` | the order's participants | the rider card for this order; the number only while it is live |
| GET | `/api/seller/dashboard/` | seller | their store, today's orders, revenue, wallet |

### A full walk through, with curl

```bash
API=http://127.0.0.1:8000/api

# 1. log in as the seller (the code is in the runserver console)
curl -X POST $API/auth/request-otp/ -H "Content-Type: application/json" \
  -d '{"phone": "+201000000002"}'
TOKEN=$(curl -s -X POST $API/auth/verify-otp/ -H "Content-Type: application/json" \
  -d '{"phone": "+201000000002", "code": "481920"}' | python3 -c "import sys,json;print(json.load(sys.stdin)['access'])")

# 2. create a store
curl -X POST $API/stores/ -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"city": 1, "name": "خضار الأمانة"}'

# 3. add a product to it
curl -X POST $API/products/new/ -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"store": 1, "name": "طماطم", "price": "25.00", "unit": "kilo"}'

# 4. log in as the buyer and put a cart together
BUYER=$(curl -s -X POST $API/auth/verify-otp/ -H "Content-Type: application/json" \
  -d '{"phone": "+201000000100", "code": "<buyer code>"}' | python3 -c "import sys,json;print(json.load(sys.stdin)['access'])")
curl -X POST $API/orders/ -H "Authorization: Bearer $BUYER" \
  -H "Content-Type: application/json" \
  -d '{"city": 1, "items": [{"product": 1, "quantity": 2}, {"product": 4, "quantity": 4}]}'

# 5. the buyer pays, the store accepts and marks ready, the platform assigns a rider
curl -X POST $API/orders/1/pay/ -H "Authorization: Bearer $BUYER" \
  -H "Content-Type: application/json" -d '{"method": "card"}'
curl -X POST $API/sub-orders/1/advance/ -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"status": "accepted"}'
curl -X POST $API/sub-orders/1/advance/ -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{}'

# 6. see the split
curl $API/orders/1/split/ -H "Authorization: Bearer $BUYER"
```

On Windows PowerShell, `curl` is an alias for `Invoke-WebRequest`. Use
`curl.exe`, or:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/auth/request-otp/ `
  -ContentType "application/json" -Body '{"phone": "+201000000100"}'
```

---

## The app (Flutter)

`app/` is the mobile app, one app for all three roles: phone login, then the
side that matches your role.

The app is role-aware. After login it asks `/auth/me/` and opens the right side:

```
seller  ->  store dashboard  ->  orders (accept / reject, countdown)
                             ->  products (price, availability, add)

buyer   ->  city picker  ->  store list  ->  store shelf  ->  cart
        ->  checkout  ->  order screen (refreshes every 5 s)

driver  ->  rider home  ->  delivery screen (pickup, then drop-off)
                        ->  history with what you earned
```

The buyer flow:

```
login (request code -> verify)  ->  city picker  ->  store list  ->  store shelf
   ->  cart (grouped by store, goods + 5 + 30)  ->  checkout  ->  order screen
```

The seller flow:

- **Store dashboard**: the store's name, city and an open/closed switch that
  writes back to the API, the wallet balance, and today's numbers (orders, live,
  waiting for your answer, delivered, earned today, still pending).
- **Orders**: the store's own slices with the state, the items, the buyer's name
  and note, and accept / reject. A slice waiting for an answer shows a live
  countdown to its accept deadline, because the server refunds it after 15
  minutes whether or not the store looked.
- **Products**: list, add, edit the price, switch availability on and off.

The buyer's order screen and the seller's orders screen both show the rider
card once a rider is assigned: photo, name, vehicle and plate, and a call
button while the trip is live.

The seller and rider side also carry their own review state: the status, the
reason if it was refused, the checks still missing, the clearance about to
expire, and the one document they have on file with a button to upload or
replace it. A buyer can flag a store from its shelf and a product from its row,
with a reason and a note; both go to the platform's queue.

The rider flow:

- **Rider home**: the wallet balance, today's deliveries and what they earned
  today, the live trips (accepted, ready, on the way) and a short history.
  Offers are on the API (`/api/rider/offers/`) but not on this screen yet.
- **Delivery screen**: the stores to collect from with their addresses and
  phones, the buyer's address, the item count, the note, and the 30 EGP fee.
  "استلمت من المحل" marks the pickup and moves the slices to `with_driver`;
  "اتسلّم للعميل" confirms the drop-off, releases the store's and the rider's
  money, and closes the trip on the screen.
- A rider only ever sees their own deliveries: another rider's trip comes back
  404, not 403.

The order screen shows each store's slice with its state and refreshes every five
seconds, so the buyer watches a store accept and the rider pick up without
touching anything.

### Install Flutter

Flutter 3.50 or newer (this was built and analysed with 3.50.3 / Dart 3.14.3).

- **Windows:** download the SDK zip from
  https://docs.flutter.dev/get-started/install/windows, unzip it somewhere you
  own (not `C:\Program Files`, which needs admin rights), and add `flutter\bin`
  to your PATH. Android Studio is the easy way to get the Android SDK and an
  emulator.
- **Linux:**

  ```bash
  git clone https://github.com/flutter/flutter.git -b stable ~/flutter
  export PATH="$HOME/flutter/bin:$PATH"
  flutter --version
  ```

  plus the Android SDK and JDK 17 for Android builds.

Then run `flutter doctor` and fix whatever it flags; `flutter doctor
--android-licenses` once for the Android SDK licences.

### Point the app at your API

The base URL is one constant, `lib/src/api/api_config.dart`, overridable at run
time without editing code:

```bash
# Android emulator: 10.0.2.2 is the emulator's route to your machine's localhost
flutter run

# a real phone on the same Wi-Fi as your computer
flutter run --dart-define=SOUQ_API_BASE_URL=http://192.168.1.20:8000/api
```

For a phone, start Django so it listens on the network too:

```bash
python manage.py runserver 0.0.0.0:8000
```

Get the computer's LAN IP with `ipconfig` (Windows) or `ip addr` (Linux), and
keep the phone on the same network. `ALLOWED_HOSTS` already accepts any host in
development.

### Run it on an Android phone

1. On the phone: Settings -> About phone -> tap "Build number" seven times, then
   Developer options -> USB debugging on.
2. Plug it in, accept the RSA prompt, confirm `flutter devices` sees it.
3. `flutter run --dart-define=SOUQ_API_BASE_URL=http://<your-ip>:8000/api`.
4. For a build you can keep: `flutter build apk --release
   --dart-define=SOUQ_API_BASE_URL=...` then `flutter install`, or copy
   `build/app/outputs/flutter-apk/app-release.apk` to the phone.

Log in with a seeded number, e.g. `+201000000100` (buyer), and read the code in
the Django console.

### What was verified, and what was not

Verified in the sandbox with Flutter 3.50.3 and Dart 3.14.3:

- `flutter analyze` -> **No issues found!**
- `flutter test` -> **35 tests, all passed**: cart maths, the 3-store limit,
  phone normalisation, role routing (seller -> dashboard, buyer -> cities,
  driver -> rider home), accept and reject through the real endpoints, the rider
  delivery screen (fee, store, buyer, note; pickup; drop-off), the verification
  card (pending, rejected, an expiring clearance, the upload), the policy list
  and accepting terms, reporting a product and a store, the rider card on a live
  order and after delivery, the checkout following a gateway redirect and a
  failed payment, and the two earlier widget tests (no token -> login screen; stored token -> `/me` then the city
  list).
- `flutter build bundle` -> built, `build/flutter_assets` produced.

Not verified: the Android APK, and the app on a real device or emulator. I
installed JDK 17 and Android SDK 36 and ran `flutter build apk --debug`; Gradle
was killed twice with "Gradle build daemon disappeared unexpectedly" because
this sandbox has 1.9 GB of RAM, below what an Android build needs. So the code
compiles and analyses clean, but the first `flutter run` will be yours.

## Moving to PostGIS later

Location is plain `latitude` / `longitude` decimals plus a `City` foreign key on
`Store`, `Address` and `City`. Nothing depends on a GIS backend:

1. Install Postgres with PostGIS and `psycopg[binary]`.
2. Point `DATABASES` at it and add `"django.contrib.gis"` to `INSTALLED_APPS`.
3. Add `location = models.PointField(...)` to `Store` and `Address`, fill it from
   the existing lat/long in a data migration, then query with `distance` lookups.

Additive migrations only, no model rewrite.

---

## Deliberately left out

- **A real SMS gateway.** The console backend is the only sender. No provider
  account was created (see the TODO in `market/sms.py`).
- **Token revocation.** `logout` is client-side: drop the token. Turning on
  `token_blacklist` plus `ROTATE_REFRESH_TOKENS` gives server-side logout, and it
  needs one more app and one migration.
- **A real payment gateway, switched on.** The provider layer, the signed
  webhook, the idempotency and the refunds are all built and tested against the
  fake provider. Paymob is written but unexercised: no keys exist, so no real
  payment has ever run through it.
- **A web view for the gateway page.** The app opens `checkout_url` in the
  external browser and polls the order; with the fake provider it asks you to
  simulate success or failure instead, so the whole flow runs locally.
- **Automated payouts.** The weekly job prepares the payout list and stops
  there; paying it out is a human step until a bank integration exists.
- **Push notifications.** Nothing is pushed to a phone: the app polls (the rider
  home every 20 seconds while it is open, the order screen every 5). FCM needs a
  Firebase project and a service account, so it is not half-built here; the
  place it would go is a task next to `market/tasks.py` that calls FCM after an
  offer, a state change or a delivery.
- **Distance and routing.** Riders are picked by city, rating and current load,
  not by how far they are from the store: there is no GPS, no distance matrix,
  no ETA and no multi-stop routing.
- **An offers screen in the app.** The rider API for offers, accept, decline and
  the availability switch is built and tested, but the Flutter rider side still
  shows live trips only: there is no "new trip" card yet, and no push
  notification when an offer lands, so a rider has to open the app to see one.
- **Search, categories, product images, stock counts, opening hours, promos.**
- **Ratings affecting anything but the rider ranking.** A rider's average score
  now decides who gets asked first. Store ratings are still only stored: nobody
  is suspended and no product is hidden because of a score.
- **Subscription billing.** The model exists with plans and dates; nothing
  charges or expires it.
- **A running scheduler in this repo.** The beat schedule is defined and
  tested, but nothing starts it for you: run `celery -A config beat` (and a
  worker) or the jobs never fire.
- **A rider photo purge.** The verification documents are deleted a week after
  verification; the rider's profile photo is kept while the account exists, so a
  buyer can recognise who is at the door. Deleting the account deletes it.
- **A returns and withdrawal flow.** The buyer terms state the 14-day right and
  the 30-day defect window, but there is no endpoint or screen to file a return,
  and no refund-after-delivery path beyond the store rejecting a slice.
- **An emailed or texted order confirmation.** The confirmation is the order
  screen; no mail or SMS is sent (no gateway, see above).
- **Document scanning or OCR.** Nothing reads the uploaded paper; a human does.
- **Store setup from the app.** A seller gets a store from the admin or the API;
  the app can edit it but not create it.
- **Deployment.** No Docker, no gunicorn config, no settings split, `DEBUG=True`,
  a throwaway `SECRET_KEY`, `ALLOWED_HOSTS = ["*"]`. All of that must change
  before this is exposed to the internet. `HTTPS` and `SECURE_*` settings are
  not configured yet either.

## Where to look first

- `market/services.py` - the business rules: `create_order`, `mark_order_paid`,
  `set_sub_order_status`, `reject_sub_order`, `order_split`, `release_*`.
- `market/otp.py` - the login rules and every limit.
- `market/permissions.py` - the scoping that keeps roles apart.
- `market/tests/test_ledger.py` - the money, worked out step by step.
- `market/tests/test_money_safety.py` - the double-pay and lost-update cases.
- `market/prohibited.py` - the normalisation and the matching.
- `market/documents.py` - the private storage and the deletion.
- `market/tests/test_documents.py` - the file is gone, the metadata stays.
- `market/tests/test_auth.py` - every way a login should be refused.
