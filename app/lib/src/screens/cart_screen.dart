import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_config.dart';
import '../models/models.dart';
import '../state/cart.dart';
import 'checkout_screen.dart';

/// The cart, grouped by store, with the fee breakdown the buyer pays.
class CartScreen extends StatelessWidget {
  const CartScreen({super.key, required this.city});

  final City city;

  @override
  Widget build(BuildContext context) {
    final cart = context.watch<Cart>();

    return Scaffold(
      appBar: AppBar(
        title: const Text('السلة'),
        actions: [
          if (!cart.isEmpty)
            IconButton(
              tooltip: 'فضّي السلة',
              onPressed: cart.clear,
              icon: const Icon(Icons.delete_outline),
            ),
        ],
      ),
      body: cart.isEmpty
          ? const Center(child: Text('السلة فاضية'))
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                for (final entry in cart.byStore.entries) ...[
                  Text(
                    cart.storeNameOf(entry.key),
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  Card(
                    child: Column(
                      children: [
                        for (final line in entry.value)
                          _LineRow(line: line, cart: cart),
                      ],
                    ),
                  ),
                  const SizedBox(height: 16),
                ],
                _Totals(cart: cart),
                const SizedBox(height: 16),
                FilledButton.icon(
                  onPressed: () => Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => CheckoutScreen(city: city),
                    ),
                  ),
                  icon: const Icon(Icons.arrow_forward),
                  label: const Text('إتمام الطلب'),
                ),
                const SizedBox(height: 8),
                Text(
                  'السلة بتاخد ${ApiConfig.maxStoresPerCart} محلات كحد أقصى. '
                  'لو زودت محل رابع، التطبيق هيمنعك.',
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
            ),
    );
  }
}

class _LineRow extends StatelessWidget {
  const _LineRow({required this.line, required this.cart});

  final CartLine line;
  final Cart cart;

  @override
  Widget build(BuildContext context) {
    return ListTile(
      title: Text(line.product.name),
      subtitle: Text(formatMoney(line.lineTotal)),
      trailing: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          IconButton(
            onPressed: () => cart.decrease(line.product.id),
            icon: const Icon(Icons.remove_circle_outline),
          ),
          Text('${line.quantity}'),
          IconButton(
            onPressed: () => cart.increase(line.product.id),
            icon: const Icon(Icons.add_circle_outline),
          ),
        ],
      ),
    );
  }
}

class _Totals extends StatelessWidget {
  const _Totals({required this.cart});

  final Cart cart;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            _row(context, 'قيمة الطلبات', cart.goodsTotal),
            _row(context, 'رسوم التطبيق', cart.platformFee),
            _row(context, 'التوصيل', cart.deliveryFee),
            const Divider(height: 24),
            _row(context, 'الإجمالي', cart.total, bold: true),
          ],
        ),
      ),
    );
  }

  Widget _row(BuildContext context, String label, double amount,
      {bool bold = false}) {
    final style = bold
        ? Theme.of(context)
            .textTheme
            .titleMedium
            ?.copyWith(fontWeight: FontWeight.bold)
        : Theme.of(context).textTheme.bodyMedium;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: style),
          Text(formatMoney(amount), style: style),
        ],
      ),
    );
  }
}
