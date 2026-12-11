import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:souq_app/main.dart';
import 'package:souq_app/src/api/api_client.dart';

/// A fake API that answers /me with the given role and stubs the screens' loads.
ApiClient apiForRole(String role) {
  return ApiClient(
    baseUrl: 'http://test.local/api',
    client: MockClient((request) async {
      final path = request.url.path;
      String body = '{}';
      if (path.endsWith('/auth/me/')) {
        body = jsonEncode({
          'id': 1,
          'phone': '+201001234567',
          'full_name': 'Someone',
          'role': role,
        });
      } else if (path.endsWith('/seller/dashboard/')) {
        body = jsonEncode({
          'store': {
            'id': 7,
            'owner': 1,
            'city': 1,
            'city_name': 'Shebin El Kom',
            'name': 'خضار الأمانة',
            'is_open': true,
            'address_text': 'شارع الجيش',
          },
          'wallet_balance': '120.00',
          'today': {
            'orders': 2,
            'live': 1,
            'awaiting_accept': 1,
            'delivered': 1,
            'revenue': '80.00',
            'pending_revenue': '40.00',
          },
        });
      } else if (path.endsWith('/rider/dashboard/')) {
        body = jsonEncode({
          'wallet_balance': '60.00',
          'today': {'deliveries': 2, 'earnings': '60.00', 'live': 1},
          'live': [
            {
              'id': 3,
              'order_id': 9,
              'status': 'assigned',
              'fee': '30.00',
              'items_count': 3,
              'buyer_address': '١٢ شارع الجمهورية',
              'notes': '',
              'stores': [
                {'name': 'خضار الأمانة', 'address': 'شارع الجيش', 'phone': ''}
              ],
            },
          ],
          'history': [],
        });
      } else if (path.endsWith('/cities/')) {
        body = jsonEncode([
          {
            'id': 1,
            'name': 'Shebin El Kom',
            'name_ar': 'شبين الكوم',
            'slug': 'shebin',
          },
        ]);
      }
      return http.Response(body, 200,
          headers: {'content-type': 'application/json'});
    }),
  );
}

Future<void> startAs(WidgetTester tester, String role) async {
  SharedPreferences.setMockInitialValues({
    'souq.access': 'access-token',
    'souq.refresh': 'refresh-token',
  });
  await tester.pumpWidget(SouqApp(api: apiForRole(role)));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('a seller lands on the store dashboard, not the buyer flow',
      (tester) async {
    await startAs(tester, 'seller');

    expect(find.text('لوحة المحل'), findsOneWidget);
    expect(find.text('خضار الأمانة'), findsOneWidget);
    expect(find.text('اختار مدينتك'), findsNothing);
    expect(find.text('الطلبات'), findsOneWidget);
    expect(find.text('المنتجات'), findsOneWidget);
    // today's numbers from the dashboard endpoint
    expect(find.text('مستنيين ردك'), findsOneWidget);
    expect(find.text('120.00 ج.م'), findsOneWidget);
  });

  testWidgets('a buyer still lands on the city list', (tester) async {
    await startAs(tester, 'buyer');

    expect(find.text('اختار مدينتك'), findsOneWidget);
    expect(find.text('شبين الكوم'), findsOneWidget);
    expect(find.text('لوحة المحل'), findsNothing);
  });

  testWidgets('a driver lands on the rider home, not the shop or the market',
      (tester) async {
    await startAs(tester, 'driver');

    expect(find.text('شغل الدليفري'), findsOneWidget);
    expect(find.text('رحلات شغالة'), findsOneWidget);
    expect(find.text('طلب #9'), findsOneWidget);
    expect(find.textContaining('هتكسب'), findsOneWidget);
    expect(find.text('لوحة المحل'), findsNothing);
    expect(find.text('اختار مدينتك'), findsNothing);
  });
}
