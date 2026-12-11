import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:souq_app/src/api/api_client.dart';
import 'package:souq_app/src/screens/order_screen.dart';
import 'package:souq_app/src/widgets/rider_card.dart';

Map<String, dynamic> orderJson(String status) => {
      'id': 9,
      'status': status,
      'total': '235.00',
      'sub_orders': [],
      'payments': [],
    };

Map<String, dynamic> riderJson({required bool live}) => {
      'id': 4,
      'name': 'محمود الدليفري',
      'vehicle': 'موتوسيكل',
      'vehicle_plate': 'س ص ع 1234',
      'photo_url': null,
      'phone': live ? '+201111111114' : null,
      'is_live': live,
    };

Future<void> pumpUntil(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 40; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    if (finder.evaluate().isNotEmpty) return;
  }
  throw TestFailure('never found $finder');
}

void main() {
  testWidgets('the buyer sees the rider on a live order and can call',
      (tester) async {
    final api = ApiClient(
      baseUrl: 'http://test.local/api',
      client: MockClient((request) async {
        if (request.url.path.endsWith('/rider/')) {
          return http.Response(jsonEncode(riderJson(live: true)), 200,
              headers: {'content-type': 'application/json'});
        }
        return http.Response(jsonEncode(orderJson('with_driver')), 200,
            headers: {'content-type': 'application/json'});
      }),
    );

    await tester.pumpWidget(MultiProvider(
      providers: [Provider<ApiClient>.value(value: api)],
      child: MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: const OrderScreen(orderId: 9),
      ),
    ));
    await pumpUntil(tester, find.text('محمود الدليفري'));

    expect(find.text('موتوسيكل - س ص ع 1234'), findsOneWidget);
    expect(find.text('+201111111114'), findsOneWidget);
    expect(find.byTooltip('اتصل بالمندوب'), findsOneWidget);
  });

  testWidgets('after delivery the number is gone but the card stays',
      (tester) async {
    final api = ApiClient(
      baseUrl: 'http://test.local/api',
      client: MockClient((request) async {
        if (request.url.path.endsWith('/rider/')) {
          return http.Response(jsonEncode(riderJson(live: false)), 200,
              headers: {'content-type': 'application/json'});
        }
        return http.Response(jsonEncode(orderJson('delivered')), 200,
            headers: {'content-type': 'application/json'});
      }),
    );

    await tester.pumpWidget(MultiProvider(
      providers: [Provider<ApiClient>.value(value: api)],
      child: MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: const OrderScreen(orderId: 9),
      ),
    ));
    await pumpUntil(tester, find.text('محمود الدليفري'));

    expect(find.text('+201111111114'), findsNothing);
    expect(find.byTooltip('اتصل بالمندوب'), findsNothing);
    expect(find.textContaining('الرقم بيتشال بعد التسليم'), findsOneWidget);
    expect(find.text('موتوسيكل - س ص ع 1234'), findsOneWidget);
  });

  testWidgets('an order with no rider shows no card', (tester) async {
    final api = ApiClient(
      baseUrl: 'http://test.local/api',
      client: MockClient((request) async {
        if (request.url.path.endsWith('/rider/')) {
          return http.Response('{"detail": "No rider on this order yet."}', 404,
              headers: {'content-type': 'application/json'});
        }
        return http.Response(jsonEncode(orderJson('paid')), 200,
            headers: {'content-type': 'application/json'});
      }),
    );

    await tester.pumpWidget(MultiProvider(
      providers: [Provider<ApiClient>.value(value: api)],
      child: MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: const OrderScreen(orderId: 9),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.byType(RiderCardView), findsNothing);
  });
}
