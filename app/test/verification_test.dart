import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:souq_app/src/api/api_client.dart';
import 'package:souq_app/src/models/models.dart';
import 'package:souq_app/src/screens/policies_screen.dart';
import 'package:souq_app/src/screens/store_screen.dart';
import 'package:souq_app/src/state/cart.dart';
import 'package:souq_app/src/widgets/verification_card.dart';

Future<void> pumpUntil(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 40; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    if (finder.evaluate().isNotEmpty) return;
  }
  throw TestFailure('never found $finder');
}

Map<String, dynamic> verificationJson({
  String status = 'pending',
  String reason = '',
  List<Map<String, dynamic>>? checks,
  List<Map<String, dynamic>>? expiring,
  Map<String, dynamic>? document,
  String role = 'seller',
}) {
  final rows = checks ??
      [
        {
          'kind': 'commercial_register',
          'label': 'Commercial register',
          'present': false,
        },
        {'kind': 'shop_visit', 'label': 'Shop visit', 'present': false},
      ];
  return {
    'role': role,
    'status': status,
    'reason': reason,
    'verified_at': null,
    'checks': rows,
    'missing': [
      for (final row in rows)
        if (row['present'] != true) row['kind'],
    ],
    'expiring': expiring ?? const [],
    'document': document,
  };
}

void main() {
  group('verification card', () {
    testWidgets('a pending account is told what is missing', (tester) async {
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((_) async => http.Response('{}', 200)),
      );
      await tester.pumpWidget(MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: Scaffold(
            body: VerificationCard(
              verification: Verification.fromJson(verificationJson()),
            ),
          ),
        ),
      ));

      expect(find.textContaining('تحت المراجعة'), findsOneWidget);
      expect(find.textContaining('Commercial register'), findsOneWidget);
      expect(find.textContaining('Shop visit'), findsOneWidget);
      expect(find.text('ارفع الورقة'), findsOneWidget);
    });

    testWidgets('a rejected account sees the reason', (tester) async {
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((_) async => http.Response('{}', 200)),
      );
      await tester.pumpWidget(MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: Scaffold(
            body: VerificationCard(
              verification: Verification.fromJson(
                verificationJson(status: 'rejected', reason: 'الفيش منتهي'),
              ),
            ),
          ),
        ),
      ));

      expect(find.textContaining('مرفوض'), findsOneWidget);
      expect(find.textContaining('الفيش منتهي'), findsOneWidget);
    });

    testWidgets('a clearance about to expire is flagged', (tester) async {
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((_) async => http.Response('{}', 200)),
      );
      final verification = Verification.fromJson(verificationJson(
        role: 'driver',
        status: 'verified',
        checks: [
          {
            'kind': 'police_clearance',
            'label': 'Police clearance',
            'present': true,
            'expires_at': '2027-01-01',
            'days_left': 10,
            'expiring_soon': true,
          }
        ],
        expiring: [
          {
            'kind': 'police_clearance',
            'label': 'Police clearance',
            'present': true,
            'expires_at': '2027-01-01',
            'days_left': 10,
            'expiring_soon': true,
          }
        ],
      ));

      await tester.pumpWidget(MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: Scaffold(body: VerificationCard(verification: verification)),
        ),
      ));

      expect(find.textContaining('بينتهي بعد 10 يوم'), findsOneWidget);
    });

    testWidgets('uploading sends the file and refreshes', (tester) async {
      final calls = <String>[];
      var bodySeen = '';
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((request) async {
          calls.add('${request.method} ${request.url.path}');
          if (request.url.path.endsWith('/verification/document/')) {
            bodySeen = request.body;
            return http.Response(
              jsonEncode({
                'document': {
                  'kind': 'commercial_register',
                  'kind_label': 'Commercial register',
                  'original_name': 'cr.pdf',
                  'review': 'pending',
                  'has_file': true,
                }
              }),
              201,
              headers: {'content-type': 'application/json'},
            );
          }
          return http.Response('{}', 200);
        }),
      );
      var refreshed = false;

      await tester.pumpWidget(MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: Scaffold(
            body: VerificationCard(
              verification: Verification.fromJson(verificationJson()),
              pickDocument: () async => const PickedDocument(
                filename: 'cr.pdf',
                bytes: [37, 80, 68, 70],
                contentType: 'application/pdf',
              ),
              onChanged: () => refreshed = true,
            ),
          ),
        ),
      ));

      await tester.tap(find.text('ارفع الورقة'));
      await tester.pumpAndSettle();

      expect(calls, contains('POST /api/verification/document/'));
      expect(bodySeen, contains('cr.pdf'));
      expect(refreshed, isTrue);
      expect(find.textContaining('مستنية مراجعة'), findsOneWidget);
    });
  });

  group('policies', () {
    testWidgets('the list shows what still needs accepting', (tester) async {
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((request) async {
          if (request.url.path.endsWith('/policies/mine/')) {
            return http.Response(
              jsonEncode([
                {
                  'slug': 'terms-sellers',
                  'title_ar': 'شروط استخدام التاجر',
                  'audience': 'seller',
                  'version': 1,
                  'requires_acceptance': true,
                  'accepted': false,
                },
                {
                  'slug': 'privacy',
                  'title_ar': 'ملاحظة الخصوصية',
                  'audience': 'all',
                  'version': 1,
                  'requires_acceptance': false,
                  'accepted': false,
                },
                {
                  'slug': 'terms-riders',
                  'title_ar': 'شروط استخدام المندوب',
                  'audience': 'rider',
                  'version': 1,
                  'requires_acceptance': true,
                  'accepted': false,
                },
              ]),
              200,
              headers: {'content-type': 'application/json'},
            );
          }
          return http.Response('{}', 200);
        }),
      );

      await tester.pumpWidget(MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const PoliciesScreen(audience: 'seller'),
        ),
      ));
      await pumpUntil(tester, find.text('شروط استخدام التاجر'));

      expect(find.textContaining('مسودة - الصفحات دي محتاجة مراجعة قانونية'),
          findsOneWidget);
      expect(find.text('شروط استخدام التاجر'), findsOneWidget);
      expect(find.text('ملاحظة الخصوصية'), findsOneWidget);
      // the rider terms are not a seller's business here
      expect(find.text('شروط استخدام المندوب'), findsNothing);
      expect(find.textContaining('مطلوب توافق'), findsOneWidget);
    });

    testWidgets('accepting the terms calls the API', (tester) async {
      final calls = <String>[];
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((request) async {
          calls.add('${request.method} ${request.url.path}');
          if (request.url.path.endsWith('/policies/terms-sellers/')) {
            return http.Response(
              jsonEncode({
                'slug': 'terms-sellers',
                'title_ar': 'شروط استخدام التاجر',
                'audience': 'seller',
                'version': 1,
                'requires_acceptance': true,
                'body_ar': '١. المراجعة ...',
              }),
              200,
              headers: {'content-type': 'application/json'},
            );
          }
          return http.Response('{}', 201);
        }),
      );

      await tester.pumpWidget(MultiProvider(
        providers: [Provider<ApiClient>.value(value: api)],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const PolicyDetailScreen(
            policy: Policy(
              slug: 'terms-sellers',
              titleAr: 'شروط استخدام التاجر',
              audience: 'seller',
              version: 1,
              requiresAcceptance: true,
              bodyAr: '١. المراجعة ...',
            ),
          ),
        ),
      ));

      await tester.tap(find.text('أوافق على الشروط'));
      await tester.pumpAndSettle();

      expect(calls, contains('POST /api/policies/terms-sellers/accept/'));
      expect(find.text('وافقت على الصفحة دي'), findsOneWidget);
    });
  });

  group('reports', () {
    testWidgets('reporting a product from the shelf sends the reason',
        (tester) async {
      final calls = <String>[];
      String? body;
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((request) async {
          calls.add('${request.method} ${request.url.path}');
          if (request.url.path.endsWith('/products/')) {
            return http.Response(
              jsonEncode([
                {'id': 7, 'store': 2, 'name': 'طماطم', 'price': '25.00', 'is_available': true}
              ]),
              200,
              headers: {'content-type': 'application/json'},
            );
          }
          if (request.url.path.endsWith('/reports/')) {
            body = request.body;
            return http.Response(jsonEncode({'id': 1, 'state': 'open'}), 201,
                headers: {'content-type': 'application/json'});
          }
          return http.Response('{}', 200);
        }),
      );

      await tester.pumpWidget(MultiProvider(
        providers: [
          Provider<ApiClient>.value(value: api),
          ChangeNotifierProvider<Cart>(create: (_) => Cart()),
        ],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const StoreScreen(
            city: City(id: 1, name: 'شبين الكوم', slug: 'shebin'),
            store: Store(id: 2, name: 'خضار الأمانة', cityId: 1, isOpen: true),
          ),
        ),
      ));
      await pumpUntil(tester, find.text('طماطم'));

      await tester.tap(find.byTooltip('بلّغ عن المنتج'));
      await tester.pumpAndSettle();

      expect(find.textContaining('بلّغ عن طماطم'), findsOneWidget);

      await tester.tap(find.text('ابعت البلاغ'));
      await tester.pumpAndSettle();

      expect(calls, contains('POST /api/reports/'));
      expect(body, contains('"product":7'));
      expect(body, contains('prohibited_item'));
      expect(find.textContaining('وصل البلاغ'), findsOneWidget);
    });

    testWidgets('the store itself can be reported from the shelf', (tester) async {
      final calls = <String>[];
      final api = ApiClient(
        baseUrl: 'http://test.local/api',
        client: MockClient((request) async {
          calls.add('${request.method} ${request.url.path}');
          if (request.url.path.endsWith('/products/')) {
            return http.Response('[]', 200,
                headers: {'content-type': 'application/json'});
          }
          return http.Response(jsonEncode({'id': 2}), 201,
              headers: {'content-type': 'application/json'});
        }),
      );

      await tester.pumpWidget(MultiProvider(
        providers: [
          Provider<ApiClient>.value(value: api),
          ChangeNotifierProvider<Cart>(create: (_) => Cart()),
        ],
        child: MaterialApp(
          locale: const Locale('ar'),
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const StoreScreen(
            city: City(id: 1, name: 'شبين الكوم', slug: 'shebin'),
            store: Store(id: 2, name: 'خضار الأمانة', cityId: 1, isOpen: true),
          ),
        ),
      ));
      await tester.pumpAndSettle();

      await tester.tap(find.byTooltip('بلّغ عن المحل'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('ابعت البلاغ'));
      await tester.pumpAndSettle();

      expect(calls, contains('POST /api/reports/'));
    });
  });
}
