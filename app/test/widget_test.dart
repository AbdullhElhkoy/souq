import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:souq_app/main.dart';
import 'package:souq_app/src/api/api_client.dart';

ApiClient fakeApi({required String Function(http.Request) respond}) {
  return ApiClient(
    baseUrl: 'http://test.local/api',
    client: MockClient((request) async {
      final body = respond(request);
      return http.Response(body, 200, headers: {'content-type': 'application/json'});
    }),
  );
}

void main() {
  testWidgets('with no stored token the app opens on the login screen',
      (tester) async {
    SharedPreferences.setMockInitialValues({});
    final api = fakeApi(respond: (_) => '{}');

    await tester.pumpWidget(SouqApp(api: api));
    await tester.pumpAndSettle();

    expect(find.text('سوق'), findsOneWidget);
    expect(find.text('أرسل الكود'), findsOneWidget);
    expect(find.text('رقم الموبايل'), findsOneWidget);
  });

  testWidgets('a stored token is checked against /me and lands on the city list',
      (tester) async {
    SharedPreferences.setMockInitialValues({
      'souq.access': 'access-token',
      'souq.refresh': 'refresh-token',
    });
    final api = fakeApi(respond: (request) {
      if (request.url.path.endsWith('/auth/me/')) {
        return jsonEncode({
          'id': 1,
          'phone': '+201001234567',
          'full_name': 'Buyer',
          'role': 'buyer',
        });
      }
      if (request.url.path.endsWith('/cities/')) {
        return jsonEncode([
          {'id': 1, 'name': 'Shebin El Kom', 'name_ar': 'شبين الكوم', 'slug': 'shebin'},
        ]);
      }
      return '{}';
    });

    await tester.pumpWidget(SouqApp(api: api));
    await tester.pumpAndSettle();

    expect(find.text('اختار مدينتك'), findsOneWidget);
    expect(find.text('شبين الكوم'), findsOneWidget);
  });
}
