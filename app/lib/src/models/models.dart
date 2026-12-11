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
  });

  final Store? store;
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
    );
  }
}

/// One stop a rider collects from.
class RiderStoreStop {
  const RiderStoreStop({
    required this.name,
    this.address = '',
    this.phone = '',
  });

  final String name;
  final String address;
  final String phone;

  factory RiderStoreStop.fromJson(Map<String, dynamic> json) => RiderStoreStop(
        name: json['name'] as String? ?? '',
        address: json['address'] as String? ?? '',
        phone: json['phone'] as String? ?? '',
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
  });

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
    );
  }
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
