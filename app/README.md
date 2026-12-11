# سوق - buyer app (Flutter)

The mobile app for the سوق marketplace. This first pass is the buyer flow only:
log in with a phone number, pick a city, browse stores, fill a cart, check out,
and watch the order move.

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
lib/src/screens/              login, cities, stores, store, cart, checkout, order
lib/src/widgets/              status chip, error retry
test/                         cart, phone normalisation, two widget tests
```

## What is not in it yet

- Seller and rider screens (the API supports both; this app is the buyer side).
- Address picking at checkout: the order is created without an address.
- Real payment: "card" is a label; the API records the payment, nothing charges.
- Rating screen, order history, notifications.
