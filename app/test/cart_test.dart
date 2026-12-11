import 'package:flutter_test/flutter_test.dart';
import 'package:souq_app/src/models/models.dart';
import 'package:souq_app/src/state/cart.dart';

Product product(int id, int storeId, double price, {String? storeName}) {
  return Product(
    id: id,
    storeId: storeId,
    storeName: storeName ?? 'store $storeId',
    name: 'product $id',
    price: price,
  );
}

void main() {
  group('cart pricing', () {
    test('goods + 5 platform fee + 30 delivery', () {
      final cart = Cart()
        ..add(product(1, 10, 25))
        ..add(product(1, 10, 25)) // same product twice -> quantity 2
        ..add(product(2, 20, 30));

      expect(cart.goodsTotal, 80); // 2 * 25 + 30
      expect(cart.platformFee, 5);
      expect(cart.deliveryFee, 30);
      expect(cart.total, 115);
      expect(cart.itemCount, 3);
      expect(cart.storeCount, 2);
    });

    test('fees are per order, not per store', () {
      final cart = Cart()
        ..add(product(1, 1, 10))
        ..add(product(2, 2, 10))
        ..add(product(3, 3, 10));

      expect(cart.storeCount, 3);
      expect(cart.goodsTotal, 30);
      expect(cart.total, 65); // not 30 + 15 + 90
    });

    test('decreasing to zero removes the line', () {
      final cart = Cart()..add(product(1, 1, 10));
      cart.decrease(1);
      expect(cart.isEmpty, isTrue);
      expect(cart.goodsTotal, 0);
    });

    test('apiItems is what the order endpoint expects', () {
      final cart = Cart()
        ..add(product(7, 1, 12))
        ..add(product(7, 1, 12))
        ..add(product(9, 2, 3));

      expect(cart.apiItems, [
        {'product': 7, 'quantity': 2},
        {'product': 9, 'quantity': 1},
      ]);
    });
  });

  group('the three-store limit', () {
    test('a fourth store is refused with a message', () {
      final cart = Cart()
        ..add(product(1, 1, 10))
        ..add(product(2, 2, 10))
        ..add(product(3, 3, 10));

      final refusal = cart.add(product(4, 4, 10, storeName: 'store 4'));

      expect(refusal, isNotNull);
      expect(refusal, contains('3'));
      expect(cart.storeCount, 3);
      expect(cart.itemCount, 3);
    });

    test('more items from a store already in the cart are always allowed', () {
      final cart = Cart()
        ..add(product(1, 1, 10))
        ..add(product(2, 2, 10))
        ..add(product(3, 3, 10));

      expect(cart.add(product(4, 1, 10)), isNull);
      expect(cart.storeCount, 3);
      expect(cart.itemCount, 4);
    });

    test('removing a store frees a slot', () {
      final cart = Cart()
        ..add(product(1, 1, 10))
        ..add(product(2, 2, 10))
        ..add(product(3, 3, 10));
      expect(cart.add(product(4, 4, 10)), isNotNull);

      cart.remove(3);
      expect(cart.add(product(4, 4, 10)), isNull);
      expect(cart.storeCount, 3);
    });
  });
}
