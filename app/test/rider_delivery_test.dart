import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:souq_app/src/api/api_client.dart';
import 'package:souq_app/src/screens/rider_delivery_screen.dart';

Map<String, dynamic> tripJson(String status) => {
      'id': 3,
      'order_id': 9,
      'status': status,
      'fee': '30.00',
      'items_count': 3,
      'buyer_address': '١٢ شارع الجمهورية',
      'notes': 'الدور التالت',
      'stores': [
        {
          'sub_order_id': 21,
          'name': 'خضار الأمانة',
          'address': 'شارع الجيش',
          'phone': '',
          'status': status == 'assigned' ? 'ready' : 'with_driver',
          'picked_up': status != 'assigned',
        },
      ],
      'picked_up_at': status == 'assigned'
          ? null
          : DateTime.now().toUtc().toIso8601String(),
      'delivered_at': status == 'delivered'
          ? DateTime.now().toUtc().toIso8601String()
          : null,
    };

Future<void> pumpUntil(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 40; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    if (finder.evaluate().isNotEmpty) return;
  }
  throw TestFailure('never found $finder');
}

void main() {
  late String status;
  late List<String> calls;

  ApiClient fakeApi() {
    return ApiClient(
      baseUrl: 'http://test.local/api',
      client: MockClient((request) async {
        final path = request.url.path;
        calls.add('${request.method} $path');
        if (request.method == 'GET' && path.endsWith('/deliveries/3/')) {
          return http.Response(jsonEncode(tripJson(status)), 200,
              headers: {'content-type': 'application/json'});
        }
        if (path.endsWith('/pickup/')) {
          status = 'picked_up';
          return http.Response(
              jsonEncode({'delivery': tripJson(status), 'order': {}}), 200,
              headers: {'content-type': 'application/json'});
        }
        if (path.endsWith('/deliver/')) {
          status = 'delivered';
          return http.Response(
              jsonEncode({'delivery': tripJson(status), 'order': {}}), 200,
              headers: {'content-type': 'application/json'});
        }
        return http.Response('{}', 200);
      }),
    );
  }

  Widget wrap(ApiClient api) => MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const RiderDeliveryScreen(deliveryId: 3),
        ),
      );

  setUp(() {
    status = 'assigned';
    calls = [];
  });

  testWidgets('the trip shows the fee, the store, the buyer and the note',
      (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('استلمت من المحل'));

    expect(find.text('30.00 ج.م'), findsOneWidget);
    expect(find.text('خضار الأمانة'), findsOneWidget);
    expect(find.text('شارع الجيش'), findsOneWidget);
    expect(find.text('١٢ شارع الجمهورية'), findsOneWidget);
    expect(find.text('3 صنف'), findsOneWidget);
    expect(find.text('الدور التالت'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('pickup calls the API and swaps the button for delivery',
      (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('استلمت من المحل'));

    await tester.tap(find.text('استلمت من المحل'));
    await pumpUntil(tester, find.text('اتسلّم للعميل'));

    expect(
      calls.any((c) => c.contains('POST') && c.contains('/pickup/')),
      isTrue,
      reason: 'pickup must go through the real endpoint',
    );
    expect(find.text('استلمت من المحل'), findsNothing);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('delivering calls the API and shows it is done', (tester) async {
    status = 'picked_up';
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('اتسلّم للعميل'));

    await tester.tap(find.text('اتسلّم للعميل'));
    await pumpUntil(tester, find.text('الرحلة دي اتسلمت خلاص'));

    expect(
      calls.any((c) => c.contains('POST') && c.contains('/deliver/')),
      isTrue,
      reason: 'delivery must go through the real endpoint',
    );

    await tester.pumpWidget(const SizedBox());
  });
}
