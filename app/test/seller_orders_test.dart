import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:souq_app/src/api/api_client.dart';
import 'package:souq_app/src/screens/seller_orders_screen.dart';

/// A fake seller slice, in the shape the API returns.
Map<String, dynamic> subOrderJson(String status) => {
      'id': 11,
      'order': 5,
      'store': 7,
      'store_name': 'خضار الأمانة',
      'status': status,
      'goods_total': '50.00',
      'refunded_amount': status == 'refunded' ? '50.00' : '0.00',
      'rejection_reason': status == 'refunded' ? 'خلص' : '',
      'accept_deadline': DateTime.now()
          .add(const Duration(minutes: 10))
          .toUtc()
          .toIso8601String(),
      'order_notes': 'من غير بصل',
      'order_status': status,
      'buyer_name': 'Buyer',
      'buyer_phone': '+201111111111',
      'items': [
        {
          'id': 1,
          'product': 1,
          'product_name': 'طماطم',
          'unit_price': '25.00',
          'quantity': 2,
          'line_total': '50.00',
        },
      ],
    };

/// Pumps frames until [finder] shows up, without waiting for a quiet frame:
/// the countdown ticks every second, so pumpAndSettle would never return.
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

  Widget wrap(ApiClient api) {
    return MultiProvider(
      providers: [Provider<ApiClient>.value(value: api)],
      child: MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: const SellerOrdersScreen(),
      ),
    );
  }

  ApiClient fakeApi() {
    return ApiClient(
      baseUrl: 'http://test.local/api',
      client: MockClient((request) async {
        final path = request.url.path;
        calls.add('${request.method} $path');
        if (request.method == 'GET' && path.endsWith('/sub-orders/')) {
          return http.Response(jsonEncode([subOrderJson(status)]), 200,
              headers: {'content-type': 'application/json'});
        }
        if (path.endsWith('/advance/')) {
          status = 'accepted';
          return http.Response(
            jsonEncode({'sub_order': subOrderJson(status), 'order': {}}),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        if (path.endsWith('/reject/')) {
          status = 'refunded';
          return http.Response(
            jsonEncode({'sub_order': subOrderJson(status), 'order': {}}),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        return http.Response('{}', 200);
      }),
    );
  }

  setUp(() {
    status = 'paid';
    calls = [];
  });

  testWidgets('a paid slice shows the note, the countdown and both buttons',
      (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('طلب #11'));

    expect(find.text('ملاحظة العميل: من غير بصل'), findsOneWidget);
    expect(find.textContaining('فاضل'), findsOneWidget);
    expect(find.text('قبول'), findsOneWidget);
    expect(find.text('رفض'), findsOneWidget);
    expect(find.text('المحل قبل الطلب'), findsNothing);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('accepting calls the API and the slice moves on', (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('قبول'));

    await tester.tap(find.text('قبول'));
    await pumpUntil(tester, find.text('المحل قبل الطلب'));

    expect(
      calls.any((c) => c.contains('POST') && c.contains('/advance/')),
      isTrue,
      reason: 'accept must go through the real endpoint',
    );
    expect(find.text('قبول'), findsNothing,
        reason: 'buttons go away once accepted');

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('rejecting asks for a reason and refunds the slice',
      (tester) async {
    await tester.pumpWidget(wrap(fakeApi()));
    await pumpUntil(tester, find.text('رفض'));

    await tester.tap(find.text('رفض'));
    await pumpUntil(tester, find.text('رفض الطلب'));

    await tester.enterText(find.byType(TextField).last, 'خلص من عندنا');
    await tester.tap(find.widgetWithText(FilledButton, 'رفض الطلب'));
    await pumpUntil(tester, find.text('اترجعت فلوسه'));

    expect(
      calls.any((c) => c.contains('POST') && c.contains('/reject/')),
      isTrue,
      reason: 'reject must go through the real endpoint',
    );
    expect(find.text('خلص'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
  });
}
