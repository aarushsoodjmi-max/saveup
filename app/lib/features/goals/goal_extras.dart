import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import '../../core/theme/app_theme.dart';
import '../../core/utils/formatters.dart';
import '../../models/api_models.dart';
import '../../services/api_client.dart';
import '../../services/providers.dart';
import '../../widgets/glass_card.dart';

const _weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

String _ordinal(int n) {
  if (n >= 11 && n <= 13) return '${n}th';
  switch (n % 10) {
    case 1:
      return '${n}st';
    case 2:
      return '${n}nd';
    case 3:
      return '${n}rd';
    default:
      return '${n}th';
  }
}

String describeSchedule(AutoSavePlan p) {
  final every = p.frequency == 'WEEKLY'
      ? 'every ${_weekdays[(p.dayOfWeek ?? 0).clamp(0, 6)]}'
      : 'on the ${_ordinal(p.dayOfMonth ?? 1)} of each month';
  return '${Fmt.currency(p.amount)} $every';
}

String _when(String iso) {
  try {
    return DateFormat('EEE, d MMM').format(DateTime.parse(iso).toLocal());
  } catch (_) {
    return iso;
  }
}

/// Shown on a COMPLETED goal: take the money out, whatever the lock type.
class ReleaseBanner extends ConsumerStatefulWidget {
  final GoalModel goal;
  final Future<void> Function() onReleased;
  const ReleaseBanner({super.key, required this.goal, required this.onReleased});

  @override
  ConsumerState<ReleaseBanner> createState() => _ReleaseBannerState();
}

class _ReleaseBannerState extends ConsumerState<ReleaseBanner> {
  bool _busy = false;
  String? _error;
  // One tap = one key, kept for retries so a flaky network cannot release twice.
  String? _key;

  Future<void> _release() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Release your savings?'),
        content: Text(
          'You reached your goal. ${Fmt.currency(widget.goal.savedAmount)} will be paid out '
          'and this goal will be closed.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Not yet')),
          TextButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Release')),
        ],
      ),
    );
    if (ok != true) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(goalRepoProvider).release(
            widget.goal.id,
            idempotencyKey: _key ??= ApiClient.newIdempotencyKey(),
          );
      _key = null;
      ref.invalidate(goalsProvider);
      ref.invalidate(dashboardProvider);
      ref.invalidate(transactionsProvider);
      await widget.onReleased();
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } catch (_) {
      setState(() => _error = 'Could not release the money. Please try again.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 0),
      child: GlassCard(
        borderColor: const Color(0x3310B981),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Goal reached! 🎉',
              style: TextStyle(color: AppColors.white80, fontSize: 15, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 6),
            Text(
              'You can now release ${Fmt.currency(widget.goal.savedAmount)}. The lock no longer applies.',
              style: const TextStyle(color: AppColors.white40, fontSize: 12),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(_error!, style: const TextStyle(color: Colors.redAccent, fontSize: 12)),
              ),
            const SizedBox(height: 8),
            TextButton(
              onPressed: _busy ? null : _release,
              child: Text(_busy ? 'Releasing…' : 'Release ${Fmt.currency(widget.goal.savedAmount)}'),
            ),
          ],
        ),
      ),
    );
  }
}

/// Create or manage the auto-save plan for an ACTIVE goal.
class AutoSaveCard extends ConsumerStatefulWidget {
  final GoalModel goal;
  const AutoSaveCard({super.key, required this.goal});

  @override
  ConsumerState<AutoSaveCard> createState() => _AutoSaveCardState();
}

class _AutoSaveCardState extends ConsumerState<AutoSaveCard> {
  String? _error;

  Future<void> _run(Future<void> Function() action) async {
    try {
      await action();
      ref.invalidate(autoSavePlansProvider);
      if (mounted) setState(() => _error = null);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _create() async {
    final amountCtrl = TextEditingController();
    var frequency = 'WEEKLY';
    var dayOfWeek = 0;
    var dayOfMonth = 1;
    String? dialogError;
    final created = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Auto-save'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: amountCtrl,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(labelText: 'Amount (₹)'),
              ),
              const SizedBox(height: 12),
              Row(children: [
                ChoiceChip(
                  label: const Text('Weekly'),
                  selected: frequency == 'WEEKLY',
                  onSelected: (_) => setLocal(() => frequency = 'WEEKLY'),
                ),
                const SizedBox(width: 8),
                ChoiceChip(
                  label: const Text('Monthly'),
                  selected: frequency == 'MONTHLY',
                  onSelected: (_) => setLocal(() => frequency = 'MONTHLY'),
                ),
              ]),
              if (frequency == 'WEEKLY')
                DropdownButton<int>(
                  value: dayOfWeek,
                  isExpanded: true,
                  items: [
                    for (var i = 0; i < 7; i++) DropdownMenuItem(value: i, child: Text(_weekdays[i])),
                  ],
                  onChanged: (v) => setLocal(() => dayOfWeek = v ?? 0),
                )
              else
                DropdownButton<int>(
                  value: dayOfMonth,
                  isExpanded: true,
                  items: [
                    for (var i = 1; i <= 28; i++) DropdownMenuItem(value: i, child: Text('${_ordinal(i)} of the month')),
                  ],
                  onChanged: (v) => setLocal(() => dayOfMonth = v ?? 1),
                ),
              if (dialogError != null)
                Text(dialogError!, style: const TextStyle(color: Colors.redAccent, fontSize: 12)),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            TextButton(
              onPressed: () async {
                final amount = double.tryParse(amountCtrl.text.trim());
                if (amount == null || amount <= 0) {
                  setLocal(() => dialogError = 'Enter an amount greater than zero.');
                  return;
                }
                try {
                  await ref.read(autoSaveRepoProvider).create(
                        goalId: widget.goal.id,
                        amount: amount,
                        frequency: frequency,
                        dayOfWeek: frequency == 'WEEKLY' ? dayOfWeek : null,
                        dayOfMonth: frequency == 'MONTHLY' ? dayOfMonth : null,
                      );
                  if (ctx.mounted) Navigator.pop(ctx, true);
                } on ApiException catch (e) {
                  setLocal(() => dialogError = e.message);
                }
              },
              child: const Text('Start'),
            ),
          ],
        ),
      ),
    );
    amountCtrl.dispose();
    if (created == true) ref.invalidate(autoSavePlansProvider);
  }

  @override
  Widget build(BuildContext context) {
    if (widget.goal.status != 'ACTIVE') return const SizedBox.shrink();
    final plansAsync = ref.watch(autoSavePlansProvider);
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 0),
      child: GlassCard(
        child: plansAsync.when(
          loading: () => const SizedBox(height: 24),
          error: (_, __) => const Text(
            'Auto-save is unavailable right now.',
            style: TextStyle(color: AppColors.white40, fontSize: 12),
          ),
          data: (plans) {
            final matches = plans.where((p) => p.goalId == widget.goal.id).toList();
            final plan = matches.isEmpty ? null : matches.first;
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'AUTO-SAVE',
                  style: TextStyle(color: AppColors.white25, fontSize: 10, letterSpacing: 2),
                ),
                const SizedBox(height: 8),
                if (plan == null) ...[
                  const Text(
                    'Save a fixed amount automatically, weekly or monthly.',
                    style: TextStyle(color: AppColors.white50, fontSize: 12),
                  ),
                  TextButton(onPressed: _create, child: const Text('Set up auto-save')),
                ] else ...[
                  Text(
                    describeSchedule(plan),
                    style: const TextStyle(color: AppColors.white80, fontSize: 14, fontWeight: FontWeight.w500),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    plan.status == 'ACTIVE'
                        ? 'Next: ${_when(plan.nextRunAt)}'
                        : 'Paused${plan.pauseReason == null ? '' : ': ${plan.pauseReason}'}',
                    style: const TextStyle(color: AppColors.white40, fontSize: 11.5),
                  ),
                  Row(children: [
                    TextButton(
                      onPressed: () => _run(() async {
                        await ref
                            .read(autoSaveRepoProvider)
                            .setStatus(plan.id, plan.status == 'ACTIVE' ? 'PAUSED' : 'ACTIVE');
                      }),
                      child: Text(plan.status == 'ACTIVE' ? 'Pause' : 'Resume'),
                    ),
                    TextButton(
                      onPressed: () => _run(() => ref.read(autoSaveRepoProvider).cancel(plan.id)),
                      child: const Text('Cancel plan', style: TextStyle(color: Colors.redAccent)),
                    ),
                  ]),
                ],
                if (_error != null)
                  Text(_error!, style: const TextStyle(color: Colors.redAccent, fontSize: 12)),
              ],
            );
          },
        ),
      ),
    );
  }
}
