import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../state/session.dart';
import '../widgets/error_retry.dart';
import '../widgets/verification_card.dart';
import 'policies_screen.dart';
import 'rider_delivery_screen.dart';
import 'rider_profile_screen.dart';

/// The rider's landing screen: the trips they are on right now, what they made
/// today, and the trips they finished.
class RiderHomeScreen extends StatefulWidget {
  const RiderHomeScreen({super.key});

  @override
  State<RiderHomeScreen> createState() => _RiderHomeScreenState();
}

class _RiderHomeScreenState extends State<RiderHomeScreen> {
  RiderDashboard? _dashboard;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final dashboard = await context.read<ApiClient>().riderDashboard();
      if (!mounted) return;
      setState(() {
        _dashboard = dashboard;
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.message);
    }
  }

  Future<void> _open(RiderDelivery trip) async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => RiderDeliveryScreen(deliveryId: trip.id, initial: trip),
      ),
    );
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final session = context.watch<Session>();
    final dashboard = _dashboard;

    return Scaffold(
      appBar: AppBar(
        title: const Text('شغل الدليفري'),
        actions: [
          IconButton(
            tooltip: 'خروج',
            onPressed: session.signOut,
            icon: const Icon(Icons.logout),
          ),
        ],
      ),
      body: dashboard == null
          ? (_error == null
              ? const Center(child: CircularProgressIndicator())
              : ErrorRetry(message: _error!, onRetry: _load))
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      _Stat(
                        label: 'طلبات النهاردة',
                        value: '${dashboard.deliveriesToday}',
                      ),
                      _Stat(
                        label: 'مكسبك النهاردة',
                        value: formatMoney(dashboard.earningsToday),
                      ),
                      _Stat(
                        label: 'في المحفظة',
                        value: formatMoney(dashboard.walletBalance),
                      ),
                    ],
                  ),
                  if (dashboard.verification != null) ...[
                    const SizedBox(height: 12),
                    VerificationCard(
                      verification: dashboard.verification!,
                      onChanged: _load,
                    ),
                    Wrap(
                      children: [
                        TextButton.icon(
                          onPressed: () async {
                            await Navigator.of(context).push(
                              MaterialPageRoute<void>(
                                builder: (_) => const PoliciesScreen(audience: 'rider'),
                              ),
                            );
                            await _load();
                          },
                          icon: const Icon(Icons.description_outlined),
                          label: const Text('السياسات والشروط'),
                        ),
                        TextButton.icon(
                          onPressed: () async {
                            await Navigator.of(context).push(
                              MaterialPageRoute<void>(
                                builder: (_) => const RiderProfileScreen(),
                              ),
                            );
                            await _load();
                          },
                          icon: const Icon(Icons.badge_outlined),
                          label: const Text('بياناتك'),
                        ),
                      ],
                    ),
                  ],
                  const SizedBox(height: 24),
                  Text(
                    'رحلات شغالة',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  if (dashboard.live.isEmpty)
                    const Card(
                      child: Padding(
                        padding: EdgeInsets.all(16),
                        child: Text('مفيش رحلات شغالة دلوقتي'),
                      ),
                    )
                  else
                    for (final trip in dashboard.live)
                      _TripCard(trip: trip, onTap: () => _open(trip)),
                  const SizedBox(height: 24),
                  Text(
                    'آخر الرحلات',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  if (dashboard.history.isEmpty)
                    const Card(
                      child: Padding(
                        padding: EdgeInsets.all(16),
                        child: Text('لسه مسلمتش حاجة'),
                      ),
                    )
                  else
                    for (final trip in dashboard.history)
                      _HistoryTile(trip: trip),
                ],
              ),
            ),
    );
  }
}

class _TripCard extends StatelessWidget {
  const _TripCard({required this.trip, required this.onTap});

  final RiderDelivery trip;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(12),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      'طلب #${trip.orderId}',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: trip.isPickedUp
                          ? scheme.primaryContainer
                          : scheme.secondaryContainer,
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: Text(
                      trip.isPickedUp ? 'معاك' : 'لازم تستلم',
                      style: Theme.of(context).textTheme.labelMedium,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                'من: ${trip.stores.map((s) => s.name).join('، ')}',
                style: Theme.of(context).textTheme.bodyMedium,
              ),
              Text(
                'إلى: ${trip.buyerAddress.isEmpty ? '—' : trip.buyerAddress}',
                style: Theme.of(context).textTheme.bodyMedium,
              ),
              const SizedBox(height: 6),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text('${trip.itemsCount} صنف'),
                  Text(
                    'هتكسب ${formatMoney(trip.fee)}',
                    style: Theme.of(context)
                        .textTheme
                        .titleSmall
                        ?.copyWith(fontWeight: FontWeight.bold),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _HistoryTile extends StatelessWidget {
  const _HistoryTile({required this.trip});

  final RiderDelivery trip;

  @override
  Widget build(BuildContext context) {
    final when = trip.deliveredAt;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ListTile(
        leading: const Icon(Icons.check_circle_outline),
        title: Text('طلب #${trip.orderId}'),
        subtitle: Text(
          when == null
              ? 'اتسلم'
              : '${when.day}/${when.month} '
                  '${when.hour}:${when.minute.toString().padLeft(2, '0')}',
        ),
        trailing: Text(
          formatMoney(trip.fee),
          style: Theme.of(context).textTheme.titleSmall,
        ),
      ),
    );
  }
}

class _Stat extends StatelessWidget {
  const _Stat({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 112,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: Theme.of(context).textTheme.labelSmall),
          const SizedBox(height: 4),
          Text(
            value,
            style: Theme.of(context)
                .textTheme
                .titleMedium
                ?.copyWith(fontWeight: FontWeight.bold),
          ),
        ],
      ),
    );
  }
}
