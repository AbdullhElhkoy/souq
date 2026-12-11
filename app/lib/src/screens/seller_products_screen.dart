import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../models/models.dart';
import '../widgets/error_retry.dart';

/// The store's shelf as the owner sees it: price, availability, add a new one.
class SellerProductsScreen extends StatefulWidget {
  const SellerProductsScreen({super.key, required this.storeId});

  final int storeId;

  @override
  State<SellerProductsScreen> createState() => _SellerProductsScreenState();
}

class _SellerProductsScreenState extends State<SellerProductsScreen> {
  List<Product>? _products;
  String? _error;
  int? _working;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final products =
          await context.read<ApiClient>().sellerProducts(widget.storeId);
      if (!mounted) return;
      setState(() {
        _products = products;
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.message);
    }
  }

  Future<void> _setAvailable(Product product, bool value) async {
    if (_working != null) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _working = product.id);
    try {
      await context
          .read<ApiClient>()
          .updateProduct(product.id, isAvailable: value);
      await _load();
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _working = null);
    }
  }

  Future<void> _editPrice(Product product) async {
    final controller =
        TextEditingController(text: product.price.toStringAsFixed(2));
    final saved = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(product.name),
        content: TextField(
          controller: controller,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          textDirection: TextDirection.ltr,
          decoration: const InputDecoration(
            labelText: 'السعر (ج.م)',
            border: OutlineInputBorder(),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('إلغاء'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('حفظ'),
          ),
        ],
      ),
    );
    if (saved != true || !mounted) return;

    final price = double.tryParse(controller.text.trim());
    final messenger = ScaffoldMessenger.of(context);
    if (price == null || price <= 0) {
      messenger.showSnackBar(const SnackBar(content: Text('سعر غير صحيح')));
      return;
    }
    setState(() => _working = product.id);
    try {
      await context.read<ApiClient>().updateProduct(product.id, price: price);
      await _load();
      messenger.showSnackBar(const SnackBar(content: Text('السعر اتحدث')));
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _working = null);
    }
  }

  Future<void> _addProduct() async {
    final name = TextEditingController();
    final price = TextEditingController();
    final unit = TextEditingController();
    final saved = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('منتج جديد'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: name,
              decoration: const InputDecoration(
                labelText: 'الاسم',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: price,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              textDirection: TextDirection.ltr,
              decoration: const InputDecoration(
                labelText: 'السعر (ج.م)',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: unit,
              decoration: const InputDecoration(
                labelText: 'الوحدة (كيلو، قطعة...)',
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
            child: const Text('أضف'),
          ),
        ],
      ),
    );
    if (saved != true || !mounted) return;

    final parsedPrice = double.tryParse(price.text.trim());
    final messenger = ScaffoldMessenger.of(context);
    if (name.text.trim().isEmpty || parsedPrice == null || parsedPrice <= 0) {
      messenger.showSnackBar(const SnackBar(content: Text('اكتب اسم وسعر صح')));
      return;
    }
    try {
      await context.read<ApiClient>().createProduct(
            storeId: widget.storeId,
            name: name.text.trim(),
            price: parsedPrice,
            unit: unit.text.trim(),
          );
      await _load();
      messenger.showSnackBar(const SnackBar(content: Text('المنتج اتضاف')));
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final products = _products;

    return Scaffold(
      appBar: AppBar(title: const Text('المنتجات')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _addProduct,
        icon: const Icon(Icons.add),
        label: const Text('منتج جديد'),
      ),
      body: products == null
          ? (_error == null
              ? const Center(child: CircularProgressIndicator())
              : ErrorRetry(message: _error!, onRetry: _load))
          : products.isEmpty
              ? const Center(child: Text('مفيش منتجات لسه. ضيف أول منتج.'))
              : RefreshIndicator(
                  onRefresh: _load,
                  child: ListView.separated(
                    padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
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
                          onTap: () => _editPrice(product),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Switch(
                                value: product.isAvailable,
                                onChanged: _working == product.id
                                    ? null
                                    : (value) => _setAvailable(product, value),
                              ),
                              IconButton(
                                tooltip: 'تعديل السعر',
                                onPressed: () => _editPrice(product),
                                icon: const Icon(Icons.edit_outlined),
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
                ),
    );
  }
}
