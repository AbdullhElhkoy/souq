# سوق (Souq) - hyperlocal marketplace scaffold

A Django + DRF first pass at the marketplace you described: buyers order from
up to 3 local stores in one cart, one delivery rider fulfils the order, and the
money is split between store, rider and the platform.

This is a working scaffold, not a finished app. It runs on SQLite, it has no
login yet, and it has no payment gateway. Everything else in the spec - the
models, the order states, the pricing, the ledger - is implemented and tested.

---

## What runs right now

```
manage.py / config/        project settings (SQLite, Africa/Cairo, EGP rules)
market/models.py           15 models: User, City, Store, Product, Address, Order,
                           SubOrder, OrderItem, Delivery, Payment, Wallet,
                           Transaction, Settlement, Rating, Subscription
market/services.py         pricing, order state machine, refunds, ledger
market/serializers.py      DRF serializers
market/views.py            the API
market/admin.py            every model registered in /admin/
market/tests/              34 tests
market/management/commands/seed_demo.py, expire_suborders.py
```

### Roles

One `User` table, one `role` field: `buyer`, `seller`, `driver`, `admin`.
Login is by phone number (`USERNAME_FIELD = "phone"`).

### Order states

Per sub-order, in this order:

```
new -> paid -> accepted -> ready -> with_driver -> delivered -> closed_after_rating
```

- `accepted`, `ready` are the store's steps.
- `with_driver` happens when the platform assigns a rider.
- `delivered` when the rider confirms drop-off. Store money and rider money are
  released at this point.
- `closed_after_rating` once the buyer rates.

Two states sit outside the flow, for a store that says no or times out:
`rejected`, then `refunded`. A rejected slice is refunded on its own and the
rest of the order keeps going.

The order itself shows the least advanced live slice (`new`, `paid`, ...), or
`closed_after_rating` when every slice is closed, or `cancelled` when every
slice was refunded.

### Pricing

- goods total = sum of the items
- platform fee = **5 EGP per order** (not per store)
- delivery = **30 EGP per order** (one rider, up to 3 stores)
- max **3 stores** per cart

Change the numbers in `config/settings.py` (`PLATFORM_FEE_EGP`,
`DELIVERY_FEE_EGP`, `MAX_STORES_PER_ORDER`, `STORE_ACCEPT_TIMEOUT_MINUTES`).
They are read by `market/services.py`, not hard-coded in the views.

### Where the money goes

Everything the buyer pays lands in the platform account first (a real `User`
with role `admin`, phone from `PLATFORM_PHONE`). The split is an internal
ledger: one `Wallet` per store owner, per rider, and one for the platform.
Every movement is a `Transaction` row with a balance after it.

For a 235 EGP order (200 goods + 5 + 30):

| Step | Platform wallet | Store A | Store B | Rider |
|---|---|---|---|---|
| buyer pays | +235 | 0 | 0 | 0 |
| order delivered | -200 -30 | +80 | +120 | +30 |
| **ends at** | **5** | **80** | **120** | **30** |

Ledger rows carry a `reference` like `suborder:12:store_earning`, so a repeated
call can never pay a store or a rider twice.

`Settlement` is the payout record. `services.settle_wallet(user)` clears a
wallet into a paid settlement; a cron job can call it for every store and rider
each week. That scheduling is not built.

---

## Run it

Python 3.10+ is fine (tested on 3.10 and Django 5.2 / DRF 3.18).

### Windows (PowerShell)

```powershell
cd souq_marketplace
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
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
cd souq_marketplace
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_demo
python manage.py runserver
```

Then open:

- API root: http://127.0.0.1:8000/api/
- Admin: http://127.0.0.1:8000/admin/ (the superuser you just created)

`createsuperuser` asks for a phone number instead of a username.

### Tests

```bash
python manage.py test
```

34 tests, all passing, covering the cart total, the 3-store limit, the full
state machine, the split into each wallet, partial refunds, timeouts, and the
API endpoints.

### Expire stores that never answered

```bash
python manage.py expire_suborders
```

Rejects and refunds any sub-order past its accept deadline
(`STORE_ACCEPT_TIMEOUT_MINUTES`, default 15). Point cron or Task Scheduler at it.

---

## API

All endpoints are open in this pass (no auth yet). JSON in, JSON out. The
browsable API works in a browser too.

| Method | Path | What it does |
|---|---|---|
| GET | `/api/` | endpoint index |
| GET | `/api/cities/` | active cities |
| GET | `/api/stores/?city=<id or slug>` | stores in a city |
| POST | `/api/stores/` | create a store (owner must have role `seller`) |
| GET | `/api/stores/<id>/` | one store |
| GET | `/api/products/?city=<id or slug>` | products sold in a city, optional `&store=<id>&q=<text>` |
| POST | `/api/products/new/` | create a product |
| POST | `/api/orders/` | create an order from a cart |
| GET | `/api/orders/?buyer=<id>&status=<state>` | list orders |
| GET | `/api/orders/<id>/` | one order, with sub-orders, items, payments, split |
| POST | `/api/orders/<id>/pay/` | mark paid, money lands in the platform account |
| GET | `/api/orders/<id>/split/` | who gets what |
| POST | `/api/orders/<id>/assign-driver/` | give the order to a rider |
| POST | `/api/orders/<id>/rate/` | rate, then close the order |
| GET | `/api/sub-orders/<id>/` | one store's slice |
| POST | `/api/sub-orders/<id>/advance/` | move one step forward (`{"status": "accepted"}` optional) |
| POST | `/api/sub-orders/<id>/reject/` | store rejects, that slice is refunded |
| POST | `/api/deliveries/<id>/deliver/` | rider drops off, store and rider get paid |

### A full walk through, with curl

```bash
# 1. create a store (owner id 3 is a seller from seed_demo)
curl -X POST http://127.0.0.1:8000/api/stores/ \
  -H "Content-Type: application/json" \
  -d '{"owner": 3, "city": 1, "name": "خضار الأمانة"}'

# 2. browse the city's market
curl "http://127.0.0.1:8000/api/products/?city=shebin-el-kom"

# 3. put a cart together (2 tomatoes + 4 rice, two stores)
curl -X POST http://127.0.0.1:8000/api/orders/ \
  -H "Content-Type: application/json" \
  -d '{"buyer": 1, "city": 1,
       "items": [{"product": 1, "quantity": 2}, {"product": 4, "quantity": 4}]}'
# -> total = goods + 5 + 30, one sub_order per store

# 4. pay
curl -X POST http://127.0.0.1:8000/api/orders/1/pay/ \
  -H "Content-Type: application/json" -d '{"method": "card"}'

# 5. each store accepts, then marks ready
curl -X POST http://127.0.0.1:8000/api/sub-orders/1/advance/ \
  -H "Content-Type: application/json" -d '{"status": "accepted"}'
curl -X POST http://127.0.0.1:8000/api/sub-orders/1/advance/ \
  -H "Content-Type: application/json" -d '{}'

# 6. assign the rider, then the rider drops off
curl -X POST http://127.0.0.1:8000/api/orders/1/assign-driver/ \
  -H "Content-Type: application/json" -d '{"driver": 2}'
curl -X POST http://127.0.0.1:8000/api/deliveries/1/deliver/ \
  -H "Content-Type: application/json" -d '{}'

# 7. see the split
curl http://127.0.0.1:8000/api/orders/1/split/
```

On Windows PowerShell, `curl` is an alias for `Invoke-WebRequest`. Either call
`curl.exe` explicitly or use:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/orders/ `
  -ContentType "application/json" `
  -Body '{"buyer": 1, "city": 1, "items": [{"product": 1, "quantity": 2}]}'
```

---

## Moving to PostGIS later

Location is stored as plain `latitude` / `longitude` decimals plus a `City`
foreign key on `Store`, `Address` and `City` itself. Nothing depends on a GIS
backend, so the switch is contained:

1. `pip install "django.contrib.gis"` deps - i.e. install Postgres with PostGIS
   and `psycopg[binary]`.
2. Point `DATABASES` at Postgres, add `"django.contrib.gis"` to `INSTALLED_APPS`.
3. Add a `location = models.PointField(...)` to `Store` and `Address`, fill it
   from the existing lat/long in a data migration, then start querying with
   `distance` lookups. The old decimal columns can stay for display.

No model rewrite needed, only additive migrations.

---

## Deliberately left out of this pass

- **Auth.** No OTP login, no tokens, no permissions. Every endpoint is open so
  you can click through it. `User` is already phone-based, so phone OTP plus
  `rest_framework_simplejwt` is the next piece.
- **Real payments.** `mark_order_paid` just records a `Payment` row. No gateway,
  no webhook, no card handling.
- **Money movement.** The ledger is correct, but payouts are not automated:
  `settle_wallet` exists, nothing calls it on a schedule.
- **Push notifications / SMS** to store, rider or buyer. The state changes are
  there; nobody is told about them.
- **The rider app side.** Assignment is manual (`assign-driver`). No "nearby
  riders" search, no distance or ETA, no rider accepting an offer, no route with
  multiple pickups.
- **Search, categories, product images, stock counts, opening hours, promos.**
- **Ratings affecting anything.** `Rating` is stored; no average is computed, no
  store is suspended for a low score.
- **Subscription billing.** `Subscription` exists with plans and dates; nothing
  charges or expires it.
- **Arabic UI.** The models use Arabic names in the demo data, but there is no
  front end at all yet. This is API + admin only.
- **Deployment.** No Docker, no gunicorn config, no settings split, `DEBUG=True`,
  a throwaway `SECRET_KEY`, and `ALLOWED_HOSTS = ["*"]`. All of that has to
  change before this is exposed to the internet.

## Where to look first

- `market/services.py` - the rules. `create_order`, `mark_order_paid`,
  `set_sub_order_status`, `reject_sub_order`, `order_split`, `release_*`.
- `market/tests/test_ledger.py` - the money, worked out step by step.
