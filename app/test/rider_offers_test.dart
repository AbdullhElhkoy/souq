import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:souq_app/src/api/api_client.dart';
import 'package:souq_app/src/screens/rider_home_screen.dart';
import 'package:souq_app/src/state/session.dart';

Map<String, dynamic> dashboardJson() => {
      'wallet_balance': '60.00',
      'today': {'deliveries': 2, 'earnings': '60.00', 'live': 0},
      'live': [],
      'history': [],
    };

Map<String, dynamic> offerJson({int secondsLeft = 90, String status = 'offered'}) => {
      'id': 5,
      'delivery_id': 7,
      'order_id': 9,
      'status': status,
      'expires_at': DateTime.now()
          .toUtc()
          .add(Duration(seconds: secondsLeft))
          .toIso8601String(),
      'seconds_left': secondsLeft,
      'fee': '30.00',
      'items_count': 3,
      'buyer_address': '١٢ شارع الجمهورية',
      'notes': '',
      'stores': [
        {
          'sub_order_id': 11,
          'name': 'خضار الأمانة',
          'address': 'شارع الجيش',
          'phone': '',
          'status': 'ready',
          'picked_up': false,
        },
      ],
    };

Map<String, dynamic> tripJson() => {
      'id': 7,
      'order_id': 9,
      'status': 'assigned',
      'fee': '30.00',
      'items_count': 3,
      'buyer_address': '١٢ شارع الجمهورية',
      'notes': '',
      'stores': [
        {
          'sub_order_id': 11,
          'name': 'خضار الأمانة',
          'address': 'شارع الجيش',
          'phone': '',
          'status': 'ready',
          'picked_up': false,
        },
      ],
      'picked_up_at': null,
      'delivered_at': null,
    };

Future<void> pumpUntil(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 40; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    if (finder.evaluate().isNotEmpty) return;
  }
  throw TestFailure('never found $finder');
}

/// Let the screen go, so no periodic timer outlives the test.
Future<void> tearDownScreen(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump();
}

void main() {
  late bool available;
  late List<Map<String, dynamic>> offers;
  late List<String> calls;
  late List<Map<String, dynamic>> bodies;

  ApiClient fakeApi() => ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((request) async {
          final path = request.url.path;
          calls.add('${request.method} $path');
          if (request.body.isNotEmpty) {
            bodies.add(jsonDecode(request.body) as Map<String, dynamic>);
          }
          if (path.endsWith('/rider/dashboard/')) {
            return http.Response(jsonEncode(dashboardJson()), 200,
                headers: {'content-type': 'application/json'});
          }
          if (request.method == 'GET' && path.endsWith('/rider/offers/')) {
            return http.Response(
                jsonEncode({
                  'is_available': available,
                  'offers': offers,
                  'answered': [],
                }),
                200,
                headers: {'content-type': 'application/json'});
          }
          if (path.endsWith('/accept/')) {
            offers = [];
            return http.Response(
                jsonEncode({'accepted': true, 'delivery': tripJson(), 'order': {}}),
                200,
                headers: {'content-type': 'application/json'});
          }
          if (path.endsWith('/decline/')) {
            offers = [];
            return http.Response(
                jsonEncode({
                  'declined': true,
                  'next_offer_sent': true,
                  'next_driver': 4,
                }),
                200,
                headers: {'content-type': 'application/json'});
          }
          if (path.endsWith('/rider/availability/')) {
            available = (jsonDecode(request.body)
                as Map<String, dynamic>)['is_available'] as bool;
            if (!available) offers = [];
            return http.Response(
                jsonEncode({
                  'id': 1,
                  'full_name': 'Demo Rider',
                  'phone': '+201000000001',
                  'city': 'Shebin El Kom',
                  'vehicle': 'موتوسيكل',
                  'vehicle_plate': 'س ص ع 1234',
                  'photo_url': null,
                  'is_available': available,
                  'verification_status': 'verified',
                  'verification_reason': '',
                  'verified_at': null,
                  'missing': [],
                }),
                200,
                headers: {'content-type': 'application/json'});
          }
          if (path.endsWith('/deliveries/7/')) {
            return http.Response(jsonEncode(tripJson()), 200,
                headers: {'content-type': 'application/json'});
          }
          return http.Response('{}', 200,
              headers: {'content-type': 'application/json'});
        }),
      );

  Widget wrap(ApiClient api) {
    final session = Session(api: api);
    return MultiProvider(
      providers: [
        Provider<ApiClient>.value(value: api),
        ChangeNotifierProvider<Session>.value(value: session),
      ],
      child: MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: const RiderHomeScreen(),
      ),
    );
  }

  setUp(() {
    available = true;
    offers = [offerJson()];
    calls = [];
    bodies = [];
  });

  testWidgets('an offer shows the store, the items, the fee and the clock',
      (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('اقبل الرحلة'));

    expect(find.text('عروض مستنية ردك'), findsOneWidget);
    expect(find.text('خضار الأمانة'), findsOneWidget);
    expect(find.text('شارع الجيش'), findsOneWidget);
    expect(find.text('١٢ شارع الجمهورية'), findsOneWidget);
    expect(find.text('3 صنف'), findsOneWidget);
    expect(find.text('30.00 ج.م'), findsOneWidget);
    expect(find.textContaining('فاضل'), findsOneWidget);

    await tearDownScreen(tester);
  });

  testWidgets('accepting takes the trip and opens it', (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('اقبل الرحلة'));

    await tester.tap(find.text('اقبل الرحلة'));
    await pumpUntil(tester, find.text('استلمت من المحل'));

    expect(
      calls.any((c) => c == 'POST /api/rider/offers/5/accept/'),
      isTrue,
      reason: calls.join(', '),
    );
    // the trip screen for order 9 is on top now
    expect(find.text('طلب #9'), findsOneWidget);

    await tearDownScreen(tester);
  });

  testWidgets('declining passes the trip on and clears the card',
      (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('رفض'));

    await tester.tap(find.text('رفض'));
    await pumpUntil(tester, find.text('تمام، العرض راح لراكب تاني.'));

    expect(calls.any((c) => c == 'POST /api/rider/offers/5/decline/'), isTrue);
    expect(find.text('اقبل الرحلة'), findsNothing);

    await tearDownScreen(tester);
  });

  testWidgets('the card closes itself when the two minutes are gone',
      (tester) async {
    offers = [offerJson(secondsLeft: 1)];
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('اقبل الرحلة'));

    await tester.pump(const Duration(seconds: 2));
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.text('فات الوقت، العرض راح لراكب تاني'), findsOneWidget);
    expect(find.text('اقبل الرحلة'), findsNothing);
    expect(find.text('رفض'), findsNothing);

    await tearDownScreen(tester);
  });

  testWidgets('the availability switch stops new offers', (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('متاح لطلبات جديدة'));

    await tester.tap(find.byType(Switch));
    await pumpUntil(tester, find.text('وقفت الطلبات الجديدة.'));

    expect(bodies.any((b) => b['is_available'] == false), isTrue);
    expect(find.text('اقبل الرحلة'), findsNothing);
    expect(find.textContaining('الطلبات الجديدة مقفولة'), findsOneWidget);

    await tearDownScreen(tester);
  });
}
