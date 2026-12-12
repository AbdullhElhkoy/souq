import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../widgets/error_retry.dart';

/// One trip: where to collect, where to drop, and the two buttons that move it.
class RiderDeliveryScreen extends StatefulWidget {
  const RiderDeliveryScreen({
    super.key,
    required this.deliveryId,
    this.initial,
  });

  final int deliveryId;
  final RiderDelivery? initial;

  @override
  State<RiderDeliveryScreen> createState() => _RiderDeliveryScreenState();
}

class _RiderDeliveryScreenState extends State<RiderDeliveryScreen> {
  RiderDelivery? _trip;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _trip = widget.initial;
    _load();
  }

  Future<void> _load() async {
    try {
      final trip = await context.read<ApiClient>().delivery(widget.deliveryId);
      if (!mounted) return;
      setState(() {
        _trip = trip;
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.message);
    }
  }

  Future<void> _pickUp({int? subOrderId}) async {
    if (_busy) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busy = true);
    try {
      final trip = await context
          .read<ApiClient>()
          .pickupDelivery(widget.deliveryId, subOrderId: subOrderId);
      if (!mounted) return;
      setState(() => _trip = trip);
      final waiting = trip.stores.where((s) => s.isWaiting).length;
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            waiting == 0
                ? 'تمام، الطلب كله معاك. ودّيه للعميل.'
                : 'سجلنا الاستلام. لسه في $waiting محل.',
          ),
        ),
      );
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _deliver() async {
    if (_busy) return;
    final messenger = ScaffoldMessenger.of(context);
    final navigator = Navigator.of(context);
    setState(() => _busy = true);
    try {
      final done =
          await context.read<ApiClient>().deliverDelivery(widget.deliveryId);
      if (!mounted) return;
      setState(() => _trip = done);
      messenger.showSnackBar(
        SnackBar(
          content: Text('اتسلم. ${formatMoney(done.fee)} نزلوا في محفظتك.'),
        ),
      );
      navigator.pop();
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final trip = _trip;
    final waiting = trip == null
        ? 0
        : trip.stores.where((s) => s.isWaiting).length;

    return Scaffold(
      appBar: AppBar(
        title: Text(trip == null ? 'الرحلة' : 'طلب #${trip.orderId}'),
        actions: [
          IconButton(
            tooltip: 'تحديث',
            onPressed: _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: trip == null
          ? (_error == null
              ? const Center(child: CircularProgressIndicator())
              : ErrorRetry(message: _error!, onRetry: _load))
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'أجرك على الرحلة',
                              style: Theme.of(context).textTheme.labelMedium,
                            ),
                            const SizedBox(height: 4),
                            Text(
                              formatMoney(trip.fee),
                              style: Theme.of(context)
                                  .textTheme
                                  .headlineSmall
                                  ?.copyWith(fontWeight: FontWeight.bold),
                            ),
                          ],
                        ),
                        Icon(
                          Icons.payments_outlined,
                          color: Theme.of(context).colorScheme.primary,
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 16),
                Text('استلم من', style: Theme.of(context).textTheme.titleMedium),
                const SizedBox(height: 8),
                for (final store in trip.stores)
                  Card(
                    child: ListTile(
                      leading: Icon(
                        store.pickedUp ? Icons.check_circle : Icons.storefront,
                        color: store.pickedUp
                            ? Theme.of(context).colorScheme.primary
                            : null,
                      ),
                      title: Text(store.name),
                      subtitle: Text(
                        store.address.isEmpty ? 'العنوان مش مسجل' : store.address,
                      ),
                      trailing: store.pickedUp
                          ? const Text('استلمته')
                          : (trip.isDelivered
                              ? null
                              : TextButton(
                                  onPressed: _busy || store.subOrderId == 0
                                      ? null
                                      : () =>
                                          _pickUp(subOrderId: store.subOrderId),
                                  child: const Text('استلمت'),
                                )),
                    ),
                  ),
                const SizedBox(height: 16),
                Text('سلّم لـ', style: Theme.of(context).textTheme.titleMedium),
                const SizedBox(height: 8),
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.home_outlined),
                    title: Text(
                      trip.buyerAddress.isEmpty
                          ? 'العنوان مش مسجل'
                          : trip.buyerAddress,
                    ),
                    subtitle: Text('${trip.itemsCount} صنف'),
                  ),
                ),
                if (trip.notes.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Card(
                    child: ListTile(
                      leading: const Icon(Icons.sticky_note_2_outlined),
                      title: const Text('ملاحظة العميل'),
                      subtitle: Text(trip.notes),
                    ),
                  ),
                ],
                const SizedBox(height: 24),
                if (trip.isDelivered)
                  const Card(
                    child: Padding(
                      padding: EdgeInsets.all(16),
                      child: Text('الرحلة دي اتسلمت خلاص'),
                    ),
                  )
                else if (waiting == 0)
                  FilledButton.icon(
                    onPressed: _busy ? null : _deliver,
                    icon: _busy
                        ? const SizedBox(
                            height: 18,
                            width: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.check),
                    label: const Text('اتسلّم للعميل'),
                  )
                else ...[
                  FilledButton.icon(
                    onPressed: _busy ? null : () => _pickUp(),
                    icon: _busy
                        ? const SizedBox(
                            height: 18,
                            width: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.inventory_2_outlined),
                    label: Text(
                      waiting == trip.stores.length
                          ? 'استلمت من المحل'
                          : 'استلمت الباقي',
                    ),
                  ),
                  if (trip.stores.length > waiting) ...[
                    const SizedBox(height: 8),
                    Text(
                      'لسه في $waiting محل ما استلمتش منه. التسليم بيقفل لما كل حاجة تبقى معاك.',
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                  ],
                ],
              ],
            ),
    );
  }
}
