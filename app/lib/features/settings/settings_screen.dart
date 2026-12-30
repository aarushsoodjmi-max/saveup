import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../core/theme/app_theme.dart';
import '../../models/api_models.dart';
import '../../services/api_client.dart';
import '../../services/providers.dart';
import '../../widgets/glass_card.dart';
import '../../widgets/screen_header.dart';

/// Timezones offered in the picker. The backend accepts any IANA name.
const _timezones = [
  'Asia/Kolkata',
  'Asia/Dubai',
  'Asia/Singapore',
  'Europe/London',
  'America/New_York',
  'America/Los_Angeles',
  'Australia/Sydney',
  'UTC',
];

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  String? _error;
  String? _deletionDate;

  @override
  void initState() {
    super.initState();
    _loadDeletion();
  }

  Future<void> _loadDeletion() async {
    try {
      final status = await ref.read(settingsRepoProvider).deletionStatus();
      if (mounted) setState(() => _deletionDate = status.scheduledFor);
    } catch (_) {}
  }

  Future<void> _save(Map<String, dynamic> changes) async {
    try {
      await ref.read(settingsRepoProvider).update(changes);
      ref.invalidate(appSettingsProvider);
      if (mounted) setState(() => _error = null);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _revoke(SessionModel s) async {
    try {
      await ref.read(settingsRepoProvider).revokeSession(s.id);
      ref.invalidate(sessionsProvider);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _logoutAll() async {
    try {
      await ref.read(settingsRepoProvider).logoutAll();
      ref.invalidate(sessionsProvider);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  /// Deleting needs a fresh code texted to the account's own number.
  Future<void> _startDeletion() async {
    final profile = await ref.read(userProfileProvider.future);
    try {
      await ref.read(authRepoProvider).sendOtp(profile.phoneNumber);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
      return;
    }
    if (!mounted) return;
    final ctrl = TextEditingController();
    String? dialogError;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Delete your account?'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Text(
                'Your personal details will be erased after a 7-day waiting period. '
                'You can cancel any time before then. You must have no money in your goals '
                'and no open withdrawal. Enter the code we texted you to confirm.',
              ),
              TextField(controller: ctrl, keyboardType: TextInputType.number, maxLength: 6),
              if (dialogError != null)
                Text(dialogError!, style: const TextStyle(color: Colors.redAccent)),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep my account')),
            TextButton(
              onPressed: () async {
                try {
                  final status = await ref.read(settingsRepoProvider).requestDeletion(ctrl.text.trim());
                  if (mounted) setState(() => _deletionDate = status.scheduledFor);
                  if (ctx.mounted) Navigator.pop(ctx, true);
                } on ApiException catch (e) {
                  setLocal(() => dialogError = e.message);
                }
              },
              child: const Text('Delete', style: TextStyle(color: Colors.redAccent)),
            ),
          ],
        ),
      ),
    );
    ctrl.dispose();
    if (confirmed == true) _loadDeletion();
  }

  Future<void> _cancelDeletion() async {
    try {
      await ref.read(settingsRepoProvider).cancelDeletion();
      if (mounted) setState(() => _deletionDate = null);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Widget _section(String title) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 20, 4, 10),
        child: Text(
          title,
          style: const TextStyle(color: AppColors.white25, fontSize: 10, letterSpacing: 2),
        ),
      );

  Widget _toggle(String label, bool value, String field) => SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(label, style: const TextStyle(color: AppColors.white80, fontSize: 13)),
        value: value,
        activeColor: AppColors.emerald,
        onChanged: (v) => _save({field: v}),
      );

  @override
  Widget build(BuildContext context) {
    final settingsAsync = ref.watch(appSettingsProvider);
    final sessionsAsync = ref.watch(sessionsProvider);

    return Scaffold(
      backgroundColor: AppColors.bg,
      body: SafeArea(
        child: Column(
          children: [
            const SizedBox(height: 8),
            ScreenHeader(title: 'Settings & security'),
            Expanded(
              child: ListView(
                padding: const EdgeInsets.fromLTRB(20, 0, 20, 32),
                children: [
                  if (_error != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: Text(_error!, style: const TextStyle(color: Colors.redAccent, fontSize: 12)),
                    ),
                  _section('PREFERENCES'),
                  GlassCard(
                    child: settingsAsync.when(
                      loading: () => const Center(child: CircularProgressIndicator(color: AppColors.emerald)),
                      error: (e, _) => Text(
                        e is ApiException ? e.message : 'Could not load settings.',
                        style: const TextStyle(color: AppColors.white50),
                      ),
                      data: (s) => Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text('Timezone', style: TextStyle(color: AppColors.white50, fontSize: 11)),
                          DropdownButton<String>(
                            value: _timezones.contains(s.timezone) ? s.timezone : null,
                            hint: Text(s.timezone),
                            isExpanded: true,
                            dropdownColor: AppColors.bg,
                            items: _timezones
                                .map((z) => DropdownMenuItem(value: z, child: Text(z)))
                                .toList(),
                            onChanged: (z) {
                              if (z != null) _save({'timezone': z});
                            },
                          ),
                          const SizedBox(height: 8),
                          _toggle('Saving reminders', s.notifyReminders, 'notify_reminders'),
                          _toggle('Goal updates', s.notifyGoals, 'notify_goals'),
                          _toggle('Payment updates', s.notifyPayments, 'notify_payments'),
                          _toggle('Achievements', s.notifyAchievements, 'notify_achievements'),
                          const Text(
                            'Withdrawal and security alerts are always on.',
                            style: TextStyle(color: AppColors.white25, fontSize: 10.5),
                          ),
                        ],
                      ),
                    ),
                  ),
                  _section('SIGNED-IN DEVICES'),
                  GlassCard(
                    child: sessionsAsync.when(
                      loading: () => const Center(child: CircularProgressIndicator(color: AppColors.emerald)),
                      error: (e, _) => Text(
                        e is ApiException ? e.message : 'Could not load sessions.',
                        style: const TextStyle(color: AppColors.white50),
                      ),
                      data: (sessions) => Column(
                        children: [
                          ...sessions.map(
                            (s) => ListTile(
                              contentPadding: EdgeInsets.zero,
                              title: Text(
                                s.deviceName ?? 'Unknown device',
                                style: const TextStyle(color: AppColors.white80, fontSize: 13),
                              ),
                              subtitle: Text(
                                'Last used ${s.lastUsedAt ?? s.createdAt}',
                                style: const TextStyle(color: AppColors.white25, fontSize: 10.5),
                              ),
                              trailing: TextButton(onPressed: () => _revoke(s), child: const Text('Sign out')),
                            ),
                          ),
                          Align(
                            alignment: Alignment.centerLeft,
                            child: TextButton(
                              onPressed: _logoutAll,
                              child: const Text('Sign out of all devices'),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  _section('DANGER ZONE'),
                  GlassCard(
                    borderColor: const Color(0x33EF4444),
                    child: _deletionDate == null
                        ? Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text(
                                'Delete account',
                                style: TextStyle(color: AppColors.white80, fontSize: 13, fontWeight: FontWeight.w500),
                              ),
                              const SizedBox(height: 4),
                              const Text(
                                'Erases your personal details after a 7-day waiting period.',
                                style: TextStyle(color: AppColors.white40, fontSize: 11),
                              ),
                              TextButton(
                                onPressed: _startDeletion,
                                child: const Text('Delete my account', style: TextStyle(color: Colors.redAccent)),
                              ),
                            ],
                          )
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'Deletion is scheduled for $_deletionDate.',
                                style: const TextStyle(color: AppColors.white80, fontSize: 13),
                              ),
                              TextButton(onPressed: _cancelDeletion, child: const Text('Cancel deletion')),
                            ],
                          ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
