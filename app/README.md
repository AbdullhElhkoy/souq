# سوق - the app (Flutter)

The mobile app for the سوق marketplace. Log in with a phone number; the app asks
the API who you are and opens the right side:

- **seller**: store dashboard (open/closed, today's orders and money), the
  store's orders with accept / reject and an accept-deadline countdown, and
  products with price and availability.
- **buyer**: city, stores, products, cart (3 stores max, goods + 5 + 30), checkout,
  and an order screen that updates itself.
- **driver**: rider home (wallet, today's deliveries and earnings, live trips,
  history) and a delivery screen with both addresses, the item count, the 30 EGP
  fee, "استلمت من المحل" then "اتسلّم للعميل". A rider only sees their own trips.

The Django API in the parent folder does the real work: prices, the 3-store
limit, the 5 + 30 EGP fees and the money split all come from the server. The app
only shows them.

## Run it

```bash
cd app
flutter pub get
flutter run --dart-define=SOUQ_API_BASE_URL=http://192.168.1.20:8000/api
```

`SOUQ_API_BASE_URL` is the address of your Django server. Leave it out and the
app uses `http://10.0.2.2:8000/api`, which is the Android emulator's route to
the host machine. On a real phone, pass your computer's LAN IP as above, and
start Django with `python manage.py runserver 0.0.0.0:8000`.

Both sides also show their verification state and let them upload the one
document the platform asks for (a PDF or an image). The app never receives a
link to that file: it is private on the server and only the platform team can
open it.

The login code is printed by the Django console (no SMS is sent in
development):

```
[DEV SMS] to +201000000100: Souq: your login code is 481920. ...
```

## What is in it

```
lib/main.dart                 app shell, providers, splash -> login or cities
lib/src/api/api_config.dart   base URL + the fee constants shown in the cart
lib/src/api/api_client.dart   HTTP client, bearer token, one silent refresh on 401
lib/src/state/session.dart    tokens in SharedPreferences, /me on start
lib/src/state/cart.dart       cart rules: 3 stores max, goods + 5 + 30
lib/src/screens/              login, cities, stores, store, cart, checkout, order,
                              seller_home, seller_orders, seller_products,
                              rider_home, rider_delivery, rider_profile, policies
lib/src/widgets/              status chip, error retry, verification card,
                              report dialog, rider card
lib/src/widgets/countdown.dart  the accept-deadline countdown
test/                         35 tests: cart, phone, role routing, accept/reject,
                              rider routing, rider pickup and drop-off, the
                              verification card, policies, reports, the rider
                              card on an order, checkout via the gateway
```

## What is not in it yet

- A rider's trip list is short: live trips plus the last few done ones, no paging.
- Creating a store from the app: a seller's store comes from the admin or the API.
- Address picking at checkout: the order is created without an address.
- Real payment: the checkout opens the gateway's page and waits for its
  callback. With the fake provider it simulates the callback instead, so nothing
  is charged; Paymob needs keys nobody has yet.
- Reading the uploaded document: that is the platform's job, in the back office,
  not in this app.
- Rating screen, order history, notifications.
