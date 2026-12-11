import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../widgets/countdown.dart';
import '../widgets/error_retry.dart';
import '../widgets/status_chip.dart';
import '../widgets/rider_card.dart';

/// The store's own slices of buyers' orders, with accept and reject.
class SellerOrdersScreen extends StatefulWidget {
  const SellerOrdersScreen({super.key});

  @override
  State<SellerOrdersScreen> createState() => _SellerOrdersScreenState();
}

class _SellerOrdersScreenState extends State<SellerOrdersScreen> {
  List<SubOrder>? _orders;
  final Map<int, RiderCard> _riders = {};
  String? _error;
  int? _working;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    _load();
    // the list carries a countdown and the server expires a slice by itself,
    // so keep the states fresh
    _poll =
        Timer.periodic(const Duration(seconds: 10), (_) => _load(quiet: true));
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<void> _load({bool quiet = false}) async {
    final api = context.read<ApiClient>();
    try {
      final orders = await api.subOrders();
      // the rider card for the slices that are on their way
      final live = orders.where((sub) => sub.status == 'with_driver').toList();
      for (final sub in live) {
        if (_riders.containsKey(sub.orderId)) continue;
        final rider = await api.orderRider(sub.orderId);
        if (rider != null) _riders[sub.orderId] = rider;
      }
      if (!mounted) return;
      setState(() {
        _orders = orders;
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted || quiet) return;
      setState(() => _error = e.message);
    }
  }

  Future<void> _accept(SubOrder sub) async {
    if (_working != null) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _working = sub.id);
    try {
      await context.read<ApiClient>().acceptSubOrder(sub.id);
      await _load(quiet: true);
      messenger.showSnackBar(
        const SnackBar(content: Text('قبلت الطلب. علّمه جاهز لما تجهزه.')),
      );
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _working = null);
    }
  }

  Future<void> _reject(SubOrder sub) async {
    if (_working != null) return;
    final reason = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('رفض الطلب'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('الجزء ده هيرجع فلوسه للعميل، وباقي الطلب هيكمل عادي.'),
            const SizedBox(height: 12),
            TextField(
              controller: reason,
              decoration: const InputDecoration(
                labelText: 'السبب (اختياري)',
                border: OutlineInputBorder(),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('إلغاء'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('رفض الطلب'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;

    final messenger = ScaffoldMessenger.of(context);
    setState(() => _working = sub.id);
    try {
      await context
          .read<ApiClient>()
          .rejectSubOrder(sub.id, reason: reason.text.trim());
      await _load(quiet: true);
      messenger.showSnackBar(
        const SnackBar(content: Text('الطلب اترفض ورجع فلوسه للعميل')),
      );
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _working = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final orders = _orders;

    return Scaffold(
      appBar: AppBar(
        title: const Text('طلبات المحل'),
        actions: [
          IconButton(
            tooltip: 'تحديث',
            onPressed: _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: orders == null
          ? (_error == null
              ? const Center(child: CircularProgressIndicator())
              : ErrorRetry(message: _error!, onRetry: _load))
          : orders.isEmpty
              ? const Center(child: Text('مفيش طلبات لسه'))
              : RefreshIndicator(
                  onRefresh: _load,
                  child: ListView.builder(
                    padding: const EdgeInsets.all(16),
                    itemCount: orders.length,
                    itemBuilder: (context, index) {
                      final sub = orders[index];
                      return _OrderCard(
                        rider: _riders[sub.orderId],
                        sub: sub,
                        busy: _working == sub.id,
                        onAccept: () => _accept(sub),
                        onReject: () => _reject(sub),
                      );
                    },
                  ),
                ),
    );
  }
}

class _OrderCard extends StatelessWidget {
  const _OrderCard({
    required this.sub,
    required this.busy,
    required this.onAccept,
    required this.onReject,
    this.rider,
  });

  final SubOrder sub;
  final RiderCard? rider;
  final bool busy;
  final VoidCallback onAccept;
  final VoidCallback onReject;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;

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
                    'طلب #${sub.id}',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                StatusChip(status: sub.status),
              ],
            ),
            if (sub.buyerName.isNotEmpty || sub.buyerPhone.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  'العميل: ${sub.buyerName.isNotEmpty ? sub.buyerName : sub.buyerPhone}',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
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
            if (rider != null) ...[
              const SizedBox(height: 8),
              RiderCardView(rider: rider!),
            ],
            if (sub.orderNotes.isNotEmpty)
              Container(
                margin: const EdgeInsets.only(top: 8),
                padding: const EdgeInsets.all(10),
                width: double.infinity,
                decoration: BoxDecoration(
                  color: scheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text('ملاحظة العميل: ${sub.orderNotes}'),
              ),
            const SizedBox(height: 8),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  'إجمالي المحل ${formatMoney(sub.goodsTotal)}',
                  style: Theme.of(context).textTheme.bodyMedium,
                ),
                if (sub.awaitsAnswer && sub.acceptDeadline != null)
                  CountdownText(deadline: sub.acceptDeadline!),
              ],
            ),
            if (sub.awaitsAnswer) ...[
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: FilledButton(
                      onPressed: busy ? null : onAccept,
                      child: busy
                          ? const SizedBox(
                              height: 18,
                              width: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Text('قبول'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: busy ? null : onReject,
                      child: const Text('رفض'),
                    ),
                  ),
                ],
              ),
            ],
            if (sub.rejectionReason.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  sub.rejectionReason,
                  style: TextStyle(color: scheme.error),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
