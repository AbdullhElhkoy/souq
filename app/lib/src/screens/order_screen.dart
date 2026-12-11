import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../widgets/rider_card.dart';
import '../widgets/status_chip.dart';

/// The order, with each store's slice and its state. Refreshes itself every
/// five seconds so the buyer can watch a store accept, the rider pick up, and
/// the order close without touching anything.
class OrderScreen extends StatefulWidget {
  const OrderScreen({super.key, required this.orderId, this.initial});

  final int orderId;
  final Order? initial;

  @override
  State<OrderScreen> createState() => _OrderScreenState();
}

class _OrderScreenState extends State<OrderScreen> {
  Order? _order;
  RiderCard? _rider;
  String? _error;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _order = widget.initial;
    _refresh(quiet: true);
    _timer = Timer.periodic(
      const Duration(seconds: 5),
      (_) => _refresh(quiet: true),
    );
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _refresh({bool quiet = false}) async {
    final api = context.read<ApiClient>();
    try {
      final order = await api.order(widget.orderId);
      // the rider card: the server answers the people on the order, and stops
      // sharing the number once it is delivered
      final rider = await api.orderRider(widget.orderId);
      if (!mounted) return;
      setState(() {
        _order = order;
        _rider = rider;
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted || quiet) return;
      setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final order = _order;

    return Scaffold(
      appBar: AppBar(
        title: Text(order == null ? 'الطلب' : 'طلب رقم ${order.id}'),
        actions: [
          IconButton(
            tooltip: 'تحديث',
            onPressed: () => _refresh(),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: order == null
          ? Center(
              child: _error == null
                  ? const CircularProgressIndicator()
                  : Text(_error!),
            )
          : RefreshIndicator(
              onRefresh: () => _refresh(),
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'حالة الطلب',
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                      ),
                      StatusChip(status: order.status),
                    ],
                  ),
                  if (_rider != null) ...[
                    const SizedBox(height: 12),
                    RiderCardView(rider: _rider!),
                  ],
                  const SizedBox(height: 16),
                  for (final sub in order.subOrders) _SubOrderCard(sub: sub),
                  const SizedBox(height: 8),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        children: [
                          _row(context, 'قيمة الطلبات', order.goodsTotal),
                          _row(context, 'رسوم التطبيق', order.platformFee),
                          _row(context, 'التوصيل', order.deliveryFee),
                          if (order.refundedTotal > 0)
                            _row(context, 'اترجعت', -order.refundedTotal),
                          const Divider(height: 24),
                          _row(context, 'الإجمالي', order.total, bold: true),
                        ],
                      ),
                    ),
                  ),
                  if (order.split.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Text(
                      'الفلوس بتروح فين',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 8),
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Column(
                          children: [
                            for (final line in order.split)
                              _row(context, line.storeName, line.amount),
                            _row(context, 'الدليفري', order.riderTotal),
                            _row(context, 'التطبيق', order.platformTotal),
                          ],
                        ),
                      ),
                    ),
                  ],
                  const SizedBox(height: 16),
                  Text(
                    'الحالة بتتحدث لوحدها كل ٥ ثواني.',
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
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
          Flexible(child: Text(label, style: style)),
          Text(formatMoney(amount), style: style),
        ],
      ),
    );
  }
}

class _SubOrderCard extends StatelessWidget {
  const _SubOrderCard({required this.sub});

  final SubOrder sub;

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    sub.storeName,
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                StatusChip(status: sub.status),
              ],
            ),
            const SizedBox(height: 8),
            for (final item in sub.items)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Flexible(
                      child: Text('${item.quantity} × ${item.productName}'),
                    ),
                    Text(formatMoney(item.lineTotal)),
                  ],
                ),
              ),
            const SizedBox(height: 8),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  sub.isVoid ? 'الجزء ده ملغي' : 'إجمالي المحل',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                Text(formatMoney(sub.goodsTotal)),
              ],
            ),
            if (sub.rejectionReason.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  sub.rejectionReason,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
