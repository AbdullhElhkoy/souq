import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../state/cart.dart';
import 'order_screen.dart';

/// Creates the order and pays it, then shows the order as it moves.
class CheckoutScreen extends StatefulWidget {
  const CheckoutScreen({super.key, required this.city});

  final City city;

  @override
  State<CheckoutScreen> createState() => _CheckoutScreenState();
}

class _CheckoutScreenState extends State<CheckoutScreen> {
  final _notes = TextEditingController();
  PaymentMethods _methods = PaymentMethods.fallback;
  late String _method = _methods.defaultMethod;
  bool _placing = false;

  @override
  void initState() {
    super.initState();
    _loadMethods();
  }

  /// The server decides what is payable: online only, unless cash is on.
  Future<void> _loadMethods() async {
    try {
      final methods = await context.read<ApiClient>().paymentMethods();
      if (!mounted || methods.methods.isEmpty) return;
      setState(() {
        _methods = methods;
        if (!methods.methods.contains(_method)) {
          _method = methods.defaultMethod;
        }
      });
    } on ApiException {
      // keep the fallback (card only); the server would refuse anything else
    }
  }

  @override
  void dispose() {
    _notes.dispose();
    super.dispose();
  }

  Future<void> _placeOrder() async {
    final cart = context.read<Cart>();
    final api = context.read<ApiClient>();
    final navigator = Navigator.of(context);
    final messenger = ScaffoldMessenger.of(context);

    setState(() => _placing = true);
    try {
      final order = await api.createOrder(
        cityId: widget.city.id,
        items: cart.apiItems,
        notes: _notes.text.trim(),
      );
      final paid = await api.payOrder(order.id, method: _method);
      cart.clear();
      if (!mounted) return;
      navigator.pushReplacement(
        MaterialPageRoute<void>(
          builder: (_) => OrderScreen(orderId: paid.id, initial: paid),
        ),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _placing = false);
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final cart = context.watch<Cart>();

    return Scaffold(
      appBar: AppBar(title: const Text('تأكيد الطلب')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Column(
              children: [
                for (final entry in cart.byStore.entries) ...[
                  ListTile(
                    title: Text(cart.storeNameOf(entry.key)),
                    subtitle: Text(
                      entry.value
                          .map((line) =>
                              '${line.quantity} × ${line.product.name}')
                          .join('، '),
                    ),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: 16),
          Text('طريقة الدفع', style: Theme.of(context).textTheme.titleMedium),
          Card(
            child: Column(
              children: [
                for (final method in _methods.methods)
                  _MethodTile(
                    label: _methodLabel(method),
                    selected: _method == method,
                    onTap: () => setState(() => _method = method),
                  ),
              ],
            ),
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _notes,
            decoration: const InputDecoration(
              labelText: 'ملاحظات للدليفري (اختياري)',
              border: OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 16),
          Card(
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
          ),
          const SizedBox(height: 8),
          Text(
            'المبلغ النهائي بيتحسب على السيرفر، واللي بيظهر هنا تقديري.',
            style: Theme.of(context).textTheme.bodySmall,
          ),
          const SizedBox(height: 16),
          FilledButton.icon(
            onPressed: _placing || cart.isEmpty ? null : _placeOrder,
            icon: _placing
                ? const SizedBox(
                    height: 18,
                    width: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.check),
            label: Text(_placing ? 'جاري تنفيذ الطلب...' : 'أكد الطلب وادفع'),
          ),
        ],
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


String _methodLabel(String method) {
  switch (method) {
    case 'card':
      return 'بطاقة (أونلاين)';
    case 'wallet':
      return 'محفظة';
    case 'instapay':
      return 'إنستاباي';
    case 'cash':
      return 'كاش عند التسليم';
    default:
      return method;
  }
}

class _MethodTile extends StatelessWidget {
  const _MethodTile({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ListTile(
      onTap: onTap,
      leading: Icon(
        selected ? Icons.radio_button_checked : Icons.radio_button_unchecked,
        color: selected ? Theme.of(context).colorScheme.primary : null,
      ),
      title: Text(label),
    );
  }
}
