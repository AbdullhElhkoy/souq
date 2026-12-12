import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

import '../models/models.dart';

/// Anything the server said no to, in a form the UI can show as-is.
class ApiException implements Exception {
  ApiException(this.message, {this.statusCode, this.code});

  final String message;
  final int? statusCode;
  final String? code;

  bool get isUnauthorized => statusCode == 401;

  @override
  String toString() => message;
}

class AuthTokens {
  const AuthTokens({required this.access, required this.refresh});

  final String access;
  final String refresh;
}

class LoginResult {
  const LoginResult({
    required this.tokens,
    required this.user,
    required this.created,
  });

  final AuthTokens tokens;
  final AppUser user;
  final bool created;
}

/// A thin client over the سوق API: JSON in, JSON out, bearer token attached.
class ApiClient {
  ApiClient({required this.baseUrl, http.Client? client})
      : _client = client ?? http.Client();

  final String baseUrl;
  final http.Client _client;

  String? _access;
  String? _refresh;

  bool get hasSession => _access != null;

  void useTokens({required String access, String? refresh}) {
    _access = access;
    if (refresh != null) _refresh = refresh;
  }

  void clearSession() {
    _access = null;
    _refresh = null;
  }

  Uri _uri(String path, [Map<String, String>? query]) {
    final root = baseUrl.endsWith('/')
        ? baseUrl.substring(0, baseUrl.length - 1)
        : baseUrl;
    final uri = Uri.parse('$root/$path');
    return query == null || query.isEmpty
        ? uri
        : uri.replace(queryParameters: query);
  }

  Map<String, String> _headers({bool auth = true}) => {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        if (auth && _access != null) 'Authorization': 'Bearer $_access',
      };

  Future<dynamic> _send(
    String method,
    String path, {
    Map<String, dynamic>? body,
    Map<String, String>? query,
    bool auth = true,
  }) async {
    final uri = _uri(path, query);

    Future<http.Response> fire() {
      switch (method) {
        case 'GET':
          return _client.get(uri, headers: _headers(auth: auth));
        case 'POST':
          return _client.post(
            uri,
            headers: _headers(auth: auth),
            body: body == null ? null : jsonEncode(body),
          );
        case 'PATCH':
          return _client.patch(
            uri,
            headers: _headers(auth: auth),
            body: body == null ? null : jsonEncode(body),
          );
        default:
          throw ArgumentError('Unsupported method $method');
      }
    }

    var response = await fire();

    // An expired access token gets one silent refresh, then the call is retried.
    if (response.statusCode == 401 && auth && _refresh != null) {
      if (await _refreshAccess()) {
        response = await fire();
      }
    }

    final decoded = _decode(response);
    if (response.statusCode >= 400) {
      throw _asException(decoded, response.statusCode);
    }
    return decoded;
  }

  dynamic _decode(http.Response response) {
    if (response.body.isEmpty) return <String, dynamic>{};
    try {
      return jsonDecode(response.body);
    } catch (_) {
      return <String, dynamic>{'detail': response.body};
    }
  }

  ApiException _asException(dynamic decoded, int statusCode) {
    if (decoded is Map<String, dynamic>) {
      final detail = decoded['detail'];
      if (detail is String) {
        return ApiException(
          detail,
          statusCode: statusCode,
          code: decoded['code'] as String?,
        );
      }
      final parts = <String>[];
      decoded.forEach((key, value) {
        if (value is List) {
          parts.addAll(value.map((item) => item.toString()));
        } else if (value is String) {
          parts.add(value);
        }
      });
      if (parts.isNotEmpty) {
        return ApiException(parts.join('\n'), statusCode: statusCode);
      }
    }
    return ApiException('حصلت مشكلة غير متوقعة ($statusCode)',
        statusCode: statusCode);
  }

  Future<bool> _refreshAccess() async {
    final refresh = _refresh;
    if (refresh == null) return false;
    final response = await _client.post(
      _uri('auth/refresh/'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode({'refresh': refresh}),
    );
    if (response.statusCode != 200) {
      clearSession();
      return false;
    }
    final data = _decode(response);
    if (data is Map<String, dynamic> && data['access'] is String) {
      _access = data['access'] as String;
      return true;
    }
    clearSession();
    return false;
  }

  // -- auth ---------------------------------------------------------------

  Future<Map<String, dynamic>> requestOtp(String phone) async {
    final data = await _send(
      'POST',
      'auth/request-otp/',
      body: {'phone': phone},
      auth: false,
    );
    return data as Map<String, dynamic>;
  }

  Future<LoginResult> verifyOtp({
    required String phone,
    required String code,
  }) async {
    final data = await _send(
      'POST',
      'auth/verify-otp/',
      body: {'phone': phone, 'code': code},
      auth: false,
    ) as Map<String, dynamic>;

    final tokens = AuthTokens(
      access: data['access'] as String,
      refresh: data['refresh'] as String,
    );
    useTokens(access: tokens.access, refresh: tokens.refresh);
    return LoginResult(
      tokens: tokens,
      user: AppUser.fromJson(data['user'] as Map<String, dynamic>),
      created: data['created'] as bool? ?? false,
    );
  }

  Future<AppUser> me() async {
    final data = await _send('GET', 'auth/me/') as Map<String, dynamic>;
    return AppUser.fromJson(data);
  }

  // -- catalogue ----------------------------------------------------------

  Future<List<City>> cities() async {
    final data = await _send('GET', 'cities/', auth: false) as List<dynamic>;
    return data
        .map((item) => City.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<List<Store>> storesInCity(String citySlug) async {
    final data = await _send(
      'GET',
      'stores/',
      query: {'city': citySlug},
      auth: false,
    ) as List<dynamic>;
    return data
        .map((item) => Store.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<List<Product>> productsOfStore(int storeId) async {
    final data = await _send(
      'GET',
      'products/',
      query: {'store': '$storeId'},
      auth: false,
    ) as List<dynamic>;
    return data
        .map((item) => Product.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  // -- orders -------------------------------------------------------------

  Future<Order> createOrder({
    required int cityId,
    required List<Map<String, int>> items,
    String notes = '',
  }) async {
    final data = await _send(
      'POST',
      'orders/',
      body: {'city': cityId, 'items': items, 'notes': notes},
    ) as Map<String, dynamic>;
    return Order.fromJson(data);
  }

  Future<PaymentMethods> paymentMethods() async {
    final data =
        await _send('GET', 'payment-methods/', auth: false) as Map<String, dynamic>;
    return PaymentMethods.fromJson(data);
  }

  /// No method means "whatever the order was created with", which the server
  /// only accepts if it is an allowed one.
  Future<Order> payOrder(int orderId, {String? method}) async {
    final data = await _send(
      'POST',
      'orders/$orderId/pay/',
      body: {'method': ?method},
    ) as Map<String, dynamic>;
    return Order.fromJson(data);
  }

  Future<Order> order(int orderId) async {
    final data = await _send('GET', 'orders/$orderId/') as Map<String, dynamic>;
    return Order.fromJson(data);
  }

  // -- seller -------------------------------------------------------------

  Future<SellerDashboard> sellerDashboard() async {
    final data = await _send('GET', 'seller/dashboard/') as Map<String, dynamic>;
    return SellerDashboard.fromJson(data);
  }

  Future<List<SubOrder>> subOrders({int? storeId, String? status}) async {
    final query = <String, String>{};
    if (storeId != null) query['store'] = '$storeId';
    if (status != null) query['status'] = status;
    final data = await _send('GET', 'sub-orders/', query: query) as List<dynamic>;
    return data
        .map((item) => SubOrder.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<SubOrder> acceptSubOrder(int subOrderId) async {
    final data = await _send(
      'POST',
      'sub-orders/$subOrderId/advance/',
      body: {'status': 'accepted'},
    ) as Map<String, dynamic>;
    return SubOrder.fromJson(data['sub_order'] as Map<String, dynamic>);
  }

  Future<SubOrder> rejectSubOrder(int subOrderId, {String reason = ''}) async {
    final data = await _send(
      'POST',
      'sub-orders/$subOrderId/reject/',
      body: {'reason': reason},
    ) as Map<String, dynamic>;
    return SubOrder.fromJson(data['sub_order'] as Map<String, dynamic>);
  }

  /// The seller's own catalogue, including items switched off.
  Future<List<Product>> sellerProducts(int storeId) async {
    final data = await _send(
      'GET',
      'products/',
      query: {'store': '$storeId'},
    ) as List<dynamic>;
    return data
        .map((item) => Product.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<Product> updateProduct(
    int productId, {
    double? price,
    bool? isAvailable,
  }) async {
    final body = <String, dynamic>{};
    if (price != null) body['price'] = price.toStringAsFixed(2);
    if (isAvailable != null) body['is_available'] = isAvailable;
    final data = await _send(
      'PATCH',
      'products/$productId/',
      body: body,
    ) as Map<String, dynamic>;
    return Product.fromJson(data);
  }

  Future<Product> createProduct({
    required int storeId,
    required String name,
    required double price,
    String unit = '',
  }) async {
    final data = await _send(
      'POST',
      'products/new/',
      body: {
        'store': storeId,
        'name': name,
        'price': price.toStringAsFixed(2),
        'unit': unit,
      },
    ) as Map<String, dynamic>;
    return Product.fromJson(data);
  }

  // -- rider --------------------------------------------------------------

  Future<RiderDashboard> riderDashboard() async {
    final data = await _send('GET', 'rider/dashboard/') as Map<String, dynamic>;
    return RiderDashboard.fromJson(data);
  }

  Future<RiderDelivery> delivery(int deliveryId) async {
    final data =
        await _send('GET', 'deliveries/$deliveryId/') as Map<String, dynamic>;
    return RiderDelivery.fromJson(data);
  }

  /// "I have it from the store." With `subOrderId`, only that store's slice.
  Future<RiderDelivery> pickupDelivery(int deliveryId, {int? subOrderId}) async {
    final data = await _send(
      'POST',
      'deliveries/$deliveryId/pickup/',
      body: subOrderId == null ? null : {'sub_order': subOrderId},
    ) as Map<String, dynamic>;
    return RiderDelivery.fromJson(data['delivery'] as Map<String, dynamic>);
  }

  /// The offers waiting for an answer right now, and my availability switch.
  Future<RiderOffers> riderOffers() async {
    final data = await _send('GET', 'rider/offers/') as Map<String, dynamic>;
    return RiderOffers.fromJson(data);
  }

  /// Take the trip. The server gives it to the first rider who answers.
  Future<RiderDelivery> acceptOffer(int offerId) async {
    final data = await _send(
      'POST',
      'rider/offers/$offerId/accept/',
    ) as Map<String, dynamic>;
    return RiderDelivery.fromJson(data['delivery'] as Map<String, dynamic>);
  }

  /// Pass it on. True when the server has asked the next rider.
  Future<bool> declineOffer(int offerId, {String reason = ''}) async {
    final data = await _send(
      'POST',
      'rider/offers/$offerId/decline/',
      body: {'reason': reason},
    ) as Map<String, dynamic>;
    return data['next_offer_sent'] as bool? ?? false;
  }

  /// The rider's own switch on new offers; live trips carry on either way.
  Future<bool> setAvailability(bool isAvailable) async {
    final data = await _send(
      'POST',
      'rider/availability/',
      body: {'is_available': isAvailable},
    ) as Map<String, dynamic>;
    return data['is_available'] as bool? ?? isAvailable;
  }

  /// Handed to the buyer: the store and the rider get paid.
  Future<RiderDelivery> deliverDelivery(int deliveryId) async {
    final data = await _send(
      'POST',
      'deliveries/$deliveryId/deliver/',
    ) as Map<String, dynamic>;
    return RiderDelivery.fromJson(data['delivery'] as Map<String, dynamic>);
  }

  Future<Store> updateStore(int storeId, {bool? isOpen, String? name}) async {
    final body = <String, dynamic>{};
    if (isOpen != null) body['is_open'] = isOpen;
    if (name != null) body['name'] = name;
    final data = await _send(
      'PATCH',
      'stores/$storeId/',
      body: body,
    ) as Map<String, dynamic>;
    return Store.fromJson(data);
  }

  // -- verification, policies, reports -----------------------------------

  /// My own review state: status, reason, checks, what is missing, expiry.
  Future<Verification> verification() async {
    final data = await _send('GET', 'verification/') as Map<String, dynamic>;
    return Verification.fromJson(data);
  }

  /// The policy pages, without their text.
  Future<List<Policy>> policies({String? audience}) async {
    final data = await _send(
      'GET',
      'policies/',
      query: audience == null ? null : {'audience': audience},
      auth: false,
    ) as List<dynamic>;
    return data
        .map((item) => Policy.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  /// Every policy with what I have already accepted.
  Future<List<Policy>> myPolicies() async {
    final data = await _send('GET', 'policies/mine/') as List<dynamic>;
    return data
        .map((item) => Policy.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<Policy> policy(String slug) async {
    final data =
        await _send('GET', 'policies/$slug/', auth: false) as Map<String, dynamic>;
    return Policy.fromJson(data);
  }

  Future<void> acceptPolicy(String slug) async {
    await _send('POST', 'policies/$slug/accept/', body: const {});
  }

  /// Flag a store or one product. The server files it in the admin queue.
  Future<void> sendReport({
    int? storeId,
    int? productId,
    required String reason,
    String note = '',
  }) async {
    await _send('POST', 'reports/', body: {
      'store': ?storeId,
      'product': ?productId,
      'reason': reason,
      'note': note,
    });
  }

  /// Upload the one verification document. The file is stored privately on the
  /// server: nothing here ever receives a link to it.
  Future<VerificationDocument> uploadDocument({
    required String kind,
    required List<int> bytes,
    required String filename,
    String contentType = 'application/pdf',
  }) async {
    Future<http.StreamedResponse> fire() async {
      final request = http.MultipartRequest('POST', _uri('verification/document/'))
        ..headers.addAll(_headers(auth: true))
        ..fields['kind'] = kind
        ..files.add(http.MultipartFile.fromBytes(
          'file',
          bytes,
          filename: filename,
          contentType: MediaType.parse(contentType),
        ));
      return _client.send(request);
    }

    var streamed = await fire();
    if (streamed.statusCode == 401 && _refresh != null) {
      if (await _refreshAccess()) {
        streamed = await fire();
      }
    }
    final response = await http.Response.fromStream(streamed);
    final decoded = _decode(response);
    if (response.statusCode >= 400) {
      throw _asException(decoded, response.statusCode);
    }
    final document = (decoded as Map<String, dynamic>)['document'];
    return VerificationDocument.fromJson(document as Map<String, dynamic>);
  }


  /// The rider card for one order. The server only answers the people on it,
  /// and only gives the number while the order is still running.
  Future<RiderCard?> orderRider(int orderId) async {
    try {
      final data = await _send('GET', 'orders/$orderId/rider/');
      return RiderCard.fromJson(data as Map<String, dynamic>);
    } on ApiException catch (e) {
      if (e.statusCode == 404) return null;
      rethrow;
    }
  }

  Future<RiderProfile> riderProfile() async {
    final data = await _send('GET', 'rider/profile/') as Map<String, dynamic>;
    return RiderProfile.fromJson(data);
  }

  Future<RiderProfile> updateRiderProfile({
    String? fullName,
    String? vehicle,
    String? vehiclePlate,
    List<int>? photoBytes,
    String? photoFilename,
    String? photoContentType,
  }) async {
    Future<http.StreamedResponse> fire() async {
      final request = http.MultipartRequest('PATCH', _uri('rider/profile/'))
        ..headers.addAll(_headers(auth: true));
      if (fullName != null) request.fields['full_name'] = fullName;
      if (vehicle != null) request.fields['vehicle'] = vehicle;
      if (vehiclePlate != null) request.fields['vehicle_plate'] = vehiclePlate;
      if (photoBytes != null && photoFilename != null) {
        request.files.add(http.MultipartFile.fromBytes(
          'photo',
          photoBytes,
          filename: photoFilename,
          contentType: MediaType.parse(photoContentType ?? 'image/jpeg'),
        ));
      }
      return _client.send(request);
    }

    var streamed = await fire();
    if (streamed.statusCode == 401 && _refresh != null) {
      if (await _refreshAccess()) {
        streamed = await fire();
      }
    }
    final response = await http.Response.fromStream(streamed);
    final decoded = _decode(response);
    if (response.statusCode >= 400) {
      throw _asException(decoded, response.statusCode);
    }
    return RiderProfile.fromJson(decoded as Map<String, dynamic>);
  }

  /// The absolute URL of a rider photo, for an authenticated Image.network.
  String photoUrl(String path) {
    final root = baseUrl.endsWith('/')
        ? baseUrl.substring(0, baseUrl.length - 1)
        : baseUrl;
    // the API hands back "/api/riders/3/photo/"; the base already ends in /api
    return '$root${path.startsWith('/api') ? path.substring(4) : path}';
  }

  Map<String, String> authHeaders() => _headers(auth: true);


  /// Open a payment attempt with the server's gateway.
  ///
  /// The order is not paid by this call: the buyer pays on the gateway's page,
  /// and the gateway's callback is what marks the order paid.
  Future<PaymentIntent> startPayment(
    int orderId, {
    String? method,
    String returnUrl = '',
  }) async {
    final data = await _send(
      'POST',
      'orders/$orderId/pay/intent/',
      body: {'method': ?method, 'return_url': returnUrl},
    ) as Map<String, dynamic>;
    return PaymentIntent.fromJson(data);
  }

  /// Development only: make the fake gateway send its signed callback.
  Future<String> simulatePayment(
    int orderId, {
    String outcome = 'success',
    String eventId = '',
  }) async {
    final data = await _send(
      'POST',
      'payments/fake/simulate/$orderId/',
      body: {'outcome': outcome, 'event_id': eventId},
    ) as Map<String, dynamic>;
    return data['status'] as String? ?? '';
  }

}


