import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:souq_app/src/api/api_client.dart';
import 'package:souq_app/src/models/models.dart';
import 'package:souq_app/src/screens/checkout_screen.dart';
import 'package:souq_app/src/state/cart.dart';

Map<String, dynamic> orderJson(int id, String status) => {
      'id': id,
      'status': status,
      'total': '55.00',
      'sub_orders': [],
      'payments': [],
    };

void main() {
  testWidgets('the fake gateway path pays the order and opens it',
      (tester) async {
    final calls = <String>[];
    var status = 'new';
    final api = ApiClient(
      baseUrl: 'http://test.local/api',
      client: MockClient((request) async {
        final path = request.url.path;
        calls.add('${request.method} $path');
        if (path.endsWith('/orders/')) {
          return http.Response(jsonEncode(orderJson(9, 'new')), 201,
              headers: {'content-type': 'application/json'});
        }
        if (path.endsWith('/pay/intent/')) {
          return http.Response(
            jsonEncode({
              'payment_id': 1,
              'provider': 'fake',
              'reference': 'fake-1',
              'checkout_url': '/api/payments/fake/checkout/fake-1/',
              'amount': '55.00',
            }),
            201,
            headers: {'content-type': 'application/json'},
          );
        }
        if (path.contains('/payments/fake/simulate/')) {
          status = 'paid';
          return http.Response(jsonEncode({'status': 'paid'}), 200,
              headers: {'content-type': 'application/json'});
        }
        if (request.method == 'GET' && path.endsWith('/orders/9/')) {
          return http.Response(jsonEncode(orderJson(9, status)), 200,
              headers: {'content-type': 'application/json'});
        }
        return http.Response('{}', 200);
      }),
    );

    final cart = Cart()
      ..add(const Product(
        id: 3,
        storeId: 2,
        storeName: 'خضار الأمانة',
        name: 'طماطم',
        price: 25,
      ));

    await tester.pumpWidget(MultiProvider(
      providers: [
        Provider<ApiClient>.value(value: api),
        ChangeNotifierProvider<Cart>.value(value: cart),
      ],
      child: MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: CheckoutScreen(
          city: const City(id: 1, name: 'شبين الكوم', slug: 'shebin'),
          pollAttempts: 2,
          pollInterval: const Duration(milliseconds: 20),
        ),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));

    await tester.tap(find.text('أكد الطلب وادفع'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    // the fake gateway asks what the payment should do
    expect(find.text('بوابة الدفع (تجريبي)'), findsOneWidget);
    await tester.tap(find.text('نجح الدفع'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(calls, contains('POST /api/orders/9/pay/intent/'));
    expect(
      calls.any((call) => call.contains('/payments/fake/simulate/9/')),
      isTrue,
    );
    expect(cart.itemCount, 0);
    expect(find.textContaining('طلب رقم 9'), findsOneWidget);
  });

  testWidgets('a failed payment keeps the order and says so', (tester) async {
    final calls = <String>[];
    var status = 'new';
    final api = ApiClient(
      baseUrl: 'http://test.local/api',
      client: MockClient((request) async {
        final path = request.url.path;
        calls.add('${request.method} $path');
        if (path.endsWith('/orders/')) {
          return http.Response(jsonEncode(orderJson(9, 'new')), 201,
              headers: {'content-type': 'application/json'});
        }
        if (path.endsWith('/pay/intent/')) {
          return http.Response(
            jsonEncode({
              'payment_id': 1,
              'provider': 'fake',
              'reference': 'fake-1',
              'checkout_url': '/api/payments/fake/checkout/fake-1/',
              'amount': '55.00',
            }),
            201,
            headers: {'content-type': 'application/json'},
          );
        }
        if (path.contains('/payments/fake/simulate/')) {
          return http.Response(jsonEncode({'status': 'failed'}), 200,
              headers: {'content-type': 'application/json'});
        }
        if (request.method == 'GET' && path.endsWith('/orders/9/')) {
          return http.Response(jsonEncode(orderJson(9, status)), 200,
              headers: {'content-type': 'application/json'});
        }
        return http.Response('{}', 200);
      }),
    );

    final cart = Cart()
      ..add(const Product(
        id: 3,
        storeId: 2,
        storeName: 'خضار الأمانة',
        name: 'طماطم',
        price: 25,
      ));

    await tester.pumpWidget(MultiProvider(
      providers: [
        Provider<ApiClient>.value(value: api),
        ChangeNotifierProvider<Cart>.value(value: cart),
      ],
      child: MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: const [Locale('ar'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: CheckoutScreen(
          city: const City(id: 1, name: 'شبين الكوم', slug: 'shebin'),
          pollAttempts: 2,
          pollInterval: const Duration(milliseconds: 20),
        ),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));

    await tester.tap(find.text('أكد الطلب وادفع'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.text('فشل الدفع'));
    await tester.pump();
    await tester.pumpAndSettle(const Duration(milliseconds: 50));

    expect(find.textContaining('الدفع فشل'), findsOneWidget);
    // the checkout is left behind and the cart is kept for another try
    expect(find.byType(CheckoutScreen), findsNothing, reason: calls.join(' | '));
    expect(cart.itemCount, 1, reason: calls.join(' | '));
    // the cart is kept so the buyer can try again
    expect(cart.itemCount, 1);
  });
}
