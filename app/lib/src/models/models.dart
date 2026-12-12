// The shapes the API returns. Money arrives as strings ("235.00"), so it is
// parsed into a double for display only: every amount the app shows for a real
// order comes from the server, never from local arithmetic.

double _money(dynamic value) {
  if (value == null) return 0;
  if (value is num) return value.toDouble();
  return double.tryParse(value.toString()) ?? 0;
}

String formatMoney(double value) => '${value.toStringAsFixed(2)} ج.م';

class City {
  const City({required this.id, required this.name, required this.slug});

  final int id;
  final String name;
  final String slug;

  factory City.fromJson(Map<String, dynamic> json) => City(
        id: json['id'] as int,
        name: (json['name_ar'] as String?)?.isNotEmpty == true
            ? json['name_ar'] as String
            : json['name'] as String,
        slug: json['slug'] as String,
      );
}

class Store {
  const Store({
    required this.id,
    required this.name,
    required this.cityId,
    required this.isOpen,
    this.cityName = '',
    this.addressText = '',
  });

  final int id;
  final String name;
  final int cityId;
  final bool isOpen;
  final String cityName;
  final String addressText;

  factory Store.fromJson(Map<String, dynamic> json) => Store(
        id: json['id'] as int,
        name: json['name'] as String,
        cityId: json['city'] as int,
        isOpen: json['is_open'] as bool? ?? true,
        cityName: json['city_name'] as String? ?? '',
        addressText: json['address_text'] as String? ?? '',
      );
}

class Product {
  const Product({
    required this.id,
    required this.storeId,
    required this.storeName,
    required this.name,
    required this.price,
    this.unit = '',
    this.isAvailable = true,
  });

  final int id;
  final int storeId;
  final String storeName;
  final String name;
  final double price;
  final String unit;
  final bool isAvailable;

  factory Product.fromJson(Map<String, dynamic> json) => Product(
        id: json['id'] as int,
        storeId: json['store'] as int,
        storeName: json['store_name'] as String? ?? '',
        name: json['name'] as String,
        price: _money(json['price']),
        unit: json['unit'] as String? ?? '',
        isAvailable: json['is_available'] as bool? ?? true,
      );
}

class AppUser {
  const AppUser({
    required this.id,
    required this.phone,
    required this.role,
    this.fullName = '',
  });

  final int id;
  final String phone;
  final String role;
  final String fullName;

  factory AppUser.fromJson(Map<String, dynamic> json) => AppUser(
        id: json['id'] as int,
        phone: json['phone'] as String,
        role: json['role'] as String,
        fullName: json['full_name'] as String? ?? '',
      );

  String get displayName => fullName.isNotEmpty ? fullName : phone;
}

class OrderItem {
  const OrderItem({
    required this.productName,
    required this.quantity,
    required this.lineTotal,
  });

  final String productName;
  final int quantity;
  final double lineTotal;

  factory OrderItem.fromJson(Map<String, dynamic> json) => OrderItem(
        productName: json['product_name'] as String? ?? '',
        quantity: json['quantity'] as int? ?? 0,
        lineTotal: _money(json['line_total']),
      );
}

class SubOrder {
  const SubOrder({
    required this.id,
    required this.storeName,
    required this.status,
    required this.goodsTotal,
    this.orderId = 0,
    this.refundedAmount = 0,
    this.rejectionReason = '',
    this.items = const [],
    this.acceptDeadline,
    this.orderNotes = '',
    this.buyerName = '',
    this.buyerPhone = '',
  });

  final int id;
  final String storeName;
  final String status;
  final double goodsTotal;
  final int orderId;
  final double refundedAmount;
  final String rejectionReason;
  final List<OrderItem> items;

  /// When the store has to answer before the server refunds the slice.
  final DateTime? acceptDeadline;
  final String orderNotes;
  final String buyerName;
  final String buyerPhone;

  factory SubOrder.fromJson(Map<String, dynamic> json) => SubOrder(
        id: json['id'] as int,
        storeName: json['store_name'] as String? ?? '',
        status: json['status'] as String,
        goodsTotal: _money(json['goods_total']),
        refundedAmount: _money(json['refunded_amount']),
        rejectionReason: json['rejection_reason'] as String? ?? '',
        items: (json['items'] as List<dynamic>? ?? const [])
            .map((e) => OrderItem.fromJson(e as Map<String, dynamic>))
            .toList(),
        acceptDeadline: json['accept_deadline'] == null
            ? null
            : DateTime.tryParse(json['accept_deadline'] as String)?.toLocal(),
        orderNotes: json['order_notes'] as String? ?? '',
        buyerName: json['buyer_name'] as String? ?? '',
        buyerPhone: json['buyer_phone'] as String? ?? '',
      );

  bool get isVoid => status == 'rejected' || status == 'refunded';

  /// True while the store still owes an answer.
  bool get awaitsAnswer => status == 'paid';
}

class OrderSplitLine {
  const OrderSplitLine({required this.storeName, required this.amount});

  final String storeName;
  final double amount;

  factory OrderSplitLine.fromJson(Map<String, dynamic> json) => OrderSplitLine(
        storeName: json['store_name'] as String? ?? '',
        amount: _money(json['amount']),
      );
}

class Order {
  const Order({
    required this.id,
    required this.status,
    required this.goodsTotal,
    required this.platformFee,
    required this.deliveryFee,
    required this.total,
    required this.refundedTotal,
    required this.subOrders,
    this.split = const [],
    this.riderTotal = 0,
    this.platformTotal = 0,
  });

  final int id;
  final String status;
  final double goodsTotal;
  final double platformFee;
  final double deliveryFee;
  final double total;
  final double refundedTotal;
  final List<SubOrder> subOrders;
  final List<OrderSplitLine> split;
  final double riderTotal;
  final double platformTotal;

  factory Order.fromJson(Map<String, dynamic> json) {
    final splitJson = json['split'] as Map<String, dynamic>? ?? const {};
    return Order(
      id: json['id'] as int,
      status: json['status'] as String,
      goodsTotal: _money(json['goods_total']),
      platformFee: _money(json['platform_fee']),
      deliveryFee: _money(json['delivery_fee']),
      total: _money(json['total']),
      refundedTotal: _money(json['refunded_total']),
      subOrders: (json['sub_orders'] as List<dynamic>? ?? const [])
          .map((e) => SubOrder.fromJson(e as Map<String, dynamic>))
          .toList(),
      split: (splitJson['stores'] as List<dynamic>? ?? const [])
          .map((e) => OrderSplitLine.fromJson(e as Map<String, dynamic>))
          .toList(),
      riderTotal: _money(splitJson['rider_total']),
      platformTotal: _money(splitJson['platform_total']),
    );
  }
}


/// What the seller home shows: their store and today's numbers.
class SellerDashboard {
  const SellerDashboard({
    required this.store,
    required this.walletBalance,
    required this.ordersToday,
    required this.live,
    required this.awaitingAccept,
    required this.delivered,
    required this.revenue,
    required this.pendingRevenue,
    this.verification,
  });

  final Store? store;
  final Verification? verification;
  final double walletBalance;
  final int ordersToday;
  final int live;
  final int awaitingAccept;
  final int delivered;
  final double revenue;
  final double pendingRevenue;

  factory SellerDashboard.fromJson(Map<String, dynamic> json) {
    final store = json['store'];
    final today = json['today'] as Map<String, dynamic>? ?? const {};
    return SellerDashboard(
      store:
          store == null ? null : Store.fromJson(store as Map<String, dynamic>),
      walletBalance: _money(json['wallet_balance']),
      ordersToday: today['orders'] as int? ?? 0,
      live: today['live'] as int? ?? 0,
      awaitingAccept: today['awaiting_accept'] as int? ?? 0,
      delivered: today['delivered'] as int? ?? 0,
      revenue: _money(today['revenue']),
      pendingRevenue: _money(today['pending_revenue']),
      verification: json['verification'] is Map<String, dynamic>
          ? Verification.fromJson(json['verification'] as Map<String, dynamic>)
          : null,
    );
  }
}

/// One stop a rider collects from.
class RiderStoreStop {
  const RiderStoreStop({
    required this.name,
    this.subOrderId = 0,
    this.address = '',
    this.phone = '',
    this.status = '',
    this.pickedUp = false,
  });

  final String name;
  final int subOrderId;
  final String address;
  final String phone;
  final String status;
  final bool pickedUp;

  /// Still at the shop: the rider has not collected this slice yet.
  bool get isWaiting => !pickedUp;

  factory RiderStoreStop.fromJson(Map<String, dynamic> json) => RiderStoreStop(
        name: json['name'] as String? ?? '',
        subOrderId: json['sub_order_id'] as int? ?? 0,
        address: json['address'] as String? ?? '',
        phone: json['phone'] as String? ?? '',
        status: json['status'] as String? ?? '',
        pickedUp: json['picked_up'] as bool? ?? false,
      );
}

/// A trip as the rider sees it: where to collect, where to drop, the fee.
class RiderDelivery {
  const RiderDelivery({
    required this.id,
    required this.orderId,
    required this.status,
    required this.fee,
    this.itemsCount = 0,
    this.buyerAddress = '',
    this.notes = '',
    this.stores = const [],
    this.pickedUpAt,
    this.deliveredAt,
  });

  final int id;
  final int orderId;
  final String status;
  final double fee;
  final int itemsCount;
  final String buyerAddress;
  final String notes;
  final List<RiderStoreStop> stores;
  final DateTime? pickedUpAt;
  final DateTime? deliveredAt;

  bool get isPickedUp => status == 'picked_up';
  bool get isDelivered => status == 'delivered';

  factory RiderDelivery.fromJson(Map<String, dynamic> json) => RiderDelivery(
        id: json['id'] as int,
        orderId: json['order_id'] as int? ?? 0,
        status: json['status'] as String,
        fee: _money(json['fee']),
        itemsCount: json['items_count'] as int? ?? 0,
        buyerAddress: json['buyer_address'] as String? ?? '',
        notes: json['notes'] as String? ?? '',
        stores: (json['stores'] as List<dynamic>? ?? const [])
            .map((e) => RiderStoreStop.fromJson(e as Map<String, dynamic>))
            .toList(),
        pickedUpAt: json['picked_up_at'] == null
            ? null
            : DateTime.tryParse(json['picked_up_at'] as String)?.toLocal(),
        deliveredAt: json['delivered_at'] == null
            ? null
            : DateTime.tryParse(json['delivered_at'] as String)?.toLocal(),
      );
}

/// What the rider home shows: today's numbers, live trips, recent history.
class RiderDashboard {
  const RiderDashboard({
    required this.walletBalance,
    required this.deliveriesToday,
    required this.earningsToday,
    required this.liveCount,
    required this.live,
    required this.history,
    this.verification,
  });

  final Verification? verification;
  final double walletBalance;
  final int deliveriesToday;
  final double earningsToday;
  final int liveCount;
  final List<RiderDelivery> live;
  final List<RiderDelivery> history;

  factory RiderDashboard.fromJson(Map<String, dynamic> json) {
    final today = json['today'] as Map<String, dynamic>? ?? const {};
    return RiderDashboard(
      walletBalance: _money(json['wallet_balance']),
      deliveriesToday: today['deliveries'] as int? ?? 0,
      earningsToday: _money(today['earnings']),
      liveCount: today['live'] as int? ?? 0,
      live: (json['live'] as List<dynamic>? ?? const [])
          .map((e) => RiderDelivery.fromJson(e as Map<String, dynamic>))
          .toList(),
      history: (json['history'] as List<dynamic>? ?? const [])
          .map((e) => RiderDelivery.fromJson(e as Map<String, dynamic>))
          .toList(),
      verification: json['verification'] is Map<String, dynamic>
          ? Verification.fromJson(json['verification'] as Map<String, dynamic>)
          : null,
    );
  }
}


/// A trip the platform is offering this rider right now.
class RiderOffer {
  const RiderOffer({
    required this.id,
    required this.deliveryId,
    required this.orderId,
    required this.status,
    required this.expiresAt,
    required this.fee,
    this.secondsLeft = 0,
    this.itemsCount = 0,
    this.buyerAddress = '',
    this.notes = '',
    this.stores = const [],
  });

  final int id;
  final int deliveryId;
  final int orderId;
  final String status;
  final DateTime expiresAt;
  final double fee;
  final int secondsLeft;
  final int itemsCount;
  final String buyerAddress;
  final String notes;
  final List<RiderStoreStop> stores;

  /// Open means: still waiting for my answer and not past its deadline.
  bool get isOpen => status == 'offered' && !isExpired;

  bool get isExpired => !expiresAt.isAfter(DateTime.now());

  factory RiderOffer.fromJson(Map<String, dynamic> json) => RiderOffer(
        id: json['id'] as int,
        deliveryId: json['delivery_id'] as int? ?? 0,
        orderId: json['order_id'] as int? ?? 0,
        status: json['status'] as String? ?? 'offered',
        expiresAt: DateTime.tryParse(json['expires_at'] as String? ?? '')
                ?.toLocal() ??
            DateTime.now(),
        fee: _money(json['fee']),
        secondsLeft: json['seconds_left'] as int? ?? 0,
        itemsCount: json['items_count'] as int? ?? 0,
        buyerAddress: json['buyer_address'] as String? ?? '',
        notes: json['notes'] as String? ?? '',
        stores: (json['stores'] as List<dynamic>? ?? const [])
            .map((e) => RiderStoreStop.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
}

/// What `/rider/offers/` answers: my switch, the open offers, what I answered.
class RiderOffers {
  const RiderOffers({
    required this.isAvailable,
    required this.offers,
    this.answered = const [],
  });

  final bool isAvailable;
  final List<RiderOffer> offers;
  final List<RiderOffer> answered;

  factory RiderOffers.fromJson(Map<String, dynamic> json) => RiderOffers(
        isAvailable: json['is_available'] as bool? ?? false,
        offers: (json['offers'] as List<dynamic>? ?? const [])
            .map((e) => RiderOffer.fromJson(e as Map<String, dynamic>))
            .toList(),
        answered: (json['answered'] as List<dynamic>? ?? const [])
            .map((e) => RiderOffer.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
}

/// What the server accepts at checkout. Online only by default; cash appears
/// here only if the platform switched it on for a pilot.
class PaymentMethods {
  const PaymentMethods({required this.methods, required this.defaultMethod});

  final List<String> methods;
  final String defaultMethod;

  static const PaymentMethods fallback =
      PaymentMethods(methods: ['card'], defaultMethod: 'card');

  factory PaymentMethods.fromJson(Map<String, dynamic> json) => PaymentMethods(
        methods: (json['methods'] as List<dynamic>? ?? const ['card'])
            .map((e) => e.toString())
            .toList(),
        defaultMethod: json['default'] as String? ?? 'card',
      );
}


/// One thing the platform checked before saying yes. No document here: the
/// reference the admin wrote down, the dates, and whether it is running out.
class VerificationCheckState {
  const VerificationCheckState({
    required this.kind,
    required this.label,
    required this.present,
    this.reference = '',
    this.checkedAt,
    this.expiresAt,
    this.expired = false,
    this.daysLeft,
    this.expiringSoon = false,
  });

  final String kind;
  final String label;
  final bool present;
  final String reference;
  final DateTime? checkedAt;
  final DateTime? expiresAt;
  final bool expired;
  final int? daysLeft;
  final bool expiringSoon;

  factory VerificationCheckState.fromJson(Map<String, dynamic> json) {
    DateTime? parse(dynamic value) =>
        value == null ? null : DateTime.tryParse('$value');
    return VerificationCheckState(
      kind: json['kind'] as String? ?? '',
      label: json['label'] as String? ?? '',
      present: json['present'] as bool? ?? false,
      reference: json['reference'] as String? ?? '',
      checkedAt: parse(json['checked_at']),
      expiresAt: parse(json['expires_at']),
      expired: json['expired'] as bool? ?? false,
      daysLeft: json['days_left'] as int?,
      expiringSoon: json['expiring_soon'] as bool? ?? false,
    );
  }
}

/// The paper the account has on file. The app never gets a link to it: there is
/// no public URL, and only the platform team can open the file.
class VerificationDocument {
  const VerificationDocument({
    required this.kind,
    required this.kindLabel,
    required this.originalName,
    required this.review,
    required this.hasFile,
    this.reviewNote = '',
    this.uploadedAt,
    this.purgedAt,
  });

  final String kind;
  final String kindLabel;
  final String originalName;
  final String review; // pending / accepted / rejected
  final bool hasFile;
  final String reviewNote;
  final DateTime? uploadedAt;
  final DateTime? purgedAt;

  factory VerificationDocument.fromJson(Map<String, dynamic> json) {
    DateTime? parse(dynamic value) =>
        value == null ? null : DateTime.tryParse('$value');
    return VerificationDocument(
      kind: json['kind'] as String? ?? '',
      kindLabel: json['kind_label'] as String? ?? '',
      originalName: json['original_name'] as String? ?? '',
      review: json['review'] as String? ?? 'pending',
      hasFile: json['has_file'] as bool? ?? false,
      reviewNote: json['review_note'] as String? ?? '',
      uploadedAt: parse(json['uploaded_at']),
      purgedAt: parse(json['purged_at']),
    );
  }
}

/// What a seller or a rider is told about their own review.
class Verification {
  const Verification({
    required this.role,
    required this.status,
    required this.reason,
    required this.checks,
    required this.missing,
    required this.expiring,
    this.document,
  });

  final String role;
  final String status; // pending / verified / rejected
  final String reason;
  final List<VerificationCheckState> checks;
  final List<String> missing;
  final List<VerificationCheckState> expiring;
  final VerificationDocument? document;

  bool get isVerified => status == 'verified';

  String get statusLabel => switch (status) {
        'verified' => 'مفعّل',
        'rejected' => 'مرفوض',
        _ => 'تحت المراجعة',
      };

  /// The checks still missing, as the short Arabic names the card shows.
  List<String> get missingLabels => checks
      .where((check) => !check.present)
      .map((check) => check.label)
      .toList();

  factory Verification.fromJson(Map<String, dynamic> json) {
    final checks = (json['checks'] as List<dynamic>? ?? const [])
        .map((e) => VerificationCheckState.fromJson(e as Map<String, dynamic>))
        .toList();
    final expiring = (json['expiring'] as List<dynamic>? ?? const [])
        .map((e) => VerificationCheckState.fromJson(e as Map<String, dynamic>))
        .toList();
    final document = json['document'];
    return Verification(
      role: json['role'] as String? ?? '',
      status: json['status'] as String? ?? 'pending',
      reason: json['reason'] as String? ?? '',
      checks: checks,
      missing: (json['missing'] as List<dynamic>? ?? const [])
          .map((e) => '$e')
          .toList(),
      expiring: expiring,
      document: document is Map<String, dynamic>
          ? VerificationDocument.fromJson(document)
          : null,
    );
  }
}

/// A page of rules the app shows. Sellers and riders accept theirs.
class Policy {
  const Policy({
    required this.slug,
    required this.titleAr,
    required this.audience,
    required this.version,
    required this.requiresAcceptance,
    this.bodyAr = '',
    this.accepted = false,
    this.acceptedAt,
    this.isDraft = true,
  });

  final String slug;
  final String titleAr;
  final String audience;
  final int version;
  final bool requiresAcceptance;
  final String bodyAr;
  final bool accepted;
  final DateTime? acceptedAt;
  final bool isDraft;

  factory Policy.fromJson(Map<String, dynamic> json) {
    final acceptedAt = json['accepted_at'];
    return Policy(
      slug: json['slug'] as String? ?? '',
      titleAr: json['title_ar'] as String? ?? '',
      audience: json['audience'] as String? ?? 'all',
      version: json['version'] as int? ?? 1,
      requiresAcceptance: json['requires_acceptance'] as bool? ?? false,
      bodyAr: json['body_ar'] as String? ?? '',
      accepted: json['accepted'] as bool? ?? false,
      isDraft: json['is_draft'] as bool? ?? true,
      acceptedAt:
          acceptedAt == null ? null : DateTime.tryParse('$acceptedAt'),
    );
  }
}

/// Why a report can be filed. The strings are what the API stores.
class ReportReason {
  const ReportReason(this.value, this.label);

  final String value;
  final String label;

  static const List<ReportReason> all = [
    ReportReason('prohibited_item', 'منتج ممنوع'),
    ReportReason('counterfeit', 'منتج مقلد'),
    ReportReason('scam', 'نصب أو احتيال'),
    ReportReason('offensive', 'محتوى غير لائق'),
    ReportReason('expired', 'منتهي الصلاحية أو غير آمن'),
    ReportReason('other', 'حاجة تانية'),
  ];
}

/// Who is bringing the order. The number only comes from the API while the
/// order is live; after delivery the card keeps the name and the plate.
class RiderCard {
  const RiderCard({
    required this.id,
    required this.name,
    required this.vehicle,
    required this.vehiclePlate,
    required this.isLive,
    this.photoUrl,
    this.phone,
  });

  final int id;
  final String name;
  final String vehicle;
  final String vehiclePlate;
  final bool isLive;
  final String? photoUrl;
  final String? phone;

  bool get canCall => phone != null && phone!.isNotEmpty;

  factory RiderCard.fromJson(Map<String, dynamic> json) => RiderCard(
        id: json['id'] as int? ?? 0,
        name: json['name'] as String? ?? '',
        vehicle: json['vehicle'] as String? ?? '',
        vehiclePlate: json['vehicle_plate'] as String? ?? '',
        isLive: json['is_live'] as bool? ?? false,
        photoUrl: json['photo_url'] as String?,
        phone: json['phone'] as String?,
      );
}

/// The rider's own profile, with what is still missing before review.
class RiderProfile {
  const RiderProfile({
    required this.fullName,
    required this.phone,
    required this.vehicle,
    required this.vehiclePlate,
    required this.status,
    required this.missing,
    this.photoUrl,
  });

  final String fullName;
  final String phone;
  final String vehicle;
  final String vehiclePlate;
  final String status;
  final List<String> missing;
  final String? photoUrl;

  factory RiderProfile.fromJson(Map<String, dynamic> json) => RiderProfile(
        fullName: json['full_name'] as String? ?? '',
        phone: json['phone'] as String? ?? '',
        vehicle: json['vehicle'] as String? ?? '',
        vehiclePlate: json['vehicle_plate'] as String? ?? '',
        status: json['verification_status'] as String? ?? 'pending',
        missing: (json['missing'] as List<dynamic>? ?? const [])
            .map((e) => '$e')
            .toList(),
        photoUrl: json['photo_url'] as String?,
      );
}

/// One payment attempt with the server's gateway.
class PaymentIntent {
  const PaymentIntent({
    required this.provider,
    required this.reference,
    required this.checkoutUrl,
    required this.amount,
  });

  final String provider;
  final String reference;
  final String checkoutUrl;
  final double amount;

  /// The fake gateway has no page to visit: its checkout URL is a path on our
  /// own API, so the app simulates the callback instead of opening a browser.
  bool get isFake => provider == 'fake';

  factory PaymentIntent.fromJson(Map<String, dynamic> json) => PaymentIntent(
        provider: json['provider'] as String? ?? '',
        reference: json['reference'] as String? ?? '',
        checkoutUrl: json['checkout_url'] as String? ?? '',
        amount: _money(json['amount']),
      );
}
