import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../state/cart.dart';
import '../widgets/error_retry.dart';
import '../widgets/report_dialog.dart';
import 'cart_screen.dart';

/// One store's shelf. Tapping + drops the product in the cart.
class StoreScreen extends StatefulWidget {
  const StoreScreen({super.key, required this.city, required this.store});

  final City city;
  final Store store;

  @override
  State<StoreScreen> createState() => _StoreScreenState();
}

class _StoreScreenState extends State<StoreScreen> {
  late Future<List<Product>> _products;

  @override
  void initState() {
    super.initState();
    _products = context.read<ApiClient>().productsOfStore(widget.store.id);
  }

  void _reload() {
    setState(() {
      _products = context.read<ApiClient>().productsOfStore(widget.store.id);
    });
  }

  Future<void> _reportStore() async {
    final messenger = ScaffoldMessenger.of(context);
    final sent = await showReportDialog(
      context,
      storeId: widget.store.id,
      title: 'المحل ${widget.store.name}',
    );
    if (sent) {
      messenger.showSnackBar(
        const SnackBar(content: Text('وصل البلاغ، فريق سوق هيراجعه')),
      );
    }
  }

  Future<void> _reportProduct(Product product) async {
    final messenger = ScaffoldMessenger.of(context);
    final sent = await showReportDialog(
      context,
      productId: product.id,
      title: product.name,
    );
    if (sent) {
      messenger.showSnackBar(
        const SnackBar(content: Text('وصل البلاغ، فريق سوق هيراجعه')),
      );
    }
  }

  void _add(Product product) {
    final cart = context.read<Cart>();
    final messenger = ScaffoldMessenger.of(context);
    final refusal = cart.add(product);
    if (refusal != null) {
      messenger.showSnackBar(SnackBar(content: Text(refusal)));
      return;
    }
    messenger.showSnackBar(
      SnackBar(
        content: Text('${product.name} اتضاف للسلة'),
        duration: const Duration(milliseconds: 900),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final itemCount = context.watch<Cart>().itemCount;

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.store.name),
        actions: [
          IconButton(
            tooltip: 'بلّغ عن المحل',
            onPressed: _reportStore,
            icon: const Icon(Icons.flag_outlined),
          ),
          IconButton(
            tooltip: 'السلة',
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => CartScreen(city: widget.city),
              ),
            ),
            icon: Badge(
              isLabelVisible: itemCount > 0,
              label: Text('$itemCount'),
              child: const Icon(Icons.shopping_cart_outlined),
            ),
          ),
        ],
      ),
      body: FutureBuilder<List<Product>>(
        future: _products,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return ErrorRetry(message: '${snapshot.error}', onRetry: _reload);
          }
          final products = snapshot.data ?? const <Product>[];
          if (products.isEmpty) {
            return const Center(child: Text('المحل ده مفيش فيه منتجات متاحة'));
          }
          return ListView.separated(
            padding: const EdgeInsets.all(16),
            itemCount: products.length,
            separatorBuilder: (_, _) => const SizedBox(height: 8),
            itemBuilder: (context, index) {
              final product = products[index];
              return Card(
                child: ListTile(
                  title: Text(product.name),
                  subtitle: Text(
                    product.unit.isEmpty
                        ? formatMoney(product.price)
                        : '${formatMoney(product.price)} / ${product.unit}',
                  ),
                  trailing: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      IconButton(
                        tooltip: 'بلّغ عن المنتج',
                        onPressed: () => _reportProduct(product),
                        icon: const Icon(Icons.flag_outlined, size: 20),
                      ),
                      IconButton.filledTonal(
                        onPressed: () => _add(product),
                        icon: const Icon(Icons.add),
                      ),
                    ],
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
