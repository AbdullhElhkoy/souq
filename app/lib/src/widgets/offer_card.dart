import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../models/models.dart';
import 'countdown.dart';

/// One trip the platform is offering, with the two minutes it lives for.
///
/// The card owns the deadline: when it passes it says so, drops the buttons and
/// tells the screen, so a rider can never accept something the server has
/// already given to somebody else.
class OfferCard extends StatefulWidget {
  const OfferCard({
    super.key,
    required this.offer,
    this.onAccept,
    this.onDecline,
    this.onExpired,
    this.busy = false,
  });

  final RiderOffer offer;
  final VoidCallback? onAccept;
  final VoidCallback? onDecline;
  final VoidCallback? onExpired;
  final bool busy;

  @override
  State<OfferCard> createState() => _OfferCardState();
}

class _OfferCardState extends State<OfferCard> {
  Timer? _timer;
  bool _toldTheScreen = false;
  late Duration _remaining;

  @override
  void initState() {
    super.initState();
    _remaining = widget.offer.expiresAt.difference(DateTime.now());
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (!mounted) return;
      setState(() {
        _remaining = _remaining - const Duration(seconds: 1);
      });
      if (_remaining <= Duration.zero && !_toldTheScreen) {
        _toldTheScreen = true;
        widget.onExpired?.call();
      }
    });
  }

  bool get _expired => _remaining <= Duration.zero;

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  String get _stores {
    final names = widget.offer.stores.map((s) => s.name).where((n) => n.isNotEmpty);
    if (names.isEmpty) return 'طلب من السوق';
    if (names.length == 1) return names.first;
    return '${names.first} +${names.length - 1}';
  }

  String get _collectFrom {
    final addresses = widget.offer.stores
        .map((s) => s.address)
        .where((a) => a.isNotEmpty)
        .toList();
    return addresses.isEmpty ? '' : addresses.join('، ');
  }

  @override
  Widget build(BuildContext context) {
    final offer = widget.offer;
    final expired = _expired;
    final scheme = Theme.of(context).colorScheme;
    final collectFrom = _collectFrom;

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.local_shipping_outlined, color: scheme.primary),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    _stores,
                    style: Theme.of(context)
                        .textTheme
                        .titleMedium
                        ?.copyWith(fontWeight: FontWeight.bold),
                  ),
                ),
                Text(
                  formatMoney(offer.fee),
                  style: Theme.of(context)
                      .textTheme
                      .titleMedium
                      ?.copyWith(fontWeight: FontWeight.bold),
                ),
              ],
            ),
            if (collectFrom.isNotEmpty) ...[
              const SizedBox(height: 6),
              Row(
                children: [
                  Icon(Icons.storefront, size: 16, color: scheme.onSurfaceVariant),
                  const SizedBox(width: 6),
                  Expanded(child: Text(collectFrom)),
                ],
              ),
            ],
            const SizedBox(height: 6),
            Row(
              children: [
                Icon(Icons.home_outlined, size: 16, color: scheme.onSurfaceVariant),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    offer.buyerAddress.isEmpty
                        ? 'عنوان العميل مش مسجل'
                        : offer.buyerAddress,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Row(
              children: [
                Icon(Icons.shopping_basket_outlined,
                    size: 16, color: scheme.onSurfaceVariant),
                const SizedBox(width: 6),
                Text('${offer.itemsCount} صنف'),
                const Spacer(),
                CountdownText(deadline: offer.expiresAt, remaining: _remaining),
              ],
            ),
            const SizedBox(height: 12),
            if (expired)
              Text(
                'فات الوقت، العرض راح لراكب تاني',
                style: Theme.of(context)
                    .textTheme
                    .bodyMedium
                    ?.copyWith(color: scheme.error),
              )
            else
              Row(
                children: [
                  Expanded(
                    child: FilledButton.icon(
                      onPressed: widget.busy ? null : widget.onAccept,
                      icon: widget.busy
                          ? const SizedBox(
                              height: 18,
                              width: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.check),
                      label: const Text('اقبل الرحلة'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: widget.busy ? null : widget.onDecline,
                      child: const Text('رفض'),
                    ),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}
