import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:souq_app/src/api/api_client.dart';
import 'package:souq_app/src/screens/rider_delivery_screen.dart';

Map<String, dynamic> stopJson(String name, {required int id, required bool pickedUp}) => {
      'sub_order_id': id,
      'name': name,
      'address': 'شارع الجيش',
      'phone': '',
      'status': pickedUp ? 'with_driver' : 'ready',
      'picked_up': pickedUp,
      'picked_up_at': pickedUp ? DateTime.now().toUtc().toIso8601String() : null,
    };

Map<String, dynamic> tripJson({
  required bool firstPicked,
  required bool secondPicked,
}) {
  final allPicked = firstPicked && secondPicked;
  return {
    'id': 7,
    'order_id': 9,
    'status': allPicked ? 'picked_up' : 'assigned',
    'fee': '30.00',
    'items_count': 5,
    'buyer_address': '١٢ شارع الجمهورية',
    'notes': '',
    'stores': [
      stopJson('خضار الأمانة', id: 11, pickedUp: firstPicked),
      stopJson('بقالة النور', id: 12, pickedUp: secondPicked),
    ],
    'picked_up_at': allPicked ? DateTime.now().toUtc().toIso8601String() : null,
    'delivered_at': null,
  };
}

Future<void> pumpUntil(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 40; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    if (finder.evaluate().isNotEmpty) return;
  }
  throw TestFailure('never found $finder');
}

void main() {
  late bool firstPicked;
  late bool secondPicked;
  late List<Map<String, dynamic>> bodies;

  ApiClient fakeApi() => ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((request) async {
          final path = request.url.path;
          if (request.method == 'GET' && path.endsWith('/deliveries/7/')) {
            return http.Response(
                jsonEncode(tripJson(
                    firstPicked: firstPicked, secondPicked: secondPicked)),
                200,
                headers: {'content-type': 'application/json'});
          }
          if (path.endsWith('/pickup/')) {
            final body = request.body.isEmpty
                ? <String, dynamic>{}
                : jsonDecode(request.body) as Map<String, dynamic>;
            bodies.add(body);
            if (body['sub_order'] == 11) firstPicked = true;
            if (body['sub_order'] == 12) secondPicked = true;
            if (body.isEmpty) {
              firstPicked = true;
              secondPicked = true;
            }
            return http.Response(
                jsonEncode({
                  'delivery': tripJson(
                      firstPicked: firstPicked, secondPicked: secondPicked),
                  'order': {},
                }),
                200,
                headers: {'content-type': 'application/json'});
          }
          return http.Response('{}', 200,
              headers: {'content-type': 'application/json'});
        }),
      );

  Widget wrap(ApiClient api) => MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const RiderDeliveryScreen(deliveryId: 7),
        ),
      );

  setUp(() {
    firstPicked = false;
    secondPicked = false;
    bodies = [];
  });

  testWidgets('each store is collected on its own', (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('استلمت من المحل'));

    // two shops, nothing collected yet
    expect(find.text('استلمت'), findsNWidgets(2));
    expect(find.text('اتسلّم للعميل'), findsNothing);

    await tester.tap(find.text('استلمت').first);
    await pumpUntil(tester, find.text('استلمت الباقي'));

    expect(bodies.last['sub_order'], 11);
    expect(firstPicked, isTrue);
    expect(secondPicked, isFalse);
    // the second shop is still waiting, so the drop-off stays closed
    expect(find.text('اتسلّم للعميل'), findsNothing);
    expect(find.text('استلمت'), findsOneWidget);
  });

  testWidgets('the drop-off opens only when every shop is collected',
      (tester) async {
    firstPicked = true;
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('استلمت الباقي'));

    await tester.tap(find.text('استلمت الباقي'));
    await pumpUntil(tester, find.text('اتسلّم للعميل'));

    expect(bodies.last.containsKey('sub_order'), isFalse);
    expect(firstPicked, isTrue);
    expect(secondPicked, isTrue);
  });
}
