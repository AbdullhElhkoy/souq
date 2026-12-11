import 'package:flutter/foundation.dart';

import '../api/api_config.dart';
import '../models/models.dart';

class CartLine {
  CartLine({required this.product, this.quantity = 1});

  final Product product;
  int quantity;

  double get lineTotal => product.price * quantity;
}

/// The buyer's cart: up to 3 stores, one line per product.
///
/// Totals here are what the buyer sees while shopping. The server recalculates
/// them when the order is created, and its numbers are the ones that count.
class Cart extends ChangeNotifier {
  final Map<int, CartLine> _lines = {};

  List<CartLine> get lines => List.unmodifiable(_lines.values);

  bool get isEmpty => _lines.isEmpty;

  int get itemCount =>
      _lines.values.fold<int>(0, (sum, line) => sum + line.quantity);

  Set<int> get storeIds =>
      _lines.values.map((line) => line.product.storeId).toSet();

  int get storeCount => storeIds.length;

  double get goodsTotal =>
      _lines.values.fold<double>(0, (sum, line) => sum + line.lineTotal);

  double get platformFee => ApiConfig.platformFee;

  double get deliveryFee => ApiConfig.deliveryFee;

  double get total => goodsTotal + platformFee + deliveryFee;

  /// Lines grouped by store, in the order the stores were first added.
  Map<int, List<CartLine>> get byStore {
    final grouped = <int, List<CartLine>>{};
    for (final line in _lines.values) {
      grouped.putIfAbsent(line.product.storeId, () => []).add(line);
    }
    return grouped;
  }

  String storeNameOf(int storeId) {
    for (final line in _lines.values) {
      if (line.product.storeId == storeId) return line.product.storeName;
    }
    return '';
  }

  /// Returns null when the product went in, or the reason it did not.
  String? add(Product product) {
    final existing = _lines[product.id];
    if (existing != null) {
      existing.quantity += 1;
      notifyListeners();
      return null;
    }
    if (!storeIds.contains(product.storeId) &&
        storeIds.length >= ApiConfig.maxStoresPerCart) {
      return 'السلة بتاخد ${ApiConfig.maxStoresPerCart} محلات كحد أقصى. '
          'اقفل الطلب ده الأول أو شيل محل من السلة.';
    }
    _lines[product.id] = CartLine(product: product);
    notifyListeners();
    return null;
  }

  void increase(int productId) {
    final line = _lines[productId];
    if (line == null) return;
    line.quantity += 1;
    notifyListeners();
  }

  void decrease(int productId) {
    final line = _lines[productId];
    if (line == null) return;
    if (line.quantity <= 1) {
      _lines.remove(productId);
    } else {
      line.quantity -= 1;
    }
    notifyListeners();
  }

  void remove(int productId) {
    _lines.remove(productId);
    notifyListeners();
  }

  void clear() {
    _lines.clear();
    notifyListeners();
  }

  /// The `items` array the order endpoint expects.
  List<Map<String, int>> get apiItems => _lines.values
      .map((line) => {'product': line.product.id, 'quantity': line.quantity})
      .toList();
}
