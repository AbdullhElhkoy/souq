/// Where the app finds the Django API, plus the pricing it shows before an
/// order exists.
///
/// The base URL is a build-time constant, so pointing the app at your machine
/// needs no code edit:
///
///   flutter run --dart-define=SOUQ_API_BASE_URL=http://192.168.1.20:8000/api
///
/// The default, 10.0.2.2, is how the Android emulator reaches the host
/// machine's localhost. A real phone on the same Wi-Fi needs your machine's
/// LAN IP instead.
class ApiConfig {
  const ApiConfig._();

  static const String baseUrl = String.fromEnvironment(
    'SOUQ_API_BASE_URL',
    defaultValue: 'http://10.0.2.2:8000/api',
  );

  // Mirrors config/settings.py on the server. Shown in the cart so the buyer
  // sees the price before ordering; the server recalculates and its numbers win.
  static const double platformFee = 5;
  static const double deliveryFee = 30;
  static const int maxStoresPerCart = 3;
}
