import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/theme/app_theme.dart';
import '../services/providers.dart';

const _defaultLabel = 'Practice mode: not real money';

/// A small, always-visible reminder that balances are simulated. Shown while
/// the config loads or fails too, so the safe assumption is the default.
class PracticeBanner extends ConsumerWidget {
  const PracticeBanner({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final config = ref.watch(appConfigProvider);
    final label = config.maybeWhen(
      data: (c) => c.practiceMode ? c.practiceLabel : null,
      orElse: () => _defaultLabel,
    );
    if (label == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        decoration: BoxDecoration(
          color: const Color(0x1AF59E0B),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: const Color(0x33F59E0B)),
        ),
        child: Row(
          children: [
            const Icon(Icons.science_outlined, size: 14, color: Color(0xFFF59E0B)),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                label,
                style: const TextStyle(color: Color(0xFFF59E0B), fontSize: 11, fontWeight: FontWeight.w500),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
