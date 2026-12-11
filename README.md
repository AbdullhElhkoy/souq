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
market/models.py           16 models: User, City, Store, Product, Address, Order,
                           SubOrder, OrderItem, Delivery, Payment, Wallet,
                           Transaction, Settlement, Rating, Subscription, PhoneOTP
market/services.py         pricing, order state machine, refunds, ledger
market/otp.py              issuing and checking login codes, rate limits
market/sms.py              pluggable SMS backends (console in development)
market/permissions.py      who may do what, and the querysets each role can see
market/auth_views.py       request-otp, verify-otp, me
market/views.py            the rest of the API
market/admin.py            every model registered in /admin/
market/tests/              111 tests
market/management/commands/ seed_demo, expire_suborders, purge_otps

app/                       Flutter app: buyer, seller, rider (see below)
```

### Roles

One `User` table, one `role` field: `buyer`, `seller`, `driver`, `admin`.
The identity is the phone number (`USERNAME_FIELD = "phone"`), stored in
international format, e.g. `+201001234567`.

### Order states

Per sub-order, in this order:

```
new -> paid -> accepted -> ready -> with_driver -> delivered -> closed_after_rating
```

- `accepted`, `ready` are the store's steps, and only that store can take them.
- `with_driver` when the rider confirms pickup at the store (the platform
  assigns the rider first).
- `delivered` when the rider confirms drop-off. Store money and rider money are
  released at this point.
- `closed_after_rating` once the order has been rated.

Two states sit outside the flow, for a store that says no or times out:
`rejected`, then `refunded`. A rejected slice is refunded on its own and the
rest of the order keeps going.

The order itself shows the least advanced live slice, or `closed_after_rating`
when every slice is closed, or `cancelled` when every slice was refunded.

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

71 tests: the cart total and the 3-store limit, the full state machine, the
split into each wallet, partial refunds, store timeouts, the API endpoints, and
the auth layer (happy path, wrong code, expired code, attempt limit, resend
cooldown, hourly cap, replay, hashing, token refresh, and every role boundary).

The app has its own suite:

```bash
cd app && flutter test
```

### Housekeeping commands

```bash
python manage.py expire_suborders    # refund slices whose store never answered
python manage.py purge_otps --days 1 # delete old login codes
```

Point cron or Task Scheduler at both.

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
| POST | `/api/orders/<id>/assign-driver/` | admin | give the order to a rider |
| POST | `/api/orders/<id>/rate/` | participant | rate, then close the order |
| GET | `/api/sub-orders/?store=&status=` | participant | the slices you may see |
| GET | `/api/sub-orders/<id>/` | participant | one store's slice |
| POST | `/api/sub-orders/<id>/advance/` | store owner | `{"status": "accepted"}` then `ready` |
| POST | `/api/sub-orders/<id>/reject/` | store owner | reject; that slice is refunded |
| POST | `/api/deliveries/<id>/deliver/` | assigned rider | drop off; store and rider get paid |
| GET | `/api/deliveries/<id>/` | assigned rider | one delivery: both addresses, item count, fee |
| POST | `/api/deliveries/<id>/pickup/` | assigned rider | picked the order up; slices go `with_driver` |
| GET | `/api/payment-methods/` | public | the methods this server accepts right now |
| GET | `/api/rider/dashboard/` | rider | wallet, today's deliveries and earnings, live trips, short history |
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

The rider flow:

- **Rider home**: the wallet balance, today's deliveries and what they earned
  today, the live trips (accepted, ready, on the way) and a short history.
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
- `flutter test` -> **22 tests, all passed**: cart maths, the 3-store limit,
  phone normalisation, role routing (seller -> dashboard, buyer -> cities,
  driver -> rider home), accept and reject through the real endpoints, the rider
  delivery screen (fee, store, buyer, note; pickup; drop-off), and the two
  earlier widget tests (no token -> login screen; stored token -> `/me` then the
  city list).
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
- **A real payment gateway.** `mark_order_paid` records a `Payment` row. No
  card handling, no webhook, no Paymob integration yet.
- **Automated payouts.** The ledger is correct; `settle_wallet` exists but
  nothing calls it on a schedule.
- **SMS / push notifications** to store, rider or buyer when an order moves.
- **Rider assignment.** It is manual, from the admin or the API: no
  nearby-rider search, no ETA, no multi-pickup routing.
- **Search, categories, product images, stock counts, opening hours, promos.**
- **Ratings affecting anything.** Stored, never averaged, nobody suspended.
- **Subscription billing.** The model exists with plans and dates; nothing
  charges or expires it.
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
- `market/tests/test_auth.py` - every way a login should be refused.
