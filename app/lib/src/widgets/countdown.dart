import 'dart:async';

import 'package:material_ui/material_ui.dart';

/// "فاضل 12:34" until a deadline, ticking once a second.
///
/// The server expires a store's slice on its own; this only shows the store how
/// long it has left to answer.
class CountdownText extends StatefulWidget {
  const CountdownText({super.key, required this.deadline, this.remaining});

  final DateTime deadline;

  /// How long is left, when the caller already counts it down itself. With
  /// this set the widget shows the number it is given instead of reading the
  /// clock, so the caller and the label can never disagree.
  final Duration? remaining;

  @override
  State<CountdownText> createState() => _CountdownTextState();
}

class _CountdownTextState extends State<CountdownText> {
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  String _format(Duration d) {
    final minutes = d.inMinutes.remainder(60).toString().padLeft(2, '0');
    final seconds = d.inSeconds.remainder(60).toString().padLeft(2, '0');
    return '$minutes:$seconds';
  }

  @override
  Widget build(BuildContext context) {
    final remaining =
        widget.remaining ?? widget.deadline.difference(DateTime.now());
    final expired = remaining.isNegative;
    final urgent = !expired && remaining.inMinutes < 2;
    final scheme = Theme.of(context).colorScheme;

    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(
          expired ? Icons.timer_off : Icons.timer,
          size: 16,
          color: expired || urgent ? scheme.error : scheme.onSurfaceVariant,
        ),
        const SizedBox(width: 4),
        Text(
          expired ? 'انتهى وقت الرد' : 'فاضل ${_format(remaining)}',
          style: Theme.of(context).textTheme.labelMedium?.copyWith(
                color: expired || urgent ? scheme.error : scheme.onSurfaceVariant,
                fontWeight: urgent ? FontWeight.bold : null,
              ),
        ),
      ],
    );
  }
}
