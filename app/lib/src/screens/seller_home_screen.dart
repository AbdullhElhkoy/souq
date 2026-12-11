import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../state/session.dart';
import '../widgets/error_retry.dart';
import '../widgets/verification_card.dart';
import 'policies_screen.dart';
import 'seller_orders_screen.dart';
import 'seller_products_screen.dart';

/// The seller's landing screen: their store, today's numbers, and the two
/// places they actually work (orders and products).
class SellerHomeScreen extends StatefulWidget {
  const SellerHomeScreen({super.key});

  @override
  State<SellerHomeScreen> createState() => _SellerHomeScreenState();
}

class _SellerHomeScreenState extends State<SellerHomeScreen> {
  SellerDashboard? _dashboard;
  String? _error;
  bool _toggling = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final dashboard = await context.read<ApiClient>().sellerDashboard();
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

  Future<void> _setOpen(bool value) async {
    final store = _dashboard?.store;
    if (store == null || _toggling) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _toggling = true);
    try {
      await context.read<ApiClient>().updateStore(store.id, isOpen: value);
      await _load();
      messenger.showSnackBar(
        SnackBar(content: Text(value ? 'المحل اتفتح' : 'المحل اتقفل')),
      );
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _toggling = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final session = context.watch<Session>();
    final dashboard = _dashboard;

    return Scaffold(
      appBar: AppBar(
        title: const Text('لوحة المحل'),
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
                  if (dashboard.store == null)
                    const Card(
                      child: Padding(
                        padding: EdgeInsets.all(16),
                        child: Text(
                          'مفيش محل مرتبط بحسابك لسه. المحل بيتعمل من لوحة الإدارة '
                          'أو من الـ API، وبعد كده هتلاقيه هنا.',
                        ),
                      ),
                    )
                  else ...[
                    _StoreCard(
                      store: dashboard.store!,
                      busy: _toggling,
                      onOpenChanged: _setOpen,
                    ),
                    if (dashboard.verification != null) ...[
                      const SizedBox(height: 12),
                      VerificationCard(
                        verification: dashboard.verification!,
                        onChanged: _load,
                      ),
                    ],
                    const SizedBox(height: 12),
                    Card(
                      child: ListTile(
                        leading: const Icon(Icons.account_balance_wallet_outlined),
                        title: const Text('فلوسك في المحفظة'),
                        subtitle: const Text('بينزل هنا بعد تسليم كل طلب'),
                        trailing: Text(
                          formatMoney(dashboard.walletBalance),
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    Text(
                      'النهاردة',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        _Stat(label: 'طلبات', value: '${dashboard.ordersToday}'),
                        _Stat(label: 'شغالين', value: '${dashboard.live}'),
                        _Stat(
                          label: 'مستنيين ردك',
                          value: '${dashboard.awaitingAccept}',
                          highlight: dashboard.awaitingAccept > 0,
                        ),
                        _Stat(label: 'اتسلموا', value: '${dashboard.delivered}'),
                        _Stat(
                          label: 'مكسب النهاردة',
                          value: formatMoney(dashboard.revenue),
                        ),
                        _Stat(
                          label: 'مستحق لسه',
                          value: formatMoney(dashboard.pendingRevenue),
                        ),
                      ],
                    ),
                    const SizedBox(height: 24),
                    FilledButton.icon(
                      onPressed: () async {
                        await Navigator.of(context).push(
                          MaterialPageRoute<void>(
                            builder: (_) => const SellerOrdersScreen(),
                          ),
                        );
                        await _load();
                      },
                      icon: const Icon(Icons.receipt_long),
                      label: const Text('الطلبات'),
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton.icon(
                      onPressed: () async {
                        await Navigator.of(context).push(
                          MaterialPageRoute<void>(
                            builder: (_) => SellerProductsScreen(
                              storeId: dashboard.store!.id,
                            ),
                          ),
                        );
                        await _load();
                      },
                      icon: const Icon(Icons.inventory_2_outlined),
                      label: const Text('المنتجات'),
                    ),
                    const SizedBox(height: 8),
                    TextButton.icon(
                      onPressed: () async {
                        await Navigator.of(context).push(
                          MaterialPageRoute<void>(
                            builder: (_) => const PoliciesScreen(audience: 'seller'),
                          ),
                        );
                        await _load();
                      },
                      icon: const Icon(Icons.description_outlined),
                      label: const Text('السياسات والشروط'),
                    ),
                  ],
                ],
              ),
            ),
    );
  }
}

class _StoreCard extends StatelessWidget {
  const _StoreCard({
    required this.store,
    required this.busy,
    required this.onOpenChanged,
  });

  final Store store;
  final bool busy;
  final ValueChanged<bool> onOpenChanged;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    store.name,
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                ),
                Switch(
                  value: store.isOpen,
                  onChanged: busy ? null : onOpenChanged,
                ),
              ],
            ),
            Text(
              store.cityName.isEmpty ? '—' : store.cityName,
              style: Theme.of(context).textTheme.bodyMedium,
            ),
            if (store.addressText.isNotEmpty)
              Text(
                store.addressText,
                style: Theme.of(context).textTheme.bodySmall,
              ),
            const SizedBox(height: 4),
            Text(
              store.isOpen ? 'المحل مفتوح وبيستقبل طلبات' : 'المحل مقفول',
              style: Theme.of(context).textTheme.labelMedium,
            ),
          ],
        ),
      ),
    );
  }
}

class _Stat extends StatelessWidget {
  const _Stat({required this.label, required this.value, this.highlight = false});

  final String label;
  final String value;
  final bool highlight;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: 104,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: highlight ? scheme.errorContainer : scheme.surfaceContainerHighest,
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
