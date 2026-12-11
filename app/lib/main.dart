import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'src/api/api_client.dart';
import 'src/api/api_config.dart';
import 'src/screens/city_screen.dart';
import 'src/screens/driver_home_screen.dart';
import 'src/screens/login_screen.dart';
import 'src/screens/seller_home_screen.dart';
import 'src/state/cart.dart';
import 'src/state/session.dart';

void main() {
  runApp(SouqApp(api: ApiClient(baseUrl: ApiConfig.baseUrl)));
}

class SouqApp extends StatefulWidget {
  const SouqApp({super.key, required this.api});

  final ApiClient api;

  @override
  State<SouqApp> createState() => _SouqAppState();
}

class _SouqAppState extends State<SouqApp> {
  late final Session _session = Session(api: widget.api);
  late final Cart _cart = Cart();

  @override
  void initState() {
    super.initState();
    _session.restore();
  }

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        Provider<ApiClient>.value(value: widget.api),
        ChangeNotifierProvider<Session>.value(value: _session),
        ChangeNotifierProvider<Cart>.value(value: _cart),
      ],
      child: MaterialApp(
        title: 'سوق',
        debugShowCheckedModeBanner: false,
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        theme: ThemeData(
          useMaterial3: true,
          colorSchemeSeed: const Color(0xFF1B7F4C),
        ),
        home: const _Root(),
      ),
    );
  }
}

/// Splash while the stored token is checked, then the screen for the role the
/// API reports: a seller gets the store dashboard, a rider the placeholder, a
/// buyer the shopping flow.
class _Root extends StatelessWidget {
  const _Root();

  @override
  Widget build(BuildContext context) {
    final session = context.watch<Session>();
    if (session.restoring) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    final user = session.user;
    if (user == null) return const LoginScreen();

    switch (user.role) {
      case 'seller':
        return const SellerHomeScreen();
      case 'driver':
        return const DriverHomeScreen();
      default:
        return const CityScreen();
    }
  }
}
