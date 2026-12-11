import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../widgets/error_retry.dart';
import 'store_screen.dart';

/// Every active store in the chosen city.
class StoresScreen extends StatefulWidget {
  const StoresScreen({super.key, required this.city});

  final City city;

  @override
  State<StoresScreen> createState() => _StoresScreenState();
}

class _StoresScreenState extends State<StoresScreen> {
  late Future<List<Store>> _stores;

  @override
  void initState() {
    super.initState();
    _stores = context.read<ApiClient>().storesInCity(widget.city.slug);
  }

  void _reload() {
    setState(() {
      _stores = context.read<ApiClient>().storesInCity(widget.city.slug);
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('محلات ${widget.city.name}')),
      body: FutureBuilder<List<Store>>(
        future: _stores,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return ErrorRetry(message: '${snapshot.error}', onRetry: _reload);
          }
          final stores = snapshot.data ?? const <Store>[];
          if (stores.isEmpty) {
            return const Center(child: Text('مفيش محلات في المدينة دي لسه'));
          }
          return ListView.separated(
            padding: const EdgeInsets.all(16),
            itemCount: stores.length,
            separatorBuilder: (_, _) => const SizedBox(height: 8),
            itemBuilder: (context, index) {
              final store = stores[index];
              return Card(
                child: ListTile(
                  leading: const Icon(Icons.storefront),
                  title: Text(store.name),
                  subtitle: Text(
                    store.addressText.isEmpty
                        ? (store.isOpen ? 'مفتوح' : 'مقفول')
                        : store.addressText,
                  ),
                  trailing: const Icon(Icons.chevron_left),
                  onTap: () => Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) =>
                          StoreScreen(city: widget.city, store: store),
                    ),
                  ),
                ),
              );
            },
          );
        },
      ),
    );
  }
}
