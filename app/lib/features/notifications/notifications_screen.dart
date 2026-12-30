import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../core/theme/app_theme.dart';
import '../../models/api_models.dart';
import '../../routes/app_router.dart';
import '../../services/api_client.dart';
import '../../services/providers.dart';
import '../../widgets/glass_card.dart';
import '../../widgets/screen_header.dart';

class NotificationsScreen extends ConsumerWidget {
  const NotificationsScreen({super.key});

  Future<void> _open(BuildContext context, WidgetRef ref, NotificationModel n) async {
    if (!n.isRead) {
      try {
        await ref.read(notificationRepoProvider).markRead(n.id);
      } catch (_) {}
      ref.invalidate(notificationsProvider);
    }
    // Deep links name an app route; only the simple ones can be opened without more data.
    final link = n.deepLink;
    if (link != null && link.startsWith('/deposit') && context.mounted) {
      context.go(AppRoutes.deposit);
    }
  }

  Future<void> _markAll(BuildContext context, WidgetRef ref) async {
    try {
      await ref.read(notificationRepoProvider).markAllRead();
      ref.invalidate(notificationsProvider);
    } on ApiException catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(notificationsProvider);
    return Scaffold(
      backgroundColor: AppColors.bg,
      body: SafeArea(
        child: Column(
          children: [
            const SizedBox(height: 8),
            ScreenHeader(title: 'Notifications'),
            Expanded(
              child: RefreshIndicator(
                color: AppColors.emerald,
                backgroundColor: AppColors.bg,
                onRefresh: () async => ref.refresh(notificationsProvider.future),
                child: async.when(
                  loading: () => const Center(child: CircularProgressIndicator(color: AppColors.emerald)),
                  error: (e, _) => ListView(children: [
                    Padding(
                      padding: const EdgeInsets.all(32),
                      child: Text(
                        e is ApiException ? e.message : 'Could not load notifications.',
                        style: const TextStyle(color: AppColors.white50),
                      ),
                    ),
                  ]),
                  data: (items) {
                    if (items.isEmpty) {
                      return ListView(children: const [
                        Padding(
                          padding: EdgeInsets.all(48),
                          child: Center(
                            child: Text('Nothing here yet.', style: TextStyle(color: AppColors.white40)),
                          ),
                        ),
                      ]);
                    }
                    return ListView(
                      padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
                      children: [
                        Align(
                          alignment: Alignment.centerRight,
                          child: TextButton(
                            onPressed: () => _markAll(context, ref),
                            child: const Text('Mark all read'),
                          ),
                        ),
                        ...items.map(
                          (n) => Padding(
                            padding: const EdgeInsets.only(bottom: 10),
                            child: GlassCard(
                              onTap: () => _open(context, ref, n),
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Container(
                                    width: 8,
                                    height: 8,
                                    margin: const EdgeInsets.only(top: 5, right: 12),
                                    decoration: BoxDecoration(
                                      shape: BoxShape.circle,
                                      color: n.isRead ? Colors.transparent : AppColors.emerald,
                                    ),
                                  ),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          n.title,
                                          style: TextStyle(
                                            color: n.isRead ? AppColors.white50 : AppColors.white80,
                                            fontSize: 13,
                                            fontWeight: FontWeight.w500,
                                          ),
                                        ),
                                        const SizedBox(height: 4),
                                        Text(
                                          n.message,
                                          style: const TextStyle(color: AppColors.white40, fontSize: 11.5),
                                        ),
                                      ],
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ],
                    );
                  },
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
